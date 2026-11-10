"""Disposable per-session indexes; authoritative source remains in Store.

Old sessions are backfilled lazily. Schema/content changes rebuild the cache;
failures fall back to legacy retrieval without failing an import or model task.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import logging
from pathlib import Path
import shutil
import sqlite3
import threading
import time

from .retrieval import select_chunks
from .retrieval_index import APPLICATION_ID, SCHEMA_VERSION, SnapshotIndex

logger = logging.getLogger('learning_assistant')


class RetrievalCache:
    def __init__(self, root: Path):
        self.root = Path(root)
        # Serialize work per session, not across unrelated sessions. Lifecycle
        # lock files coordinate processes; never cache mutable source in RAM.
        self._guard = threading.Lock()
        self._locks = {}

    def _session_lock(self, sid):
        with self._guard:
            return self._locks.setdefault(sid, threading.RLock())

    @contextmanager
    def lifecycle(self, sid):
        """Nonblocking cross-process lock, separate from authoritative data.

        Lock files contain no source and remain after deletion. Removing them
        could let two processes lock different inodes for the same session.
        """
        lock_dir = self.root / '.locks'
        lock_dir.mkdir(parents=True, exist_ok=True)
        path = lock_dir / (hashlib.sha256(sid.encode('utf-8')).hexdigest() + '.sqlite3')
        connection = sqlite3.connect(path, timeout=0)
        try:
            connection.execute('BEGIN IMMEDIATE')
            yield
        finally:
            connection.rollback()
            connection.close()

    def session_dir(self, sid: str) -> Path:
        # Session identifiers never become filesystem path components directly.
        return self.root / hashlib.sha256(sid.encode('utf-8')).hexdigest()

    @staticmethod
    def fingerprint(files):
        digest = hashlib.sha256()
        for file in sorted(files, key=lambda f: f['path']):
            for value in (file['path'], file['content']):
                encoded = value.encode('utf-8')
                digest.update(len(encoded).to_bytes(8, 'big'))
                digest.update(encoded)
        return digest.hexdigest()

    def _prepare(self, sid, files):
        # Content-addressed files prevent readers of an earlier snapshot from
        # racing a newer rebuild across processes. Schema versions also isolate.
        fingerprint = self.fingerprint(files)
        path = self.session_dir(sid) / f'v{SCHEMA_VERSION}-{fingerprint}.sqlite3'
        index = SnapshotIndex(path)
        if path.exists():
            with index._connection() as c:
                if c.execute('PRAGMA application_id').fetchone()[0] != APPLICATION_ID:
                    raise ValueError('Invalid retrieval cache identity')
                metadata = {r['key']: json.loads(r['value']) for r in c.execute('SELECT * FROM metadata')}
                if metadata.get('schema_version') == SCHEMA_VERSION and metadata.get('fingerprint') == fingerprint:
                    return index, False
        index.build(files)
        return index, True

    def prepare(self, sid, files):
        """Best-effort import-time indexing; never roll back a successful import."""
        with self._session_lock(sid):
            try:
                _, rebuilt = self._prepare(sid, files)
                return {'status': 'ready', 'rebuilt': rebuilt}
            except Exception as exc:
                logger.warning('retrieval_index_unavailable exception_type=%s', type(exc).__name__)
                return {'status': 'fallback', 'reason': type(exc).__name__}

    def retrieve(self, sid, files, question, history):
        started = time.perf_counter()
        with self._session_lock(sid):
            try:
                index, rebuilt = self._prepare(sid, files)
                prepared = time.perf_counter()
                chunks = index.select_chunks(question, history)
                return chunks, {'backend': 'sqlite_fts5', 'index_rebuilt': rebuilt,
                                'prepare_ms': (prepared - started) * 1000,
                                'query_ms': (time.perf_counter() - prepared) * 1000}
            except Exception as exc:
                # Log only type: source text, paths and credentials stay private.
                logger.warning('retrieval_fallback exception_type=%s', type(exc).__name__)
                failed = time.perf_counter()
                chunks = select_chunks(files, question, history)
                return chunks, {'backend': 'legacy_fallback', 'reason': type(exc).__name__,
                                'prepare_ms': (failed - started) * 1000,
                                'query_ms': (time.perf_counter() - failed) * 1000}

    def remove(self, sid):
        with self._session_lock(sid):
            path = self.session_dir(sid)
            if path.exists():
                shutil.rmtree(path)
