import asyncio
import base64

import httpx
import pytest

from app.config import Settings
from app.domain import AppError, MAX_FILE_BYTES, MAX_FILES, MAX_TOTAL_BYTES, MAX_TREE_ENTRIES
from app.fixtures import blob_sha
from app.github import GitHubClient, parse_repo_url


COMMIT = "a" * 40
SOURCE = "class Scheduler:\n    pass\n"
CONFIG = '[project.scripts]\nlearn = "demo:main"\n'


def run(coro):
    return asyncio.run(coro)


def make_client(*, source=SOURCE, overrides=None, mode="live"):
    calls = []
    data = {
        "/repos/owner/demo": {"private": False, "default_branch": "feature/readme", "description": "Example"},
        "/repos/owner/demo/commits/feature/readme": {"sha": COMMIT},
        f"/repos/owner/demo/git/trees/{COMMIT}": {"truncated": False, "tree": [
            {"path": "src/demo/__init__.py", "mode": "100644", "type": "blob", "sha": blob_sha(source), "size": len(source.encode())},
            {"path": "pyproject.toml", "mode": "100644", "type": "blob", "sha": blob_sha(CONFIG), "size": len(CONFIG.encode())},
            {"path": "docs", "mode": "040000", "type": "tree", "sha": "b" * 40},
            {"path": "linked.py", "mode": "120000", "type": "blob", "sha": "c" * 40, "size": 8},
            {"path": "dependency.py", "mode": "160000", "type": "commit", "sha": "d" * 40},
            {"path": "image.png", "mode": "100644", "type": "blob", "sha": "e" * 40, "size": 10},
        ]},
    }
    for text in (source, CONFIG):
        sha = blob_sha(text)
        data[f"/repos/owner/demo/git/blobs/{sha}"] = {"sha": sha, "encoding": "base64", "content": base64.b64encode(text.encode()).decode(), "size": len(text.encode())}
    data.update(overrides or {})

    def handle(request):
        calls.append(request)
        assert request.url.host == "api.github.com"
        value = data[request.url.path]
        if isinstance(value, httpx.Response):
            return value
        if isinstance(value, Exception):
            raise value
        return httpx.Response(200, json=value)

    client = GitHubClient(Settings(mode=mode), transport=httpx.MockTransport(handle))
    return client, calls


@pytest.mark.parametrize("url", [
    "http://github.com/owner/repo", "https://github.com.evil.test/owner/repo",
    "https://evil.test/owner/repo", "https://user@github.com/owner/repo",
    "https://github.com/owner/repo/tree/main", "https://github.com/owner/repo?x=1",
    "https://github.com/owner/repo#readme", "https://github.com/owner/%2e%2e",
    "https://github.com:123/owner/repo", "https://github.com/../repo",
    "https://github.com/owner", "https://github.com/owner/",
])
def test_invalid_repo_urls(url):
    with pytest.raises(AppError) as raised:
        parse_repo_url(url)
    assert raised.value.code == "invalid_url"


def test_canonical_repo_url_accepts_git_suffix():
    assert parse_repo_url(" https://github.com/owner/demo.git/ ") == ("owner", "demo")


def test_preview_pins_commit_and_reads_content_by_blob_sha():
    client, calls = make_client()
    repo = run(client.preview("https://github.com/owner/demo"))
    assert repo["commit"] == COMMIT
    assert repo["default_branch"] == "feature/readme"
    assert repo["recommended_paths"][0] == "src/demo/__init__.py"
    assert "命令行入口" in next(item for item in repo["tree"] if item["path"] == "src/demo/__init__.py")["reason"]
    tree_request = next(request for request in calls if "/git/trees/" in request.url.path)
    assert tree_request.url.params["recursive"] == "1"
    count_before_read = len(calls)
    files = run(client.read_files(repo, ["src/demo/__init__.py"]))
    assert files == [{"path": "src/demo/__init__.py", "content": SOURCE, "size": len(SOURCE.encode()), "sha": blob_sha(SOURCE)}]
    assert len(calls) == count_before_read + 1
    assert calls[-1].url.path.endswith("/git/blobs/" + blob_sha(SOURCE))


@pytest.mark.parametrize(("path", "code"), [("linked.py", "unsupported_file"), ("dependency.py", "unsupported_file"), ("image.png", "unsupported_file"), ("docs", "unsupported_file"), ("missing.py", "invalid_path"), ("../secret.py", "invalid_path")])
def test_only_existing_regular_whitelisted_files_are_read(path, code):
    client, calls = make_client()
    repo = run(client.preview("https://github.com/owner/demo"))
    before = len(calls)
    with pytest.raises(AppError) as raised:
        run(client.read_files(repo, [path]))
    assert raised.value.code == code
    assert len(calls) == before


@pytest.mark.parametrize(("response", "code"), [
    (httpx.Response(404), "repository_not_found"),
    (httpx.Response(429), "github_rate_limited"),
    (httpx.Response(403, headers={"x-ratelimit-remaining": "0"}), "github_rate_limited"),
    (httpx.Response(403, text="secondary rate limit"), "github_rate_limited"),
    (httpx.Response(401, text="secret-value-never-echo"), "github_forbidden"),
    (httpx.Response(503, text="secret-value-never-echo"), "github_unavailable"),
    (httpx.Response(301, headers={"location": "https://evil.example"}), "repository_moved"),
    (httpx.Response(200, text="not-json"), "invalid_github_response"),
    (httpx.ReadTimeout("secret-value-never-echo"), "github_timeout"),
    (httpx.ConnectError("secret-value-never-echo"), "github_unavailable"),
])
def test_errors_are_distinct_and_do_not_echo_upstream_secrets(response, code):
    client, _ = make_client(overrides={"/repos/owner/demo": response})
    with pytest.raises(AppError) as raised:
        run(client.preview("https://github.com/owner/demo"))
    assert raised.value.code == code
    assert "secret-value" not in raised.value.message


def test_private_repo_rejected_even_with_valid_token():
    client, _ = make_client(overrides={"/repos/owner/demo": {"private": True, "default_branch": "main"}})
    with pytest.raises(AppError, match="公开仓库"):
        run(client.preview("https://github.com/owner/demo"))


@pytest.mark.parametrize("listing", [
    {"truncated": True, "tree": []},
    {"tree": [{}] * (MAX_TREE_ENTRIES + 1)},
])
def test_tree_limit(listing):
    client, _ = make_client(overrides={f"/repos/owner/demo/git/trees/{COMMIT}": listing})
    with pytest.raises(AppError) as raised:
        run(client.preview("https://github.com/owner/demo"))
    assert raised.value.code == "tree_limit"
    assert ("已被截断" if listing.get("truncated") else f"{MAX_TREE_ENTRIES:,}") in raised.value.message


def test_preview_accepts_tree_above_previous_limit():
    entries = [
        {"path": f"module{i}.py", "mode": "100644", "type": "blob", "sha": blob_sha(SOURCE), "size": len(SOURCE.encode())}
        for i in range(10_001)
    ]
    client, _ = make_client(overrides={f"/repos/owner/demo/git/trees/{COMMIT}": {"truncated": False, "tree": entries}})
    repo = run(client.preview("https://github.com/owner/demo"))
    assert len(repo["tree"]) == 10_001
    assert repo["recommended_paths"]


def test_python_source_required():
    client, _ = make_client(overrides={f"/repos/owner/demo/git/trees/{COMMIT}": {"tree": []}})
    with pytest.raises(AppError) as raised:
        run(client.preview("https://github.com/owner/demo"))
    assert raised.value.code == "no_readable_files"


def test_file_count_duplicates_and_size_limits_before_network():
    client, calls = make_client()
    repo = run(client.preview("https://github.com/owner/demo"))
    before = len(calls)
    for paths, code in [([], "no_files"), (["src/demo/__init__.py"] * (MAX_FILES + 1), "file_count_limit"), (["src/demo/__init__.py"] * 2, "invalid_path")]:
        with pytest.raises(AppError) as raised:
            run(client.read_files(repo, paths))
        assert raised.value.code == code
    entry = next(item for item in repo["tree"] if item["path"] == "src/demo/__init__.py")
    entry["size"] = MAX_FILE_BYTES + 1
    with pytest.raises(AppError) as raised:
        run(client.read_files(repo, [entry["path"]]))
    assert raised.value.code == "file_limit"
    repo["tree"] = [{**entry, "path": f"module{i}.py", "size": MAX_FILE_BYTES} for i in range(MAX_TOTAL_BYTES // MAX_FILE_BYTES + 1)]
    with pytest.raises(AppError) as raised:
        run(client.read_files(repo, [item["path"] for item in repo["tree"]]))
    assert raised.value.code == "total_size_limit"
    assert len(calls) == before


@pytest.mark.parametrize(("payload", "code"), [
    (b"hello\x00world", "binary_file"), (b"\xff", "invalid_encoding"),
    (b"x" * (MAX_FILE_BYTES + 1), "file_limit"),
    (b"version https://git-lfs.github.com/spec/v1\noid sha256:abc", "binary_file"),
], ids=["binary", "non-utf8", "oversize", "lfs-pointer"])
def test_decode_rejects_binary_encoding_and_oversize(payload, code):
    with pytest.raises(AppError) as raised:
        GitHubClient._decode_file({"path": "module.py", "sha": COMMIT}, payload)
    assert raised.value.code == code


def test_decode_utf8_with_bom_and_chinese():
    payload = b"\xef\xbb\xbf" + "说明 = '中文'\n".encode()
    file = GitHubClient._decode_file({"path": "module.py", "sha": COMMIT}, payload)
    assert file["content"] == "说明 = '中文'\n"
    assert file["size"] == len(payload)


def test_blob_hash_mismatch_rejected():
    client, _ = make_client(overrides={f"/repos/owner/demo/git/blobs/{blob_sha(SOURCE)}": {"sha": blob_sha(SOURCE), "encoding": "base64", "content": base64.b64encode(b"altered").decode()}})
    repo = run(client.preview("https://github.com/owner/demo"))
    with pytest.raises(AppError) as raised:
        run(client.read_files(repo, ["src/demo/__init__.py"]))
    assert raised.value.code == "invalid_snapshot"


def test_offline_samples_are_deterministic_and_disjoint():
    client = GitHubClient(Settings(mode="offline"))
    schedule = run(client.preview("https://github.com/dbader/schedule"))
    sample = run(client.preview("https://github.com/pypa/sampleproject"))
    assert schedule["synthetic"] is True
    assert schedule["mode"] == "offline"
    assert schedule["commit"] == run(client.preview(schedule["url"]))["commit"]
    assert schedule["commit"] != sample["commit"]
    files = run(client.read_files(schedule, schedule["recommended_paths"]))
    assert any("class Scheduler" in file["content"] for file in files)
    assert not any("Hello from the sample package" in file["content"] for file in files)
    with pytest.raises(AppError) as raised:
        run(client.preview("https://github.com/other/repository"))
    assert raised.value.code == "offline_repository"
    schedule["commit"] = "f" * 40
    with pytest.raises(AppError) as raised:
        run(client.read_files(schedule, ["schedule/__init__.py"]))
    assert raised.value.code == "invalid_snapshot"
