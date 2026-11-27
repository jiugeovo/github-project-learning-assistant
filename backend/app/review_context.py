"""Build M2 evidence from one frozen target version, retaining selected files."""
from pathlib import Path
import tempfile
import time

from .retrieval_index import SnapshotIndex
from .review import prepare_batches


def attach_context(snapshot):
    files = snapshot.pop('_context_input', None)
    if files is None:
        return
    started = time.perf_counter()
    sources = {file['path']: file['content'] for file in files}
    contexts = []
    retained = {file['path']: file['content'] for file in snapshot.get('context_files', [])}
    with tempfile.TemporaryDirectory(prefix='yuema-review-index-') as temporary:
        index = SnapshotIndex(Path(temporary) / 'index.sqlite3')
        index.build(files)
        for batch in prepare_batches(snapshot):
            diff = [e for unit in batch['units'] for e in unit['evidence'] if e['side'] == 'new']
            changed = [{'path': e['path'], 'start_line': min(e['changed_lines']), 'end_line': max(e['changed_lines'])}
                       for e in diff if e['changed_lines']]
            related = index.review_context(changed)
            evidence, length = [], 0
            omitted = 0
            for chunk in related['chunks']:
                if any(e['path'] == chunk['path'] and e['start_line'] <= chunk['start_line']
                       and e['end_line'] >= chunk['end_line'] for e in diff):
                    continue
                if len(evidence) >= 8 or length + len(chunk['text']) > 14000:
                    omitted += 1
                    continue
                content = sources[chunk['path']]
                assert '\n'.join(content.splitlines()[chunk['start_line'] - 1:chunk['end_line']]) == chunk['text']
                evidence.append({k: chunk[k] for k in ('path', 'start_line', 'end_line', 'text', 'kind')} |
                                {'id': f'X{len(evidence) + 1}', 'side': 'new', 'changed_lines': []})
                retained[chunk['path']] = content
                length += len(chunk['text'])
            contexts.append({'symbols': [{k: symbol[k] for k in ('qualified', 'name')} for symbol in related['symbols']],
                             'evidence': evidence, 'chars': length, 'omitted_candidates': omitted})
    snapshot['context_batches'] = contexts
    if snapshot.get('options', {}).get('context_mode') == 'agent':
        # The temporary index goes away after preview. Keep the captured target
        # bytes once, including unchanged callers and consumers outside M2's top hits.
        saved_changes = {file['path'] for file in snapshot['files'] if file['after'] is not None}
        retained = {path: text for path, text in sources.items() if path not in saved_changes}
    snapshot['context_files'] = [{'path': path, 'content': content} for path, content in sorted(retained.items())]
    snapshot['context_summary']['build_ms'] = round((time.perf_counter() - started) * 1000)
