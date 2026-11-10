import sqlite3
from app.retrieval_index import SnapshotIndex


def test_variants_preserve_exact_outputs_and_reopen(tmp_path):
    files = [
        {'path': 'src/jobs.py', 'content': 'def schedule_job(value):\n    """安排任务 with λ unicode."""\n    return execute_job(value)\n\ndef execute_job(value):\n    return value + 1\n'},
        {'path': 'src/main.ts', 'content': 'export function normalizeLabel(value: string) {\n return value.trim()\n}\n'},
    ]
    queries = ['', 'schedule_job', 'normalizeLabel', '任务', 'lambda unicode', '"*():-', 'value', 'execute_job OR *']
    indexes = {}
    for mode in ('baseline', 'contentless', 'compressed'):
        path = tmp_path / f'{mode}.sqlite3'
        SnapshotIndex(path, storage_mode=mode).build(files)
        indexes[mode] = SnapshotIndex(path)  # Read format from stored bytes, not caller settings.
        with sqlite3.connect(path) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            assert ('search_content' in tables) == (mode == 'baseline')
            payload, counts = conn.execute('SELECT payload, counts FROM chunks LIMIT 1').fetchone()
            assert isinstance(payload, bytes) == (mode == 'compressed')
            assert isinstance(counts, bytes) == (mode == 'compressed')
    for query in queries:
        for history in ([], [{'role': 'user', 'content': 'schedule_job'}]):
            expected = indexes['baseline'].select_chunks(query, history)
            assert indexes['contentless'].select_chunks(query, history) == expected
            assert indexes['compressed'].select_chunks(query, history) == expected


def test_modes_rebuild_into_each_other(tmp_path):
    path = tmp_path / 'migrate.sqlite3'
    files = [{'path': 'a.py', 'content': 'def needle():\n return 1'}]
    for mode in ('baseline', 'contentless', 'compressed', 'baseline'):
        SnapshotIndex(path, storage_mode=mode).build(files)
        assert SnapshotIndex(path).select_chunks('needle')[0]['path'] == 'a.py'
