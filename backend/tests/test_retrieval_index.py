"""Index lifecycle tests plus all existing retrieval invariants on the new backend."""
import importlib
from functools import partial
import sqlite3

import pytest

from app.retrieval_index import SnapshotIndex

# Reuse assertions unchanged, including parametrized import-resolution cases.
_REGRESSION_MODULES = [importlib.import_module(name) for name in (
    'test_retrieval', 'test_retrieval_complete', 'test_package_snapshots', 'test_schedule_regression')]
for _module in _REGRESSION_MODULES:
    for _name, _test in vars(_module).items():
        if _name.startswith('test_') and callable(_test):
            globals()[f'{_name}_{_module.__name__}'] = _test


@pytest.fixture(autouse=True, params=["baseline", "contentless", "compressed"])
def indexed_retrieval(monkeypatch, tmp_path, request):
    monkeypatch.setitem(globals(), "SnapshotIndex", partial(SnapshotIndex, storage_mode=request.param))
    def retrieve(files, question, history=None):
        index = SnapshotIndex(tmp_path / 'regression.sqlite3')
        index.build(files)
        return index.select_chunks(question, history)
    for module in _REGRESSION_MODULES:
        monkeypatch.setattr(module, 'select_chunks', retrieve)


def test_persists_and_queries_without_reparsing(tmp_path, monkeypatch):
    path = tmp_path / 'index.sqlite3'
    stats = SnapshotIndex(path).build([{'path': 'a.py', 'content': 'def unique_name():\n    return 1\n'}])
    assert stats['files'] == 1
    assert stats['symbols'] == 1
    import ast
    def forbidden(*args, **kwargs):
        raise AssertionError('Warm retrieval must not parse source')
    monkeypatch.setattr(ast, 'parse', forbidden)
    assert SnapshotIndex(path).select_chunks('unique_name')[0]['start_line'] == 1


def test_rebuild_removes_stale_sources_and_changes_fingerprint(tmp_path):
    index = SnapshotIndex(tmp_path / 'index.sqlite3')
    first = index.build([{'path': 'a.py', 'content': 'def former():\n    return 1'}])
    second = index.build([{'path': 'b.py', 'content': 'def current():\n    return 2'}])
    assert first['fingerprint'] != second['fingerprint']
    assert index.select_chunks('former') == []
    assert index.select_chunks('current')[0]['path'] == 'b.py'
    index.build([])
    assert index.select_chunks('current') == []


def test_duplicate_paths_rejected_before_replacing_existing_index(tmp_path):
    index = SnapshotIndex(tmp_path / 'index.sqlite3')
    file = {'path': 'a.py', 'content': 'def preserved():\n    return 1'}
    index.build([file])
    with pytest.raises(ValueError, match='unique'):
        index.build([file, file])
    assert index.select_chunks('preserved')


def test_failed_write_rolls_back_previous_index(tmp_path):
    index = SnapshotIndex(tmp_path / 'index.sqlite3')
    index.build([{'path': 'a.py', 'content': 'def preserved():\n    return 1'}])
    with pytest.raises(RuntimeError):
        with index._connection(write=True) as c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('DROP TABLE chunks')
            raise RuntimeError('interrupted rebuild')
    assert index.select_chunks('preserved')


def test_query_treats_fts_operators_as_literal_tokens(tmp_path):
    index = SnapshotIndex(tmp_path / 'index.sqlite3')
    index.build([{'path': 'README.md', 'content': 'needle implementation'}])
    for query in ('"needle" OR *', 'needle NEAR(', 'needle; DROP TABLE chunks; --'):
        assert index.select_chunks(query)
    assert index.select_chunks('"*():-') == []


def test_query_does_not_create_missing_database(tmp_path):
    path = tmp_path / 'missing.sqlite3'
    with pytest.raises(sqlite3.OperationalError):
        SnapshotIndex(path).select_chunks('hello')
    assert not path.exists()


def test_build_refuses_unrelated_database(tmp_path):
    path = tmp_path / 'sessions.sqlite3'
    with sqlite3.connect(path) as c:
        c.execute('CREATE TABLE sessions (id TEXT)')
        c.execute("INSERT INTO sessions VALUES ('preserved')")
    with pytest.raises(ValueError, match='unrelated database'):
        SnapshotIndex(path).build([])
    with sqlite3.connect(path) as c:
        assert c.execute('SELECT id FROM sessions').fetchone()[0] == 'preserved'
