"""Locate readable source in the saved old and new sides of a review."""
from .domain import AppError


def snapshot_sources(snapshot, paths=None):
    sources = {}
    for file in snapshot['files']:
        if paths is not None and file['path'] not in paths and file['old_path'] not in paths:
            continue
        if file['before'] is not None:
            sources.setdefault(('old', file['old_path']), file['before'])
        if file['after'] is not None:
            sources.setdefault(('new', file['path']), file['after'])
    for file in snapshot.get('context_files', []):
        if paths is None or file['path'] in paths:
            sources.setdefault(('new', file['path']), file['content'])
    return sources


def read_snapshot_source(snapshot, path, side):
    content = snapshot_sources(snapshot, {path}).get((side, path))
    if content is None:
        raise AppError('source_not_found', '文件不在这次审阅的固定快照中。', 404)
    return {'path': path, 'side': side, 'content': content, 'fingerprint': snapshot['fingerprint'],
            'line_count': len(content.splitlines())}
