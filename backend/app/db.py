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
    def __init__(self, data_dir: Path, *, retrieval_backend='legacy'):
        self.path = Path(data_dir) / 'sessions.sqlite3'
        if retrieval_backend not in {'legacy', 'sqlite_fts5'}:
            raise ValueError('Unknown retrieval backend')
        self.retrieval_cache = None
        if retrieval_backend == 'sqlite_fts5':
            from .retrieval_cache import RetrievalCache
            self.retrieval_cache = RetrievalCache(Path(data_dir) / 'retrieval-indexes')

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
                CREATE TABLE IF NOT EXISTS answer_versions (
                    message_id TEXT NOT NULL REFERENCES messages(id),
                    version INTEGER NOT NULL CHECK(version >= 1), content TEXT NOT NULL,
                    citations TEXT NOT NULL, created_at TEXT NOT NULL,
                    PRIMARY KEY (message_id, version));
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, session_id TEXT,
                    status TEXT NOT NULL, payload TEXT NOT NULL, result TEXT, error TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
            ''')
            if 'retry_of' not in {r['name'] for r in c.execute('PRAGMA table_info(tasks)')}:
                c.execute('ALTER TABLE tasks ADD COLUMN retry_of TEXT')
            if 'generation' not in {r['name'] for r in c.execute('PRAGMA table_info(answer_versions)')}:
                c.execute('ALTER TABLE answer_versions ADD COLUMN generation TEXT')
            c.execute('CREATE UNIQUE INDEX IF NOT EXISTS unique_retry ON tasks(retry_of) WHERE retry_of IS NOT NULL')
            c.execute('''CREATE TABLE IF NOT EXISTS learning_state (
                session_id TEXT PRIMARY KEY REFERENCES sessions(id),
                title TEXT NOT NULL DEFAULT '', archived INTEGER NOT NULL DEFAULT 0,
                current_path TEXT NOT NULL DEFAULT '', current_line INTEGER NOT NULL DEFAULT 1,
                completed TEXT NOT NULL DEFAULT '[]', notes TEXT NOT NULL DEFAULT '[]')''')
            # Upgrade old databases without changing message IDs, text or timestamps.
            c.execute('''INSERT OR IGNORE INTO answer_versions(message_id,version,content,citations,created_at)
                         SELECT id,1,content,citations,created_at FROM messages WHERE role='assistant' ''')
            c.execute("UPDATE tasks SET status='interrupted',error=?,updated_at=? WHERE status IN ('queued','running')",
                      (dump({'code': 'interrupted', 'message': '服务中断，点击重试继续。'}), now()))

    def _session(self, c, session_id):
        row = c.execute('SELECT * FROM sessions WHERE id=?', (session_id,)).fetchone()
        if row is None:
            raise AppError('not_found', '会话不存在。', 404)
        return row

    def repository(self, sid):
        with self.connection() as c:
            return json.loads(self._session(c, sid)['repo'])

    def message_order(self, sid):
        with self.connection() as c:
            return [dict(row) for row in c.execute('SELECT id,created_at FROM messages WHERE session_id=? ORDER BY seq', (sid,))]

    def list_sessions(self, archived=False):
        with self.connection() as c:
            rows = c.execute('''SELECT s.id,s.created_at,s.updated_at,coalesce(l.title,'') AS title,coalesce(l.archived,0) AS archived,
                coalesce(json_extract(s.repo,'$.full_name'),'开发对话') AS full_name,
                coalesce(json_extract(s.repo,'$.commit'),'') AS commit_sha,
                (SELECT count(*) FROM files f WHERE f.session_id=s.id) AS file_count FROM sessions s
                LEFT JOIN learning_state l ON l.session_id=s.id
                WHERE coalesce(l.archived,0)=? ORDER BY updated_at DESC''', (int(archived),)).fetchall()
            return [dict(id=r['id'], full_name=r['full_name'], commit=r['commit_sha'],
                         created_at=r['created_at'], updated_at=r['updated_at'], file_count=r['file_count'],
                         title=r['title'], archived=bool(r['archived'])) for r in rows]

    def create_session(self, repo, files, mode, session_id=None):
        sid = session_id or uuid.uuid4().hex
        with self.connection() as c:
            self._insert_session(c, sid, repo, files, mode)
        self.refresh_index(sid)
        return sid

    def _insert_session(self, c, sid, repo, files, mode):
        c.execute('INSERT INTO sessions VALUES (?,?,?,?,?,?)', (sid, dump(repo), None, mode, now(), now()))
        self._insert_files(c, sid, files)

    def refresh_index(self, sid):
        if self.retrieval_cache is not None:
            try:
                with self.retrieval_cache.lifecycle(sid):
                    # Read authoritative existence/source after acquiring the
                    # session lifecycle lock. Do not hold the main DB lock over
                    # a potentially minute-long parse/index build.
                    try:
                        files = self.files(sid)
                    except AppError as exc:
                        if exc.code == 'not_found':
                            return {'status': 'removed'}
                        raise
                    return self.retrieval_cache.prepare(sid, files)
            except sqlite3.OperationalError as exc:
                if 'locked' in str(exc).lower():
                    return {'status': 'busy'}
                raise

    def retrieve_chunks(self, sid, files, question, history):
        try:
            with self.retrieval_cache.lifecycle(sid):
                with self.connection() as c:
                    self._session(c, sid)
                return self.retrieval_cache.retrieve(sid, files, question, history)
        except sqlite3.OperationalError as exc:
            if 'locked' not in str(exc).lower():
                raise
            # An import/index worker owns this session. Reading current source
            # without publishing another cache is safe, even after cancellation.
            with self.connection() as c:
                self._session(c, sid)
            from .retrieval import select_chunks
            import time
            started = time.perf_counter()
            chunks = select_chunks(files, question, history)
            return chunks, {'backend': 'legacy_fallback', 'reason': 'IndexBusy',
                            'prepare_ms': 0, 'query_ms': (time.perf_counter() - started) * 1000}

    def _insert_files(self, c, sid, files):
        for f in files:
            c.execute('INSERT OR IGNORE INTO files VALUES (?,?,?,?,?)',
                      (sid, f['path'], f['content'], len(f['content'].encode('utf-8')), f.get('sha', '')))
        count, size = c.execute('SELECT count(*),coalesce(sum(size),0) FROM files WHERE session_id=?', (sid,)).fetchone()
        if count > MAX_FILES or size > MAX_TOTAL_BYTES:
            raise AppError('file_limit', f'每个会话最多读取 {MAX_FILES:,} 个文件，文本总量不超过 256 MiB。')

    def add_files(self, sid, files):
        with self.connection() as c:
            self._session(c, sid)
            self._add_files(c, sid, files)

        self.refresh_index(sid)

    def _add_files(self, c, sid, files, repo=None):
        self._insert_files(c, sid, files)
        if repo is not None:
            c.execute('UPDATE sessions SET repo=? WHERE id=?', (dump(repo), sid))
        c.execute('UPDATE sessions SET updated_at=? WHERE id=?', (now(), sid))

    def files(self, sid):
        with self.connection() as c:
            self._session(c, sid)
            return [dict(r) for r in c.execute('SELECT path,content,size,sha FROM files WHERE session_id=? ORDER BY path', (sid,))]

    def source(self, sid, path):
        with self.connection() as c:
            session = self._session(c, sid)
            row = c.execute('SELECT path,content,size,sha FROM files WHERE session_id=? AND path=?', (sid, path)).fetchone()
            if row is None:
                raise AppError('file_not_read', '文件不在当前会话已读取的快照中。', 404)
            return dict(row) | {'commit': json.loads(session['repo'])['commit'],
                                'line_count': len(row['content'].splitlines())}

    def _learning(self, c, sid):
        row = c.execute('SELECT * FROM learning_state WHERE session_id=?', (sid,)).fetchone()
        return dict(title=row['title'], archived=bool(row['archived']), current_path=row['current_path'],
                    current_line=row['current_line'], completed=json.loads(row['completed']), notes=json.loads(row['notes'])) if row else dict(
                        title='', archived=False, current_path='', current_line=1, completed=[], notes=[])

    def save_learning(self, sid, updates):
        with self.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            session = self._session(c, sid)
            if c.execute("SELECT 1 FROM tasks WHERE session_id=? AND status IN ('queued','running')", (sid,)).fetchone():
                raise AppError('busy', '请等待当前任务完成后再修改学习记录。', 409)
            state = self._learning(c, sid)
            state.update(updates)
            if not state['current_path'] and state['current_line'] != 1:
                raise AppError('invalid_line', '请先选择已读取文件，再保存阅读行号。')
            if state['current_path']:
                file = c.execute('SELECT content FROM files WHERE session_id=? AND path=?', (sid, state['current_path'])).fetchone()
                if not file:
                    raise AppError('file_not_read', '只能保存已读取文件的阅读位置。', 404)
                if state['current_line'] > max(1, len(file['content'].splitlines())):
                    raise AppError('invalid_line', '阅读行号超出文件范围。')
            guide = json.loads(session['guide']) if session['guide'] else {}
            paths = {f['path'] for f in c.execute('SELECT path FROM files WHERE session_id=?', (sid,))}
            if any(type(index) is not int or index < 0 or index >= len(guide.get('steps', [])) for index in state['completed']):
                raise AppError('invalid_step', '阅读步骤不存在。')
            for note in state['notes']:
                if note.get('path') and note['path'] not in paths:
                    raise AppError('file_not_read', '笔记只能关联已读取文件。')
            c.execute('INSERT OR REPLACE INTO learning_state VALUES (?,?,?,?,?,?,?)', (
                sid, state['title'].strip(), int(state['archived']), state['current_path'], state['current_line'],
                dump(sorted(set(state['completed']))), dump(state['notes'])))
            c.execute('UPDATE sessions SET updated_at=? WHERE id=?', (now(), sid))
            return self._learning(c, sid)

    def delete_session(self, sid, *, delete_reviews=None):
        from .retrieval_cache import RetrievalCache
        cache = self.retrieval_cache or RetrievalCache(self.path.parent / 'retrieval-indexes')
        try:
            with cache.lifecycle(sid):
                with self.connection() as c:
                    c.execute('BEGIN IMMEDIATE')
                    self._session(c, sid)
                    if c.execute("SELECT 1 FROM tasks WHERE session_id=? AND status IN ('queued','running')", (sid,)).fetchone():
                        raise AppError('busy', '当前会话还有任务正在运行。', 409)
                    if delete_reviews:
                        delete_reviews(c, sid)
                    c.execute('DELETE FROM answer_versions WHERE message_id IN (SELECT id FROM messages WHERE session_id=?)', (sid,))
                    for table in ['learning_state', 'messages', 'files', 'tasks']:
                        c.execute(f'DELETE FROM {table} WHERE session_id=?', (sid,))
                    c.execute('DELETE FROM sessions WHERE id=?', (sid,))
                    # Roll back authoritative deletion if cleanup fails, so the
                    # session remains visible and deletion can be retried.
                    cache.remove(sid)
        except sqlite3.OperationalError as exc:
            if 'locked' in str(exc).lower():
                raise AppError('busy', '会话索引正在更新，请稍后重试删除。', 409) from None
            raise

    def detail(self, sid):
        with self.connection() as c:
            # Read the latest projection and its versions from one SQLite snapshot.
            c.execute('BEGIN')
            row = self._session(c, sid)
            files = [dict(path=r['path'], size=r['size'], line_count=len(r['content'].splitlines()))
                     for r in c.execute('SELECT * FROM files WHERE session_id=? ORDER BY path', (sid,))]
            messages = [self._message(r) for r in c.execute('SELECT * FROM messages WHERE session_id=? ORDER BY seq', (sid,))]
            versions = {}
            for version in c.execute('''SELECT v.* FROM answer_versions v JOIN messages m ON m.id=v.message_id
                                        WHERE m.session_id=? ORDER BY v.version''', (sid,)):
                versions.setdefault(version['message_id'], []).append(dict(
                    version=version['version'], content=version['content'],
                    citations=json.loads(version['citations']), created_at=version['created_at'],
                    generation=json.loads(version['generation']) if version['generation'] else None))
            for message in messages:
                if message['role'] == 'assistant':
                    message['versions'] = versions[message['id']]
                    message['version'] = message['versions'][-1]['version']
                    message['generation'] = message['versions'][-1]['generation']
            active = c.execute("SELECT * FROM tasks WHERE session_id=? AND status IN ('queued','running') ORDER BY created_at DESC LIMIT 1", (sid,)).fetchone()
            latest = c.execute('SELECT * FROM tasks WHERE session_id=? ORDER BY created_at DESC LIMIT 1', (sid,)).fetchone()
            return dict(id=sid, repo=json.loads(row['repo']), files=files, guide=json.loads(row['guide']) if row['guide'] else None,
                        messages=messages, created_at=row['created_at'], updated_at=row['updated_at'], mode=row['mode'],
                        active_task=self._task_dict(active) if active else None,
                        last_task=self._task_dict(latest) if latest else None, learning=self._learning(c, sid))

    def save_guide(self, sid, guide):
        with self.connection() as c:
            self._session(c, sid)
            self._replace_guide(c, sid, guide)

    @staticmethod
    def _replace_guide(c, sid, guide):
        c.execute('UPDATE sessions SET guide=?,updated_at=? WHERE id=?', (dump(guide), now(), sid))
        c.execute("UPDATE learning_state SET completed='[]' WHERE session_id=?", (sid,))

    def save_answer(self, sid, question, answer):
        with self.connection() as c:
            self._session(c, sid)
            self._insert_answer(c, sid, question, answer)

    @staticmethod
    def _message(row):
        return dict(id=row['id'], role=row['role'], content=row['content'],
                    citations=json.loads(row['citations']), created_at=row['created_at'])

    def _insert_answer(self, c, sid, question, answer):
        for role, content, citations in [('user', question, []), ('assistant', answer['content'], answer.get('citations', []))]:
            mid, created = uuid.uuid4().hex, now()
            c.execute('INSERT INTO messages(id,session_id,role,content,citations,created_at) VALUES (?,?,?,?,?,?)',
                      (mid, sid, role, content, dump(citations), created))
            if role == 'assistant':
                c.execute('INSERT INTO answer_versions(message_id,version,content,citations,created_at,generation) VALUES (?,?,?,?,?,?)',
                          (mid, 1, content, dump(citations), created, dump(answer.get('generation'))))
        c.execute('UPDATE sessions SET updated_at=? WHERE id=?', (now(), sid))

    def _regeneration_context(self, c, sid, mid, expected_version):
        self._session(c, sid)
        target = c.execute('SELECT * FROM messages WHERE id=? AND session_id=?', (mid, sid)).fetchone()
        if target is None:
            raise AppError('not_found', '回答不存在或不属于当前会话。', 404)
        latest = c.execute('SELECT id FROM messages WHERE session_id=? ORDER BY seq DESC LIMIT 1', (sid,)).fetchone()
        if target['role'] != 'assistant' or latest['id'] != mid:
            raise AppError('not_last_answer', '只能重新生成最后一轮回答。', 409)
        latest_version = c.execute('SELECT version,generation FROM answer_versions WHERE message_id=? ORDER BY version DESC LIMIT 1',
                                   (mid,)).fetchone()
        if type(expected_version) is not int or latest_version is None or expected_version != latest_version['version']:
            raise AppError('stale_answer', '回答版本已更新，请刷新后再重新生成。', 409)
        question = c.execute('SELECT * FROM messages WHERE session_id=? AND seq<? ORDER BY seq DESC LIMIT 1',
                             (sid, target['seq'])).fetchone()
        if question is None or question['role'] != 'user':
            raise AppError('invalid_turn', '找不到这条回答对应的问题。', 409)
        # Exclude the current question and ALL its answer versions from the history.
        history = [self._message(row) for row in c.execute(
            'SELECT * FROM messages WHERE session_id=? AND seq<? ORDER BY seq', (sid, question['seq']))]
        generation = json.loads(latest_version['generation']) if latest_version['generation'] else {}
        generation = generation or {}
        return {'question': question['content'], 'history': history, 'review': generation.get('review'),
                'repository_available': generation.get('repository_available', generation.get('strategy') != 'general'),
                'before': question['created_at']}

    def regeneration_context(self, sid, mid, expected_version):
        with self.connection() as c:
            return self._regeneration_context(c, sid, mid, expected_version)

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

    def new_task(self, kind, payload, sid=None, retry_of=None, *, chat_mode=None):
        tid = uuid.uuid4().hex
        with self.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            if retry_of:
                original = c.execute('SELECT * FROM tasks WHERE id=?', (retry_of,)).fetchone()
                if not original or original['status'] not in {'failed', 'interrupted'}:
                    raise AppError('not_retryable', '只能重试失败或中断的任务。', 409)
                if c.execute('SELECT 1 FROM tasks WHERE retry_of=?', (retry_of,)).fetchone():
                    raise AppError('already_retried', '该任务已重试，请查看最新任务。', 409)
            if kind == 'message' and sid is None and chat_mode is not None:
                sid = uuid.uuid4().hex
                self._insert_session(c, sid, None, [], chat_mode)
                title = ' '.join(payload['question'].split())[:48]
                c.execute('INSERT INTO learning_state(session_id,title) VALUES (?,?)', (sid, title))
            if sid:
                repo = json.loads(self._session(c, sid)['repo'])
                if repo is None:
                    if kind in {'files', 'guide'} or payload.get('repository_available') is True or payload.get('review'):
                        raise AppError('repository_required', '请先为这条对话选择仓库。', 409)
                    if kind == 'message':
                        payload = {**payload, 'repository_available': False}
                elif kind in {'session', 'preview'}:
                    raise AppError('repository_attached', '这条对话已有固定仓库，请新建对话选择其他仓库。', 409)
                active = c.execute("SELECT 1 FROM tasks WHERE session_id=? AND status IN ('queued','running')", (sid,)).fetchone()
                if active:
                    raise AppError('busy', '当前会话正在处理，请等待完成。', 409)
            if kind == 'regenerate':
                self._regeneration_context(c, sid, payload['message_id'], payload['expected_version'])
            total = c.execute("SELECT count(*) FROM tasks WHERE status IN ('queued','running')").fetchone()[0]
            if total >= 4:
                raise AppError('busy', '已有任务正在处理，请稍后重试。', 429)
            c.execute('INSERT INTO tasks(id,kind,session_id,status,payload,result,error,created_at,updated_at,retry_of) VALUES (?,?,?,?,?,?,?,?,?,?)', (tid, kind, sid, 'queued', dump(payload), None, None, now(), now(), retry_of))
        return self.task(tid)

    def update_task(self, tid, status, result=None, error=None, sid=None):
        with self.connection() as c:
            c.execute('UPDATE tasks SET status=?,result=?,error=?,updated_at=?,session_id=coalesce(?,session_id) WHERE id=?',
                      (status, dump(result) if result is not None else None, dump(error) if error else None, now(), sid, tid))

    def complete_task(self, tid, result, mode, *, build_index=True):
        """Save artifacts and success together: retry cannot duplicate a saved answer."""
        with self.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT * FROM tasks WHERE id=?', (tid,)).fetchone()
            if row is None or row['status'] != 'running':
                raise AppError('task_state', '任务状态已改变，请刷新页面。', 409)
            payload = json.loads(row['payload'])
            sid = row['session_id']
            public_result = result
            if row['kind'] == 'session':
                if sid:
                    self._add_files(c, sid, result['files'], result['repo'])
                else:
                    sid = uuid.uuid4().hex
                    self._insert_session(c, sid, result['repo'], result['files'], mode)
                public_result = {'session_id': sid}
            elif row['kind'] == 'files':
                if isinstance(result, dict):
                    self._add_files(c, sid, result['files'], result['repo'])
                else:
                    self._add_files(c, sid, result)
                public_result = {'session_id': sid}
            elif row['kind'] == 'guide':
                self._replace_guide(c, sid, result)
                public_result = {'session_id': sid}
            elif row['kind'] == 'message':
                self._insert_answer(c, sid, payload['question'], result)
                public_result = {'session_id': sid}
            elif row['kind'] == 'regenerate':
                mid, previous = payload['message_id'], payload['expected_version']
                self._regeneration_context(c, sid, mid, previous)
                citations, created = dump(result.get('citations', [])), now()
                c.execute('INSERT INTO answer_versions(message_id,version,content,citations,created_at,generation) VALUES (?,?,?,?,?,?)',
                          (mid, previous + 1, result['content'], citations, created, dump(result.get('generation'))))
                # This projection is the latest answer used by follow-ups and exports.
                c.execute('UPDATE messages SET content=?,citations=? WHERE id=? AND session_id=?',
                          (result['content'], citations, mid, sid))
                c.execute('UPDATE sessions SET updated_at=? WHERE id=?', (created, sid))
                public_result = {'session_id': sid, 'message_id': mid, 'version': previous + 1}
            c.execute("UPDATE tasks SET status='succeeded',result=?,error=NULL,session_id=?,updated_at=? WHERE id=?",
                      (dump(public_result), sid, now(), tid))

        if build_index and row['kind'] in {'session', 'files'}:
            self.refresh_index(sid)
