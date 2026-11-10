import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Store
from app.main import create_app
from app.retrieval_cache import RetrievalCache
from app.retrieval_index import SnapshotIndex
from test_api import StubGitHub, session, wait_task
from test_store import REPO


def files(name='hello'):
    return [{'path': 'a.py', 'content': f'def {name}():\n    return 42\n'}]


def test_import_restart_and_session_isolation(tmp_path):
    store = Store(tmp_path, retrieval_backend='sqlite_fts5')
    store.initialize()
    first = store.create_session(REPO, files('alpha'), 'offline')
    second = store.create_session(REPO, files('beta'), 'offline')
    assert list(store.retrieval_cache.session_dir(first).glob('*.sqlite3'))
    reopened = Store(tmp_path, retrieval_backend='sqlite_fts5')
    chunks, stats = reopened.retrieval_cache.retrieve(first, store.files(first), 'alpha', [])
    assert stats['backend'] == 'sqlite_fts5' and not stats['index_rebuilt']
    assert 'alpha' in chunks[0]['text']
    assert reopened.retrieval_cache.retrieve(second, store.files(second), 'alpha', [])[0] == []


def test_legacy_session_backfilled_and_source_addition_indexed(tmp_path):
    old = Store(tmp_path)
    old.initialize()
    sid = old.create_session(REPO, files(), 'offline')
    store = Store(tmp_path, retrieval_backend='sqlite_fts5')
    store.initialize()
    _, stats = store.retrieval_cache.retrieve(sid, store.files(sid), 'hello', [])
    assert stats['index_rebuilt']
    store.add_files(sid, [{'path': 'b.py', 'content': 'def added():\n    return 2'}])
    chunks, stats = store.retrieval_cache.retrieve(sid, store.files(sid), 'added', [])
    assert chunks[0]['path'] == 'b.py'
    assert not stats['index_rebuilt']


def test_schema_mismatch_rebuilds(tmp_path):
    cache = RetrievalCache(tmp_path)
    cache.prepare('session', files())
    path = next(cache.session_dir('session').glob('*.sqlite3'))
    with sqlite3.connect(path) as c:
        c.execute("UPDATE metadata SET value='0' WHERE key='schema_version'")
    chunks, stats = cache.retrieve('session', files(), 'hello', [])
    assert chunks and stats['index_rebuilt']


def test_index_failure_falls_back_and_import_succeeds(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise sqlite3.OperationalError('do not leak private content')
    monkeypatch.setattr(SnapshotIndex, 'build', fail)
    store = Store(tmp_path, retrieval_backend='sqlite_fts5')
    store.initialize()
    sid = store.create_session(REPO, files(), 'offline')
    chunks, stats = store.retrieval_cache.retrieve(sid, store.files(sid), 'hello', [])
    assert chunks and stats['backend'] == 'legacy_fallback'
    assert 'private' not in str(stats)
    assert store.files(sid)


def test_corrupt_index_falls_back_without_mutating_authoritative_data(tmp_path):
    store = Store(tmp_path, retrieval_backend='sqlite_fts5')
    store.initialize()
    sid = store.create_session(REPO, files(), 'offline')
    index = next(store.retrieval_cache.session_dir(sid).glob('*.sqlite3'))
    index.write_bytes(b'corrupt cache')
    chunks, stats = store.retrieval_cache.retrieve(sid, store.files(sid), 'hello', [])
    assert chunks and stats['backend'] == 'legacy_fallback'
    assert store.files(sid)[0]['content'] == files()[0]['content']


def test_delete_cleans_cache_even_when_backend_disabled(tmp_path):
    store = Store(tmp_path, retrieval_backend='sqlite_fts5')
    store.initialize()
    sid = store.create_session(REPO, files(), 'offline')
    path = store.retrieval_cache.session_dir(sid)
    Store(tmp_path).delete_session(sid)
    assert not path.exists()
    assert store.refresh_index(sid)['status'] == 'removed'
    assert not path.exists()


def test_concurrent_queries_and_untrusted_session_id(tmp_path):
    cache = RetrievalCache(tmp_path)
    sid = '../../outside'
    def query(_):
        return cache.retrieve(sid, files(), 'hello', [])
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(query, range(8)))
    assert all(chunks and stats['backend'] == 'sqlite_fts5' for chunks, stats in results)
    assert cache.session_dir(sid).parent == tmp_path


def test_api_answer_and_regeneration_use_index(tmp_path):
    settings = Settings(data_dir=tmp_path, mode='offline', retrieval_backend='sqlite_fts5')
    with TestClient(create_app(settings, github=StubGitHub())) as client:
        sid = session(client)
        task = client.post(f'/api/sessions/{sid}/messages', json={'question': 'hello'}).json()
        assert wait_task(client, task)['status'] == 'succeeded'
        detail = client.get(f'/api/sessions/{sid}').json()
        answer = detail['messages'][-1]
        assert answer['generation']['retrieval']['backend'] == 'sqlite_fts5'
        assert answer['citations'][0]['path'] == 'main.py'
        task = client.post(f"/api/sessions/{sid}/messages/{answer['id']}/regenerate", json={'expected_version': 1}).json()
        assert wait_task(client, task)['status'] == 'succeeded'
        detail = client.get(f'/api/sessions/{sid}').json()
        assert detail['messages'][-1]['generation']['retrieval']['backend'] == 'sqlite_fts5'
        assert detail['messages'][-1]['version'] == 2


def test_invalid_backend_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv('RETRIEVAL_BACKEND', 'wrong')
    with pytest.raises(ValueError, match='RETRIEVAL_BACKEND'):
        Settings.from_env()
    with pytest.raises(ValueError, match='Unknown'):
        Store(tmp_path, retrieval_backend='wrong')


def _paused_refresh_process(data_dir, sid, entered, release, result, operation):
    """Spawn-safe helper: pause exactly before derived-cache publication."""
    store = Store(data_dir, retrieval_backend='sqlite_fts5')
    original = store.retrieval_cache._prepare
    def pause(session_id, source_files):
        entered.set()
        if not release.wait(10):
            raise RuntimeError('test release timed out')
        return original(session_id, source_files)
    store.retrieval_cache._prepare = pause
    try:
        if operation == 'refresh':
            status = store.refresh_index(sid)['status']
        else:
            chunks, stats = store.retrieve_chunks(sid, store.files(sid), 'hello', [])
            status = 'ready' if chunks and stats['backend'] == 'sqlite_fts5' else 'failed'
        result.put(('refresh', status))
    except Exception as exc:
        result.put(('refresh_error', type(exc).__name__))


def _delete_session_process(data_dir, sid, started, done, result):
    started.set()
    try:
        Store(data_dir).delete_session(sid)
        result.put(('delete', 'ok'))
    except Exception as exc:
        result.put(('delete_error', getattr(exc, 'code', type(exc).__name__)))
    finally:
        done.set()


@pytest.mark.parametrize('operation', ['refresh', 'query'])
def test_cross_process_delete_waits_for_cache_publication(tmp_path, operation):
    import multiprocessing
    # Spawn creates genuinely independent Store/cache locks, including Windows.
    context = multiprocessing.get_context('spawn')
    store = Store(tmp_path)
    store.initialize()
    sid = store.create_session(REPO, files(), 'offline')
    entered, release = context.Event(), context.Event()
    started, done = context.Event(), context.Event()
    result = context.Queue()
    builder = context.Process(target=_paused_refresh_process, args=(tmp_path, sid, entered, release, result, operation))
    deleter = context.Process(target=_delete_session_process, args=(tmp_path, sid, started, done, result))
    builder.start()
    try:
        assert entered.wait(10), 'index build did not reach publication barrier'
        deleter.start()
        assert started.wait(10)
        # Old code lets deletion finish here, then resurrects cached source when
        # the builder is released. The DB lock must prevent that interleaving.
        assert done.wait(3), 'busy deletion should return promptly without blocking'
        assert result.get(timeout=3) == ('delete_error', 'busy')
        # Unrelated authoritative writes must remain available during indexing.
        unrelated = store.create_session(REPO, files('other'), 'offline')
        store.new_task('message', {'question': 'other'}, unrelated)
        release.set()
        builder.join(10)
        deleter.join(10)
        assert builder.exitcode == 0 and deleter.exitcode == 0
        assert result.get(timeout=3) == ('refresh', 'ready')
        store.delete_session(sid)
        assert sid not in {session['id'] for session in store.list_sessions()}
        assert not RetrievalCache(tmp_path / 'retrieval-indexes').session_dir(sid).exists()
    finally:
        release.set()
        for process in (builder, deleter):
            if process.pid is not None:
                process.join(2)
                if process.is_alive():
                    process.terminate()
                    process.join(2)
        result.close()


def test_cross_store_delete_before_refresh_cannot_recreate_cache(tmp_path):
    first = Store(tmp_path, retrieval_backend='sqlite_fts5')
    first.initialize()
    sid = first.create_session(REPO, files(), 'offline')
    second = Store(tmp_path, retrieval_backend='sqlite_fts5')
    second.delete_session(sid)
    assert first.refresh_index(sid) == {'status': 'removed'}
    assert not first.retrieval_cache.session_dir(sid).exists()


def test_deleted_session_query_cannot_backfill_from_stale_in_memory_sources(tmp_path):
    from app.domain import AppError
    store = Store(tmp_path, retrieval_backend='sqlite_fts5')
    store.initialize()
    sid = store.create_session(REPO, files(), 'offline')
    stale_files = store.files(sid)
    Store(tmp_path).delete_session(sid)
    with pytest.raises(AppError) as exc:
        store.retrieve_chunks(sid, stale_files, 'hello', [])
    assert exc.value.code == 'not_found'
    assert not store.retrieval_cache.session_dir(sid).exists()


def test_slow_build_does_not_block_event_loop_or_unrelated_writer(tmp_path, monkeypatch):
    import asyncio
    import threading
    import time
    store = Store(tmp_path, retrieval_backend='sqlite_fts5')
    store.initialize()
    # Create through legacy mode so the controlled slow build is the first one.
    sid = Store(tmp_path).create_session(REPO, files(), 'offline')
    other = Store(tmp_path).create_session(REPO, files('other'), 'offline')
    entered, release = threading.Event(), threading.Event()
    original = store.retrieval_cache.prepare
    def delayed(session_id, selected):
        entered.set()
        assert release.wait(5)
        return original(session_id, selected)
    monkeypatch.setattr(store.retrieval_cache, 'prepare', delayed)
    async def exercise():
        build = asyncio.create_task(asyncio.to_thread(store.refresh_index, sid))
        assert await asyncio.to_thread(entered.wait, 3)
        try:
            started = time.perf_counter()
            # These are the same synchronous Store calls made on the event loop
            # by normal task creation, while another index is deliberately held.
            created = store.new_task('message', {'question': 'hello'}, other)
            await asyncio.sleep(0)
            assert created['status'] == 'queued'
            assert time.perf_counter() - started < 0.5
            # Contended retrieval must neither wait for the build nor publish.
            chunks, diagnostics = await asyncio.to_thread(store.retrieve_chunks, sid, files(), 'hello', [])
            assert chunks and diagnostics['reason'] == 'IndexBusy'
        finally:
            release.set()
            await build
    asyncio.run(exercise())


def test_failed_cache_cleanup_preserves_session_for_retry(tmp_path, monkeypatch):
    store = Store(tmp_path, retrieval_backend='sqlite_fts5')
    store.initialize()
    sid = store.create_session(REPO, files(), 'offline')
    def fail(_sid):
        raise OSError('simulated cleanup failure')
    monkeypatch.setattr(store.retrieval_cache, 'remove', fail)
    with pytest.raises(OSError):
        store.delete_session(sid)
    assert store.files(sid)
