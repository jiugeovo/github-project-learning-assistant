import importlib.util
from pathlib import Path
import sqlite3

from app.db import Store
from test_store import FILE, REPO


def test_backup_includes_committed_wal_and_preserves_source(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[1] / 'scripts/backup_data.py'
    spec = importlib.util.spec_from_file_location('backup_data', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'ROOT', tmp_path)
    store = Store(tmp_path / 'data/live')
    store.initialize()
    # Hold a connection to retain WAL while backing up.
    with store.connection() as held:
        held.execute('PRAGMA wal_autocheckpoint=0')
        sid = store.create_session(REPO, [FILE], 'live')
        store.save_answer(sid, '原问题', {'content': '原答案', 'citations': []})
        store.save_learning(sid, {'title': '恢复检查', 'current_path': 'main.py', 'current_line': 1,
                                  'notes': [{'path': 'main.py', 'text': '备份必须包含笔记'}]})
        original = store.detail(sid)
        target = module.backup('live')
        second = module.backup('live')
        assert target != second
        with sqlite3.connect(target) as copy:
            assert copy.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            assert copy.execute('SELECT count(*) FROM messages').fetchone()[0] == 2
        assert store.detail(sid) == original
        restored = Store(tmp_path / 'restored')
        restored.path.parent.mkdir()
        restored.path.write_bytes(target.read_bytes())
        restored.initialize()
        assert restored.detail(sid) == original
