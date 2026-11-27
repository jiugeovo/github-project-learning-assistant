"""Read local Git changes into immutable snapshots; never modify the repository."""
from __future__ import annotations

import difflib
import hashlib
import json
import os
from pathlib import Path
import subprocess

from .domain import AppError, MAX_FILE_BYTES, MAX_TOTAL_BYTES
from .github import _supported, parse_repo_url


def _git(root: Path, *args: str, input=None) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
    env['GIT_OPTIONAL_LOCKS'] = '0'
    try:
        # The editor starts Python without a console. Keep Git's pipes independent
        # so a Windows console host cannot keep their write handles open.
        result = subprocess.run(
            ['git', '--no-pager', '-c', 'core.fsmonitor=false', '-C', str(root), *args],
            input=input, stdin=subprocess.DEVNULL if input is None else None,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
    except FileNotFoundError:
        raise AppError('git_not_installed', '找不到 Git，请安装 Git 后重试。', 503) from None
    except subprocess.TimeoutExpired:
        raise AppError('git_timeout', '读取 Git 仓库超时，请缩小改动范围后重试。', 504) from None
    if result.returncode:
        raise AppError('invalid_repository', '无法读取 Git 仓库或指定版本，请检查目录、分支及仓库是否已有提交。')
    return result.stdout


def _commit(root, ref):
    return _git(root, 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}').decode().strip()


def _tree(root, commit):
    tree = {}
    for item in _git(root, 'ls-tree', '-rlz', '--full-tree', commit).split(b'\0'):
        if item:
            meta, path = item.split(b'\t', 1)
            mode, _, sha, size = meta.decode().split()
            tree[path.decode('utf-8')] = (mode, sha, int(size) if size != '-' else 0)
    return tree


def _index(root):
    entries = {}
    for item in _git(root, 'ls-files', '--stage', '-z').split(b'\0'):
        if item:
            meta, path = item.split(b'\t', 1)
            mode, sha, stage = meta.decode().split()
            if stage != '0':
                raise AppError('unmerged_repository', '仓库存在未解决的合并冲突，请先处理冲突。', 409)
            entries[path.decode('utf-8')] = (mode, sha, None)
    return entries


def _changes(root, scope, base, target, include_untracked):
    args = ['diff', '--name-status', '-z', '--find-renames', '--no-ext-diff', '--no-textconv', '--ignore-submodules=dirty']
    args += ['--cached', base] if scope == 'staged' else [base, target] if scope == 'branch' else [base]
    parts = _git(root, *args, '--').split(b'\0')
    changes, i = [], 0
    while i < len(parts) and parts[i]:
        status, old = parts[i].decode()[0], parts[i + 1].decode('utf-8')
        if status == 'R':
            new, i = parts[i + 2].decode('utf-8'), i + 3
        else:
            new, i = old, i + 2
        changes.append((status, old, new))
    if scope == 'worktree' and include_untracked:
        changes += [('A', path.decode('utf-8'), path.decode('utf-8')) for path in
                    _git(root, 'ls-files', '--others', '--exclude-standard', '-z').split(b'\0') if path]
    return sorted(changes, key=lambda item: item[2])


def _untracked(root):
    return [p.decode('utf-8') for p in _git(root, 'ls-files', '--others', '--exclude-standard', '-z').split(b'\0') if p]


def _object(root, entry):
    if entry is None:
        return None
    size = entry[2] if entry[2] is not None else int(_git(root, 'cat-file', '-s', entry[1]))
    if size > MAX_FILE_BYTES:
        raise ValueError('文件超过 4 MiB')
    return _git(root, 'cat-file', 'blob', entry[1])


def _working(root, path):
    file = root / path
    if file.is_symlink() or not file.resolve().is_relative_to(root):
        raise ValueError('符号链接或路径超出所选仓库')
    if not file.exists():
        return None
    if not file.is_file():
        raise ValueError('不是普通文件')
    if file.stat().st_size > MAX_FILE_BYTES:
        raise ValueError('文件超过 4 MiB')
    return file.read_bytes()


def _decode(payload):
    if payload is None:
        return None
    if b'\0' in payload:
        raise ValueError('二进制文件')
    try:
        return payload.decode('utf-8')
    except UnicodeDecodeError:
        raise ValueError('文件不是 UTF-8 文本') from None


def _context_sources(root, scope, tree, include_untracked):
    paths = dict(tree)
    if scope == 'worktree' and include_untracked:
        paths.update({path: None for path in _untracked(root)})
    eligible, skipped = [], []
    for path, entry in sorted(paths.items()):
        name = Path(path).name.lower()
        if name == '.env' or name.startswith('.env.') or name in {'.npmrc', '.pypirc'}:
            skipped.append({'path': path, 'reason': '敏感配置'})
        elif not _supported(path) or (entry and entry[0] not in {'100644', '100755'}):
            skipped.append({'path': path, 'reason': '类型不支持或链接/子模块'})
        else:
            eligible.append((path, entry))
    objects = {}
    if scope != 'worktree' and eligible:
        query = b''.join((entry[1] + '\n').encode() for _, entry in eligible)
        sizes = _git(root, 'cat-file', '--batch-check', input=query).splitlines()
        selected, total = [], 0
        for (path, entry), meta in zip(eligible, sizes):
            size = int(meta.split()[2])
            if size > MAX_FILE_BYTES or total + size > MAX_TOTAL_BYTES:
                skipped.append({'path': path, 'reason': '超过索引读取预算'})
            else:
                selected.append((path, entry))
                total += size
        payload = _git(root, 'cat-file', '--batch', input=b''.join((entry[1] + '\n').encode() for _, entry in selected))
        offset = 0
        for path, _ in selected:
            end = payload.index(b'\n', offset)
            size = int(payload[offset:end].split()[2])
            objects[path] = payload[end + 1:end + 1 + size]
            offset = end + size + 2
        eligible = selected
    files, manifest, hashes, total = [], [], {}, 0
    for path, _ in eligible:
        try:
            raw = _working(root, path) if scope == 'worktree' else objects[path]
            if raw is None:
                continue
            if total + len(raw) > MAX_TOTAL_BYTES:
                raise ValueError('超过索引读取预算')
            content = _decode(raw)
            digest = hashlib.sha256(raw).hexdigest()
            files.append({'path': path, 'content': content})
            manifest.append((path, digest))
            total += len(raw)
            if scope == 'worktree':
                hashes[path] = digest
        except (ValueError, OSError) as error:
            skipped.append({'path': path, 'reason': str(error) if isinstance(error, ValueError) else '文件无法读取'})
    manifest.extend((entry['path'], entry['reason']) for entry in skipped)
    identity = hashlib.sha256(json.dumps(sorted(manifest), ensure_ascii=False).encode()).hexdigest()
    summary = {'indexed_files': len(files), 'bytes': total, 'skipped_count': len(skipped), 'skipped': skipped[:200]}
    return files, summary, identity, hashes


def repository_root(repo_path: str) -> Path:
    requested = Path(repo_path).expanduser()
    if not requested.is_dir():
        raise AppError('invalid_repository', '请选择存在的本地 Git 仓库目录。')
    return Path(_git(requested.resolve(), 'rev-parse', '--show-toplevel').decode('utf-8').strip()).resolve()


def read_local_project(repo_path):
    root = repository_root(repo_path)
    commit = _commit(root, 'HEAD')
    ref = _git(root, 'rev-parse', '--abbrev-ref', 'HEAD').decode('utf-8').strip()
    tree = _tree(root, commit)
    files, summary, _, _ = _context_sources(root, 'branch', tree, False)
    metadata = [{'path': f['path'], 'type': 'blob', 'size': tree[f['path']][2],
                 'sha': tree[f['path']][1], 'supported': True, 'recommended': False} for f in files]
    return {'repo': {'source': 'local', 'local_path': str(root), 'full_name': root.name,
                     'url': '', 'description': '', 'commit': commit, 'default_branch': ref,
                     'tree': metadata, 'recommended_paths': [],
                     'import_summary': {'loaded_files': len(files), 'loaded_bytes': summary['bytes'],
                                        'skipped': summary['skipped'], 'skipped_count': summary['skipped_count']}},
            'files': [{**f, 'sha': tree[f['path']][1]} for f in files]}


def match_review_repository(repo, repo_path):
    root = repository_root(repo_path)
    if repo.get('source') == 'local':
        matches = root == Path(repo['local_path'])
    else:
        try:
            origin = _git(root, 'config', '--get', 'remote.origin.url').decode('utf-8').strip()
            for prefix in ('git@github.com:', 'ssh://git@github.com/'):
                if origin.startswith(prefix):
                    origin = 'https://github.com/' + origin[len(prefix):]
                    break
            matches = '/'.join(parse_repo_url(origin)).casefold() == repo['full_name'].casefold()
        except AppError:
            matches = False
    if not matches:
        raise AppError('different_project', '请选择当前项目的本地 Git 仓库。GitHub 项目需要匹配的 origin 地址。', 409)
    return str(root)


def capture_repository(repo_path: str, scope='worktree', *, base_ref='main', head_ref='HEAD', include_untracked=False,
                       context_mode='direct', retain_paths=()):
    root = repository_root(repo_path)
    if scope not in {'worktree', 'staged', 'branch'}:
        raise AppError('invalid_scope', '请选择工作区、暂存区或分支改动。')
    if context_mode not in {'direct', 'crossfile', 'agent'}:
        raise AppError('invalid_context_mode', '请选择有效的审阅方式。')
    with_context = context_mode in {'crossfile', 'agent'}
    head = _commit(root, head_ref if scope == 'branch' else 'HEAD')
    base = _git(root, 'merge-base', _commit(root, base_ref), head).decode().strip() if scope == 'branch' else head
    before_tree = _tree(root, base)
    after_tree = _tree(root, head) if scope == 'branch' else _index(root)
    changes = _changes(root, scope, base, head, include_untracked)
    files, captured_bytes, working_hashes = [], 0, {}
    for status, old, path in changes:
        item = {'path': path, 'old_path': old, 'status': status, 'before': None, 'after': None, 'diff': '', 'skipped': None}
        before = before_tree.get(old)
        after = after_tree.get(path)
        try:
            if any(Path(p).name.lower() == '.env' or Path(p).name.lower().startswith('.env.') or
                   Path(p).name.lower() in {'.npmrc', '.pypirc'} for p in (old, path)):
                raise ValueError('本地敏感配置默认排除')
            if not (_supported(old) or _supported(path)):
                raise ValueError('不支持的文件类型或构建产物')
            if any(entry is not None and entry[0] not in {'100644', '100755'} for entry in (before, after)):
                raise ValueError('符号链接或子模块不读取')
            old_bytes = _object(root, before)
            new_bytes = _working(root, path) if scope == 'worktree' else _object(root, after)
            if captured_bytes + len(old_bytes or b'') + len(new_bytes or b'') > MAX_TOTAL_BYTES:
                raise ValueError('本次快照超过 256 MiB 读取预算')
            item['before'], item['after'] = _decode(old_bytes), _decode(new_bytes)
            item['before_sha256'] = hashlib.sha256(old_bytes).hexdigest() if old_bytes is not None else None
            item['after_sha256'] = hashlib.sha256(new_bytes).hexdigest() if new_bytes is not None else None
            captured_bytes += len(old_bytes or b'') + len(new_bytes or b'')
            if scope == 'worktree':
                working_hashes[path] = item['after_sha256']
            item['diff'] = '\n'.join(difflib.unified_diff((item['before'] or '').splitlines(), (item['after'] or '').splitlines(),
                                                       fromfile='a/' + old, tofile='b/' + path, lineterm=''))
            if not item['diff']:
                item['skipped'] = '仅路径、文件属性或换行形式变化，没有可审阅的文本修改'
        except (ValueError, OSError) as error:
            item.update(before=None, after=None, skipped=str(error) if isinstance(error, ValueError) else '文件无法读取，请检查是否正在修改或访问权限')
        files.append(item)
    context_files, context_summary, context_identity = [], {}, None
    if with_context:
        context_files, context_summary, context_identity, context_hashes = _context_sources(root, scope, after_tree, include_untracked)
        working_hashes.update(context_hashes)
    # A fix may restore a cited file to HEAD or change only its caller. Keep the
    # original finding's tracked evidence even if it disappeared from the diff.
    retain = set(retain_paths) - {file['path'] for file in files}
    retained_files = []
    if retain:
        if with_context:
            retained_files = [file for file in context_files if file['path'] in retain]
        else:
            selected_tree = {path: after_tree[path] for path in retain if path in after_tree}
            retained_files, _, context_identity, retained_hashes = _context_sources(root, scope, selected_tree, False)
            working_hashes.update(retained_hashes)
    # Immutable Git objects need no second read. Worktree/index inputs do.
    if scope != 'branch':
        if _commit(root, 'HEAD') != head or _changes(root, scope, base, head, include_untracked) != changes or _index(root) != after_tree:
            raise AppError('repository_changed', '捕获过程中仓库发生变化，请重新预览。', 409)
        for path, expected in working_hashes.items():
            try:
                actual = _working(root, path)
            except (ValueError, OSError):
                raise AppError('repository_changed', '捕获过程中文件发生变化，请重新预览。', 409) from None
            if (hashlib.sha256(actual).hexdigest() if actual is not None else None) != expected:
                raise AppError('repository_changed', '捕获过程中文件发生变化，请重新预览。', 409)
    identity = {'repo_path': str(root), 'scope': scope, 'base_commit': base, 'target_commit': head if scope == 'branch' else None,
                'files': [{k: f.get(k) for k in ('path', 'old_path', 'status', 'before_sha256', 'after_sha256', 'skipped')} for f in files]}
    if context_identity:
        identity['context_fingerprint'] = context_identity
    fingerprint = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    result = {**identity, 'files': files, 'fingerprint': fingerprint,
            'untracked_paths': _untracked(root) if scope == 'worktree' else [],
            'options': {'repo_path': str(root), 'scope': scope, 'base_ref': base_ref, 'head_ref': head_ref, 'include_untracked': include_untracked}}
    if with_context:
        result.update(_context_input=context_files, context_summary=context_summary)
        result['options']['context_mode'] = context_mode
    if retain_paths:
        result['options']['retain_paths'] = sorted(set(retain_paths))
        result['context_files'] = retained_files
        # A previously added file can disappear from the diff altogether.
        # Absence in this Git scope is distinct from a skipped, unreadable file.
        result['absent_paths'] = sorted(retain.difference(after_tree))
    return result
