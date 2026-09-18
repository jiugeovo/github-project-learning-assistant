"""A connection per operation keeps background tasks and API reads independent."""
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .domain import AppError, MAX_FILES, MAX_TOTAL_BYTES


def now():
    return datetime.now(timezone.utc).isoformat()


def dump(value):
    return json.dumps(value, ensure_ascii=False)


class Store:
    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / 'sessions.sqlite3'

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as c:
            c.execute('PRAGMA journal_mode=WAL')
            c.executescript('''
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, repo TEXT NOT NULL, guide TEXT,
                    mode TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS files (
                    session_id TEXT NOT NULL REFERENCES sessions(id), path TEXT NOT NULL,
                    content TEXT NOT NULL, size INTEGER NOT NULL, sha TEXT NOT NULL,
                    PRIMARY KEY (session_id,path));
                CREATE TABLE IF NOT EXISTS messages (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
                    session_id TEXT NOT NULL REFERENCES sessions(id), role TEXT NOT NULL,
                    content TEXT NOT NULL, citations TEXT NOT NULL, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, session_id TEXT,
                    status TEXT NOT NULL, payload TEXT NOT NULL, result TEXT, error TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            ''')
            if 'retry_of' not in {r['name'] for r in c.execute('PRAGMA table_info(tasks)')}:
                c.execute('ALTER TABLE tasks ADD COLUMN retry_of TEXT')
            c.execute('CREATE UNIQUE INDEX IF NOT EXISTS unique_retry ON tasks(retry_of) WHERE retry_of IS NOT NULL')
            c.execute("UPDATE tasks SET status='interrupted',error=?,updated_at=? WHERE status IN ('queued','running')",
                      (dump({'code': 'interrupted', 'message': '服务中断，点击重试继续。'}), now()))

    def _session(self, c, session_id):
        row = c.execute('SELECT * FROM sessions WHERE id=?', (session_id,)).fetchone()
        if row is None:
            raise AppError('not_found', '会话不存在。', 404)
        return row

    def list_sessions(self):
        with self.connection() as c:
            rows = c.execute('SELECT s.*, (SELECT count(*) FROM files f WHERE f.session_id=s.id) AS file_count FROM sessions s ORDER BY updated_at DESC').fetchall()
            return [dict(id=r['id'], full_name=json.loads(r['repo'])['full_name'], commit=json.loads(r['repo'])['commit'],
                         created_at=r['created_at'], updated_at=r['updated_at'], file_count=r['file_count']) for r in rows]

    def create_session(self, repo, files, mode, session_id=None):
        sid = session_id or uuid.uuid4().hex
        with self.connection() as c:
            c.execute('INSERT INTO sessions VALUES (?,?,?,?,?,?)', (sid, dump(repo), None, mode, now(), now()))
            self._insert_files(c, sid, files)
        return sid

    def _insert_files(self, c, sid, files):
        for f in files:
            c.execute('INSERT OR IGNORE INTO files VALUES (?,?,?,?,?)',
                      (sid, f['path'], f['content'], len(f['content'].encode('utf-8')), f.get('sha', '')))
        count, size = c.execute('SELECT count(*),coalesce(sum(size),0) FROM files WHERE session_id=?', (sid,)).fetchone()
        if count > MAX_FILES or size > MAX_TOTAL_BYTES:
            raise AppError('file_limit', '每个会话最多读取 20 个文件，文本总量不超过 1 MiB。')

    def add_files(self, sid, files):
        with self.connection() as c:
            self._session(c, sid)
            self._insert_files(c, sid, files)
            c.execute('UPDATE sessions SET updated_at=? WHERE id=?', (now(), sid))

    def files(self, sid):
        with self.connection() as c:
            self._session(c, sid)
            return [dict(r) for r in c.execute('SELECT path,content,size,sha FROM files WHERE session_id=? ORDER BY path', (sid,))]

    def detail(self, sid):
        with self.connection() as c:
            row = self._session(c, sid)
            files = [dict(path=r['path'], size=r['size'], line_count=len(r['content'].splitlines()))
                     for r in c.execute('SELECT * FROM files WHERE session_id=? ORDER BY path', (sid,))]
            messages = [dict(id=r['id'], role=r['role'], content=r['content'], citations=json.loads(r['citations']), created_at=r['created_at'])
                        for r in c.execute('SELECT * FROM messages WHERE session_id=? ORDER BY seq', (sid,))]
            active = c.execute("SELECT * FROM tasks WHERE session_id=? AND status IN ('queued','running') ORDER BY created_at DESC LIMIT 1", (sid,)).fetchone()
            latest = c.execute('SELECT * FROM tasks WHERE session_id=? ORDER BY created_at DESC LIMIT 1', (sid,)).fetchone()
            return dict(id=sid, repo=json.loads(row['repo']), files=files, guide=json.loads(row['guide']) if row['guide'] else None,
                        messages=messages, created_at=row['created_at'], updated_at=row['updated_at'], mode=row['mode'],
                        active_task=self._task_dict(active) if active else None,
                        last_task=self._task_dict(latest) if latest else None)

    def save_guide(self, sid, guide):
        with self.connection() as c:
            self._session(c, sid)
            c.execute('UPDATE sessions SET guide=?,updated_at=? WHERE id=?', (dump(guide), now(), sid))

    def save_answer(self, sid, question, answer):
        with self.connection() as c:
            self._session(c, sid)
            for role, content, citations in [('user', question, []), ('assistant', answer['content'], answer.get('citations', []))]:
                c.execute('INSERT INTO messages(id,session_id,role,content,citations,created_at) VALUES (?,?,?,?,?,?)',
                          (uuid.uuid4().hex, sid, role, content, dump(citations), now()))
            c.execute('UPDATE sessions SET updated_at=? WHERE id=?', (now(), sid))

    def _task_dict(self, row, internal=False):
        task = {k: row[k] for k in ['id', 'kind', 'session_id', 'status', 'created_at', 'updated_at']}
        task.update(result=json.loads(row['result']) if row['result'] else None, error=json.loads(row['error']) if row['error'] else None)
        if internal:
            task['payload'] = json.loads(row['payload'])
        return task

    def task(self, tid, internal=False):
        with self.connection() as c:
            row = c.execute('SELECT * FROM tasks WHERE id=?', (tid,)).fetchone()
            if row is None:
                raise AppError('not_found', '任务不存在。', 404)
            return self._task_dict(row, internal)

    def new_task(self, kind, payload, sid=None, retry_of=None):
        tid = uuid.uuid4().hex
        with self.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            if retry_of:
                original = c.execute('SELECT * FROM tasks WHERE id=?', (retry_of,)).fetchone()
                if not original or original['status'] not in {'failed', 'interrupted'}:
                    raise AppError('not_retryable', '只能重试失败或中断的任务。', 409)
                if c.execute('SELECT 1 FROM tasks WHERE retry_of=?', (retry_of,)).fetchone():
                    raise AppError('already_retried', '该任务已重试，请查看最新任务。', 409)
            if sid:
                self._session(c, sid)
                active = c.execute("SELECT 1 FROM tasks WHERE session_id=? AND status IN ('queued','running')", (sid,)).fetchone()
                if active:
                    raise AppError('busy', '当前会话正在处理，请等待完成。', 409)
            total = c.execute("SELECT count(*) FROM tasks WHERE status IN ('queued','running')").fetchone()[0]
            if total >= 4:
                raise AppError('busy', '已有任务正在处理，请稍后重试。', 429)
            c.execute('INSERT INTO tasks(id,kind,session_id,status,payload,result,error,created_at,updated_at,retry_of) VALUES (?,?,?,?,?,?,?,?,?,?)', (tid, kind, sid, 'queued', dump(payload), None, None, now(), now(), retry_of))
        return self.task(tid)

    def update_task(self, tid, status, result=None, error=None, sid=None):
        with self.connection() as c:
            c.execute('UPDATE tasks SET status=?,result=?,error=?,updated_at=?,session_id=coalesce(?,session_id) WHERE id=?',
                      (status, dump(result) if result is not None else None, dump(error) if error else None, now(), sid, tid))

    def complete_task(self, tid, result, mode):
        """Save artifacts and success together: retry cannot duplicate a saved answer."""
        with self.connection() as c:
            row = c.execute('SELECT * FROM tasks WHERE id=?', (tid,)).fetchone()
            if row is None or row['status'] != 'running':
                raise AppError('task_state', '任务状态已改变，请刷新页面。', 409)
            payload = json.loads(row['payload'])
            sid = row['session_id']
            public_result = result
            if row['kind'] == 'session':
                sid = uuid.uuid4().hex
                c.execute('INSERT INTO sessions VALUES (?,?,?,?,?,?)', (sid, dump(result['repo']), None, mode, now(), now()))
                self._insert_files(c, sid, result['files'])
                public_result = {'session_id': sid}
            elif row['kind'] == 'files':
                self._insert_files(c, sid, result)
                c.execute('UPDATE sessions SET updated_at=? WHERE id=?', (now(), sid))
                public_result = {'session_id': sid}
            elif row['kind'] == 'guide':
                c.execute('UPDATE sessions SET guide=?,updated_at=? WHERE id=?', (dump(result), now(), sid))
                public_result = {'session_id': sid}
            elif row['kind'] == 'message':
                for role, content, citations in [('user', payload['question'], []), ('assistant', result['content'], result.get('citations', []))]:
                    c.execute('INSERT INTO messages(id,session_id,role,content,citations,created_at) VALUES (?,?,?,?,?,?)',
                              (uuid.uuid4().hex, sid, role, content, dump(citations), now()))
                c.execute('UPDATE sessions SET updated_at=? WHERE id=?', (now(), sid))
                public_result = {'session_id': sid}
            c.execute("UPDATE tasks SET status='succeeded',result=?,error=NULL,session_id=?,updated_at=? WHERE id=?",
                      (dump(public_result), sid, now(), tid))
