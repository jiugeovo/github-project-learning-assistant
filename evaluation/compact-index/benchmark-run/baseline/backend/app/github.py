"""Read a bounded, immutable snapshot using the public GitHub REST API."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import tempfile
import tomllib
import zipfile
import asyncio
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from .domain import AppError, MAX_FILE_BYTES, MAX_FILES, MAX_TOTAL_BYTES, MAX_TREE_ENTRIES
from .fixtures import FIXTURES, blob_sha, fixture_commit


API_ROOT = "https://api.github.com"
_SHA = re.compile(r"^[a-fA-F0-9]{40}$")
_REPO_PART = re.compile(r"^[A-Za-z0-9_.-]+$")
_TEXT_EXTENSIONS = {".py", ".pyi", ".md", ".rst", ".txt", ".toml", ".cfg", ".ini", ".yaml", ".yml", ".json", ".jsonl", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".css", ".scss", ".html", ".vue", ".svelte", ".sh", ".bash", ".rs", ".go", ".c", ".h", ".cpp", ".hpp", ".java", ".kt", ".sql", ".xml"}
_TEXT_NAMES = {"pipfile", "pipfile.lock", "poetry.lock", "uv.lock", "license", "copying", "readme", "requirements", "makefile", "dockerfile", ".gitignore", ".gitattributes", ".editorconfig", ".npmrc", ".nvmrc"}
_SKIP_PARTS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache", "dist", "build"}


def parse_repo_url(url: str) -> tuple[str, str]:
    try:
        parsed = urlsplit(url.strip())
        port = parsed.port
    except (AttributeError, ValueError):
        raise AppError("invalid_url", "请输入 https://github.com/所有者/仓库 格式的地址。") from None
    if (
        parsed.scheme != "https"
        or parsed.hostname != "github.com"
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or parsed.query
        or parsed.fragment
    ):
        raise AppError("invalid_url", "请输入公开 GitHub 仓库的 HTTPS 地址，不包含分支、查询参数或登录信息。")
    parts = parsed.path.strip("/").split("/")
    if len(parts) != 2:
        raise AppError("invalid_url", "请填写仓库首页地址，不要填写文件或分支地址。")
    owner, name = parts
    if name.endswith(".git"):
        name = name[:-4]
    if any(not _REPO_PART.fullmatch(value) or value in {".", ".."} for value in (owner, name)):
        raise AppError("invalid_url", "GitHub 仓库地址格式不正确。")
    return owner, name


def _safe_path(path: Any) -> bool:
    return isinstance(path, str) and bool(path) and not path.startswith("/") and "\\" not in path and not any(part in {"", ".", ".."} for part in path.split("/"))


def _supported(path: str, mode: str = "100644", kind: str = "blob") -> bool:
    if kind != "blob" or mode not in {"100644", "100755"} or not _safe_path(path):
        return False
    file = PurePosixPath(path.lower())
    if any(part in _SKIP_PARTS for part in file.parts):
        return False
    return file.suffix in _TEXT_EXTENSIONS or file.name in _TEXT_NAMES or file.name.startswith("requirements") and file.suffix == ".in"


def _priority(path: str) -> tuple[int, str]:
    file = PurePosixPath(path.lower())
    name = file.name
    depth = len(file.parts)
    if name.startswith("readme"):
        return 110 - depth * 2, "项目说明与基本用法"
    if name in {"pyproject.toml", "setup.py", "setup.cfg"}:
        return 102 - depth * 2, "打包配置、依赖与入口声明"
    if name.startswith("requirements") or name == "pipfile":
        return 91 - depth * 2, "项目依赖"
    if name == "__main__.py":
        return 96 - depth * 2, "Python 模块执行入口"
    if name in {"main.py", "app.py", "cli.py"}:
        return 94 - depth * 2, "程序或命令行入口候选"
    if name == "__init__.py":
        return 88 - depth * 2, "包的公共 API 与初始化"
    if "test" in file.parts or "tests" in file.parts or name.startswith("test_") or name.endswith("_test.py"):
        return 73 - depth * 2, "测试用例与行为约定"
    if "examples" in file.parts or "example" in file.parts:
        return 75 - depth * 2, "使用示例"
    if file.suffix in {".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".rs", ".go"}:
        return 65 - depth * 2, "核心源码候选"
    return 20 - depth, "补充文档或配置"


def _recommend(tree: list[dict], pyproject: str | None = None) -> list[str]:
    console_paths: set[str] = set()
    if pyproject:
        try:
            config = tomllib.loads(pyproject)
            project = config.get("project", {})
            scripts = {**project.get("scripts", {}), **project.get("gui-scripts", {})}
            poetry = config.get("tool", {}).get("poetry", {}).get("scripts", {})
            scripts.update(poetry)
            available = {item["path"] for item in tree}
            for target in scripts.values():
                if not isinstance(target, str):
                    continue
                module = target.split(":", 1)[0].strip().replace(".", "/")
                for root in ("", "src/"):
                    for candidate in (f"{root}{module}.py", f"{root}{module}/__init__.py"):
                        if candidate in available:
                            console_paths.add(candidate)
        except (tomllib.TOMLDecodeError, AttributeError, TypeError, ValueError):
            pass
    ranked = []
    for item in tree:
        item["recommended"] = False
        if not item["supported"] or item["size"] > MAX_FILE_BYTES:
            continue
        score, reason = _priority(item["path"])
        if item["path"] in console_paths:
            score, reason = 105, "pyproject.toml 声明的命令行入口"
        item["reason"] = reason
        ranked.append((score, item))
    budget = 0
    selected = []
    # Leave room for the reader to add files while still covering small projects.
    for _, item in sorted(ranked, key=lambda pair: (-pair[0], pair[1]["path"])):
        if len(selected) >= min(12, MAX_FILES):
            break
        if budget + item["size"] > MAX_TOTAL_BYTES:
            continue
        item["recommended"] = True
        selected.append(item["path"])
        budget += item["size"]
    return selected


def _entry(raw: dict) -> dict:
    path = raw.get("path")
    if not _safe_path(path):
        raise AppError("invalid_github_response", "GitHub 返回了无法处理的文件路径。", 502)
    mode = raw.get("mode", "")
    kind = raw.get("type", "")
    size = raw.get("size", 0)
    if not isinstance(size, int) or size < 0:
        raise AppError("invalid_github_response", "GitHub 返回了无效文件大小。", 502)
    supported = _supported(path, mode, kind)
    reason = "目录" if kind == "tree" else "不支持的文件类型"
    if mode == "120000":
        reason = "符号链接不读取"
    elif mode == "160000" or kind == "commit":
        reason = "子模块不读取"
    elif size > MAX_FILE_BYTES:
        reason = "文件超过 4 MiB，不能读取"
    return {"path": path, "size": size, "sha": raw.get("sha", ""), "mode": mode, "type": kind, "supported": supported, "recommended": False, "reason": reason}


class GitHubClient:
    def __init__(self, settings: Any, *, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self.transport = transport

    def _client(self) -> httpx.AsyncClient:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "github-project-learning-assistant"}
        if self.settings.github_token:
            headers["Authorization"] = f"Bearer {self.settings.github_token}"
        return httpx.AsyncClient(base_url=API_ROOT, headers=headers, timeout=httpx.Timeout(30, connect=10), follow_redirects=False, trust_env=False, proxy=self.settings.github_proxy or None, transport=self.transport)

    async def _get(self, client: httpx.AsyncClient, endpoint: str, **kwargs: Any) -> dict:
        try:
            response = await client.get(endpoint, **kwargs)
        except httpx.TimeoutException:
            raise AppError("github_timeout", "GitHub 请求超时，请检查网络或代理后重试。", 504) from None
        except httpx.RequestError:
            raise AppError("github_unavailable", "无法连接 GitHub，请检查网络或代理后重试。", 502) from None
        if response.status_code == 429 or response.status_code == 403 and (response.headers.get("x-ratelimit-remaining") == "0" or "rate limit" in response.text[:2048].lower()):
            raise AppError("github_rate_limited", "GitHub API 已限流，请稍后重试，或在服务端配置 GitHub Token。", 429)
        if response.status_code == 404:
            raise AppError("repository_not_found", "找不到公开仓库或指定版本；请检查地址及访问权限。", 404)
        if response.status_code in {401, 403}:
            raise AppError("github_forbidden", "GitHub 拒绝访问，请检查仓库公开状态或服务端 Token。", 403)
        if 300 <= response.status_code < 400:
            raise AppError("repository_moved", "仓库已迁移，请使用 GitHub 当前仓库首页地址重新载入。")
        if response.status_code >= 400:
            raise AppError("github_unavailable", "GitHub 暂时无法提供仓库数据，请稍后重试。", 502)
        try:
            data = response.json()
        except ValueError:
            raise AppError("invalid_github_response", "GitHub 返回内容格式异常，请重试。", 502) from None
        if not isinstance(data, dict):
            raise AppError("invalid_github_response", "GitHub 返回内容格式异常，请重试。", 502)
        return data

    async def preview(self, url: str) -> dict:
        owner, name = parse_repo_url(url)
        full_name = f"{owner}/{name}"
        if self.settings.mode == "offline":
            return self._offline_preview(full_name)
        endpoint = f"/repos/{quote(owner, safe='')}/{quote(name, safe='')}"
        async with self._client() as client:
            metadata = await self._get(client, endpoint)
            if metadata.get("private") is not False:
                raise AppError("private_repository", "本版只支持公开仓库。")
            branch = metadata.get("default_branch")
            if not isinstance(branch, str) or not branch:
                raise AppError("empty_repository", "仓库没有默认分支，可能尚未提交文件。")
            version = await self._get(client, f"{endpoint}/commits/{quote(branch, safe='')}")
            commit = version.get("sha", "")
            if not isinstance(commit, str) or not _SHA.fullmatch(commit):
                raise AppError("invalid_github_response", "GitHub 没有返回有效的固定版本。", 502)
            listing = await self._get(client, f"{endpoint}/git/trees/{commit}", params={"recursive": "1"})
            raw_tree = listing.get("tree")
            if not isinstance(raw_tree, list):
                raise AppError("invalid_github_response", "GitHub 没有返回有效目录。", 502)
            if listing.get("truncated"):
                raise AppError("tree_limit", "GitHub 返回的仓库目录已被截断，无法获取完整目录，请选择更小的仓库。")
            if len(raw_tree) > MAX_TREE_ENTRIES:
                raise AppError("tree_limit", f"仓库目录超过 {MAX_TREE_ENTRIES:,} 条，请选择更小的仓库。")
            if any(not isinstance(item, dict) for item in raw_tree):
                raise AppError("invalid_github_response", "GitHub 返回了无效目录条目。", 502)
            tree = sorted((_entry(item) for item in raw_tree), key=lambda item: item["path"])
            if not any(item["supported"] for item in tree):
                raise AppError("no_readable_files", "当前仓库没有可读取的源码、文档或配置文件。")
            repo = {"full_name": full_name, "url": f"https://github.com/{full_name}", "description": metadata.get("description") or "", "default_branch": branch, "commit": commit, "tree": tree, "recommended_paths": [], "mode": "live"}
            pyproject = next((item for item in tree if item["path"] == "pyproject.toml" and item["supported"] and item["size"] <= MAX_FILE_BYTES), None)
            pyproject_text = None
            if pyproject:
                # Entry-point discovery is optional; ordinary metadata remains usable
                # when this single configuration file has unsupported text encoding.
                try:
                    pyproject_text = (await self._read_blob(client, endpoint, pyproject))["content"]
                except AppError as error:
                    if error.code not in {"binary_file", "invalid_encoding", "file_limit"}:
                        raise
            repo["recommended_paths"] = _recommend(tree, pyproject_text)
            return repo

    def _offline_preview(self, full_name: str) -> dict:
        canonical = next((name for name in FIXTURES if name.lower() == full_name.lower()), None)
        if canonical is None:
            raise AppError("offline_repository", "离线模式仅提供 dbader/schedule 和 pypa/sampleproject 两个简化样例。")
        files = FIXTURES[canonical]
        tree = [_entry({"path": path, "size": len(content.encode("utf-8")), "sha": blob_sha(content), "mode": "100644", "type": "blob"}) for path, content in sorted(files.items())]
        return {"full_name": canonical, "url": f"https://github.com/{canonical}", "description": "离线教学样例：简化的自造代码，不是上游仓库快照。", "default_branch": "offline-example", "commit": fixture_commit(canonical), "tree": tree, "recommended_paths": _recommend(tree, files.get("pyproject.toml")), "mode": "offline", "synthetic": True}

    async def _read_blob(self, client: httpx.AsyncClient, endpoint: str, entry: dict) -> dict:
        sha = entry.get("sha", "")
        if not isinstance(sha, str) or not _SHA.fullmatch(sha):
            raise AppError("invalid_snapshot", "文件快照缺少有效版本，请重新载入仓库。")
        blob = await self._get(client, f"{endpoint}/git/blobs/{sha}")
        if blob.get("encoding") != "base64" or not isinstance(blob.get("content"), str):
            raise AppError("invalid_github_response", "GitHub 没有返回可读取的文件内容。", 502)
        if blob.get("sha", sha) != sha:
            raise AppError("invalid_snapshot", "文件内容与所选版本不一致，请重新载入仓库。", 502)
        if len(blob["content"]) > MAX_FILE_BYTES * 2:
            raise AppError("file_limit", "单文件不能超过 4 MiB，请取消选择此文件。")
        try:
            payload = base64.b64decode("".join(blob["content"].split()), validate=True)
        except (ValueError, binascii.Error):
            raise AppError("invalid_github_response", "GitHub 文件编码格式异常。", 502) from None
        actual_sha = hashlib.sha1(b"blob " + str(len(payload)).encode() + b"\0" + payload).hexdigest()
        if actual_sha != sha.lower():
            raise AppError("invalid_snapshot", "文件内容与固定版本校验不一致，请重试。", 502)
        return self._decode_file(entry, payload)

    @staticmethod
    def _decode_file(entry: dict, payload: bytes) -> dict:
        if len(payload) > MAX_FILE_BYTES:
            raise AppError("file_limit", "单文件不能超过 4 MiB，请取消选择此文件。")
        if any(byte < 9 or 13 < byte < 32 or byte == 127 for byte in payload):
            raise AppError("binary_file", f"{entry['path']} 包含二进制数据，不能作为文本读取。")
        try:
            content = payload.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise AppError("invalid_encoding", f"{entry['path']} 不是 UTF-8 文本，暂不支持读取。") from None
        if content.startswith("version https://git-lfs.github.com/spec/v1"):
            raise AppError("binary_file", f"{entry['path']} 是 Git LFS 指针，暂不读取其外部内容。")
        return {"path": entry["path"], "content": content, "size": len(payload), "sha": entry["sha"]}

    async def read_files(self, repo: dict, paths: list[str]) -> list[dict]:
        if not paths:
            raise AppError("no_files", "请至少选择一个文件。")
        if len(paths) > MAX_FILES:
            raise AppError("file_count_limit", f"最多读取 {MAX_FILES:,} 个文件，请缩小选择范围。")
        if any(not _safe_path(path) for path in paths) or len(set(paths)) != len(paths):
            raise AppError("invalid_path", "文件路径无效或重复，请重新选择。")
        owner, name = parse_repo_url(repo.get("url", ""))
        commit = repo.get("commit", "")
        if not isinstance(commit, str) or not _SHA.fullmatch(commit):
            raise AppError("invalid_snapshot", "缺少有效仓库版本，请重新载入。")
        lookup = {entry["path"]: entry for entry in repo.get("tree", [])}
        entries = []
        for path in paths:
            entry = lookup.get(path)
            if entry is None:
                raise AppError("invalid_path", "文件不在当前版本目录中，请重新选择。")
            if not _supported(path, entry.get("mode", ""), entry.get("type", "")):
                raise AppError("unsupported_file", f"{path} 不属于支持的普通文本文件。")
            if entry.get("size", 0) > MAX_FILE_BYTES:
                raise AppError("file_limit", f"{path} 超过 4 MiB，请取消选择此文件。")
            entries.append(entry)
        if sum(entry.get("size", 0) for entry in entries) > MAX_TOTAL_BYTES:
            raise AppError("total_size_limit", "已选文件总大小超过 256 MiB，请缩小选择范围。")
        if self.settings.mode == "offline":
            full_name = repo.get("full_name", "")
            if full_name not in FIXTURES or repo.get("mode") != "offline" or commit != fixture_commit(full_name):
                raise AppError("invalid_snapshot", "离线样例版本不一致，请重新载入样例。")
            return [self._decode_file(entry, FIXTURES[full_name][entry["path"]].encode("utf-8")) for entry in entries]
        if repo.get("mode") == "offline":
            raise AppError("invalid_snapshot", "离线样例不能用于真实 GitHub 读取，请重新载入仓库。")
        endpoint = f"/repos/{quote(owner, safe='')}/{quote(name, safe='')}"
        files = []
        total = 0
        async with self._client() as client:
            for entry in entries:
                file = await self._read_blob(client, endpoint, entry)
                total += file["size"]
                if total > MAX_TOTAL_BYTES:
                    raise AppError("total_size_limit", "读取文本总大小超过 256 MiB，请缩小选择范围。")
                files.append(file)
        return files

    async def read_repository(self, repo: dict) -> dict:
        """Read the pinned public archive once, rather than one API call per file."""
        owner, name = parse_repo_url(repo.get("url", ""))
        commit = repo.get("commit", "")
        if not isinstance(commit, str) or not _SHA.fullmatch(commit):
            raise AppError("invalid_snapshot", "缺少有效仓库版本，请重新载入。")
        tree = [_entry(item) for item in repo.get("tree", [])]
        selected = [item for item in tree if item["supported"] and item["size"] <= MAX_FILE_BYTES]
        skipped = [{"path": item["path"], "reason": item["reason"]} for item in tree
                   if item["type"] != "tree" and (not item["supported"] or item["size"] > MAX_FILE_BYTES)]
        if len(selected) > MAX_FILES or sum(item["size"] for item in selected) > MAX_TOTAL_BYTES:
            raise AppError("total_size_limit", "整仓可读文本超过 100,000 个文件或 256 MiB，请按文件选择读取。")
        if not selected:
            raise AppError("no_files", "仓库没有可读取的文本文件。")
        if self.settings.mode == "offline":
            files = await self.read_files(repo, [item["path"] for item in selected])
        else:
            url = f"https://codeload.github.com/{quote(owner, safe='')}/{quote(name, safe='')}/zip/{commit}"
            with tempfile.TemporaryFile() as archive:
                try:
                    async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10), trust_env=False,
                                                 proxy=self.settings.github_proxy or None, transport=self.transport) as client:
                        async with client.stream("GET", url) as response:
                            response.raise_for_status()
                            downloaded = 0
                            async for block in response.aiter_bytes():
                                downloaded += len(block)
                                if downloaded > MAX_TOTAL_BYTES:
                                    raise AppError("archive_limit", "仓库压缩包超过 256 MiB，请按文件选择读取。")
                                archive.write(block)
                except httpx.TimeoutException:
                    raise AppError("github_timeout", "下载仓库快照超时，请检查网络后重试。", 504) from None
                except httpx.HTTPError:
                    raise AppError("github_unavailable", "无法下载该固定版本的公开仓库快照，请检查网络和版本后重试。", 502) from None
                archive.seek(0)
                files = await asyncio.to_thread(self._read_archive, archive, selected, skipped)
        readable = {item["path"] for item in files}
        skipped_reasons = {item["path"]: item["reason"] for item in skipped}
        for item in tree:
            item["recommended"] = item["path"] in repo.get("recommended_paths", [])
            if item["path"] in skipped_reasons:
                item.update(supported=False, reason=skipped_reasons[item["path"]])
        summary = {"loaded_files": len(files), "loaded_bytes": sum(item["size"] for item in files), "skipped": skipped}
        return {"repo": {**repo, "tree": tree, "recommended_paths": [p for p in repo.get("recommended_paths", []) if p in readable],
                         "import_summary": summary}, "files": files}

    def _read_archive(self, archive, selected, skipped):
        lookup = {item["path"]: item for item in selected}
        files, found = [], set()
        try:
            with zipfile.ZipFile(archive) as snapshot:
                for member in snapshot.infolist():
                    if member.is_dir() or "/" not in member.filename:
                        continue
                    path = member.filename.split("/", 1)[1]
                    entry = lookup.get(path)
                    if entry is None:
                        continue
                    if member.file_size != entry["size"]:
                        raise AppError("invalid_snapshot", "快照文件大小与固定版本不一致，请重新载入。", 502)
                    payload = snapshot.read(member)
                    sha = hashlib.sha1(b"blob " + str(len(payload)).encode() + b"\0" + payload).hexdigest()
                    if sha != entry["sha"]:
                        raise AppError("invalid_snapshot", "快照文件与固定版本校验不一致，请重新载入。", 502)
                    found.add(path)
                    try:
                        files.append(self._decode_file(entry, payload))
                    except AppError as error:
                        if error.code not in {"binary_file", "invalid_encoding"}:
                            raise
                        skipped.append({"path": path, "reason": error.message})
        except (zipfile.BadZipFile, EOFError):
            raise AppError("invalid_snapshot", "仓库压缩包不完整或格式无效，请重试。", 502) from None
        if found != lookup.keys():
            raise AppError("invalid_snapshot", "仓库快照缺少固定目录中的文件，请重新载入。", 502)
        return files
