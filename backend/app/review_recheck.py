"""Compare the same finding in two frozen Git inputs. Only a person records the verdict."""
from difflib import unified_diff
from pathlib import Path

from .domain import AppError
from .local_repository import capture_repository
from .review import prepare_batches
from .review_context import attach_context
from .review_source import snapshot_sources


OUTCOME_LABELS = {'pending': '待核对', 'fixed': '已确认修复', 'still_present': '问题仍在'}


def _target_path(snapshot, location):
    path = location['path']
    if location['side'] == 'old':
        for file in snapshot['files']:
            if file['old_path'] == path:
                return file['path']
    return path


def _cited_files(original, finding):
    """Primary location first. Its supporting references can include unchanged callers."""
    files = {}
    for location in [finding['location'], *finding['evidence']]:
        path = _target_path(original, location)
        files.setdefault(path, []).append(location)
    return files


def _current_path(current, path):
    if any(file['path'] == path for file in current['files']):
        return path
    for file in current['files']:
        if file['status'] == 'R' and file['old_path'] == path:
            return file['path']
    return path


def capture_recheck(original, finding, rid):
    paths = list(_cited_files(original, finding))
    options = {**original['options'], 'retain_paths': paths}
    current = capture_repository(**options)
    if Path(current['repo_path']) != Path(original['repo_path']):
        raise AppError('repository_changed', '原目录已不再指向同一个 Git 仓库。', 409)
    attach_context(current)
    related_paths = {_current_path(current, path) for path in paths}
    current['recheck_of'] = {
        'review_id': rid, 'finding_id': finding['id'], 'title': finding['title'], 'trigger': finding['trigger'],
        'related_batches': [i for i, batch in enumerate(prepare_batches(current)) if related_paths.intersection(batch['paths'])],
    }
    return current


def _target_content(snapshot, path):
    for file in snapshot['files']:
        if file['path'] == path:
            return file['after'], file['skipped']
    for file in snapshot.get('context_files', []):
        if file['path'] == path:
            return file['content'], None
    if path in snapshot.get('absent_paths', []):
        return None, None
    return None, '该路径不在此次捕获的可读文件中。'


def compare_evidence(original, current, finding):
    comparisons = []
    for path, references in _cited_files(original, finding).items():
        target_path = _current_path(current, path)
        before, before_error = _target_content(original, path)
        after, after_error = _target_content(current, target_path)
        reason = before_error or after_error
        if reason:
            state = 'unavailable'
        elif before is not None and after is None:
            state = 'removed'
        elif before is None and after is not None:
            state = 'added'
        elif before != after or path != target_path:
            state = 'changed'
        else:
            state = 'unchanged'
        diff = ''
        if state in {'changed', 'added', 'removed'}:
            diff = '\n'.join(unified_diff((before or '').splitlines(), (after or '').splitlines(),
                                          fromfile=path if before is not None else '/dev/null',
                                          tofile=target_path if after is not None else '/dev/null', lineterm=''))
        # Show the actual cited side, even when the original issue was a deletion.
        ref = references[0]
        text = before
        if ref['side'] == 'old':
            text = snapshot_sources(original, {ref['path']}).get(('old', ref['path']))
        lines = (text or '').splitlines()
        start = max(1, ref['start_line'] - 3)
        end = min(len(lines), ref['end_line'] + 3)
        comparisons.append({'path': path, 'current_path': target_path, 'state': state, 'reason': reason,
                            'diff': diff, 'reference': ref, 'excerpt_start': start,
                            'excerpt': '\n'.join(lines[start - 1:end])})
    return comparisons
