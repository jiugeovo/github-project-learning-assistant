"""A review conversation owns snapshots. Reviews and rechecks keep their original IDs."""
from pathlib import Path
import uuid

from .db import now
from .domain import AppError


def _preview_title(path, repo):
    name = Path(path or repo or '').name
    return '审阅 ' + name if name else '新对话'


_SUMMARY = """
    SELECT c.id, c.repo_path, c.created_at,
           COALESCE((SELECT COALESCE(NULLIF(trim(first.purpose),''),json_extract(first.result,'$.findings[0].title'))
                     FROM review_chat_snapshots member JOIN code_reviews first ON first.snapshot_id=member.snapshot_id
                     WHERE member.conversation_id=c.id ORDER BY first.created_at,first.id LIMIT 1),
                    NULLIF(c.title,''),'新对话') AS title,
           max(c.created_at, COALESCE(MAX(s.created_at),''), COALESCE(MAX(r.updated_at),'')) AS updated_at
    FROM review_conversations c
    LEFT JOIN review_chat_snapshots m ON m.conversation_id=c.id
    LEFT JOIN review_snapshots s ON s.id=m.snapshot_id
    LEFT JOIN code_reviews r ON r.snapshot_id=m.snapshot_id
"""


class ReviewConversations:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def initialize(c):
        c.execute("""CREATE TABLE IF NOT EXISTS review_conversations (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, repo_path TEXT NOT NULL, created_at TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS review_chat_snapshots (
            snapshot_id TEXT PRIMARY KEY REFERENCES review_snapshots(id),
            conversation_id TEXT NOT NULL REFERENCES review_conversations(id))""")
        c.execute('CREATE INDEX IF NOT EXISTS review_chat_members ON review_chat_snapshots(conversation_id)')
        c.execute("""CREATE TABLE IF NOT EXISTS project_review_links (
            session_id TEXT PRIMARY KEY REFERENCES sessions(id),
            conversation_id TEXT NOT NULL UNIQUE REFERENCES review_conversations(id) ON DELETE CASCADE)""")
        # Older clients saved independent previews. Only a recorded recheck establishes a parent.
        missing = c.execute("""SELECT s.id,s.created_at,json_extract(s.payload,'$.repo_path') AS repo,
                json_extract(s.payload,'$.files[0].path') AS path,r.snapshot_id AS parent
            FROM review_snapshots s LEFT JOIN review_chat_snapshots m ON m.snapshot_id=s.id
            LEFT JOIN review_finding_rechecks k ON k.snapshot_id=s.id LEFT JOIN code_reviews r ON r.id=k.review_id
            WHERE m.snapshot_id IS NULL ORDER BY s.created_at,s.id""").fetchall()
        if not missing:
            return
        owners = dict(c.execute('SELECT snapshot_id,conversation_id FROM review_chat_snapshots'))
        children = []
        for row in missing:
            if row['parent'] is not None:
                children.append((row['id'], row['parent']))
                continue
            sid, repo = row['id'], row['repo'] or ''
            c.execute('INSERT INTO review_conversations VALUES (?,?,?,?)',
                      (sid, _preview_title(row['path'], repo), repo, row['created_at']))
            c.execute('INSERT INTO review_chat_snapshots VALUES (?,?)', (sid, sid))
            owners[sid] = sid
        while children:
            waiting = []
            for sid, parent in children:
                if parent not in owners:
                    waiting.append((sid, parent))
                else:
                    owners[sid] = owners[parent]
                    c.execute('INSERT INTO review_chat_snapshots VALUES (?,?)', (sid, owners[parent]))
            if len(waiting) == len(children):
                raise ValueError('无法确定历史复查所属的原对话。')
            children = waiting

    def create(self):
        cid, created = uuid.uuid4().hex, now()
        with self.db.connection() as c:
            c.execute('INSERT INTO review_conversations VALUES (?,?,?,?)', (cid, '', '', created))
        return {'id': cid, 'title': '新对话', 'repo_path': '', 'created_at': created, 'updated_at': created, 'steps': []}

    def delete(self, cid):
        with self.db.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT 1 FROM project_review_links WHERE conversation_id=?', (cid,)).fetchone():
                raise AppError('project_conversation', '请从项目对话删除这段记录。', 409)
            self._delete(c, cid)

    def delete_for_session(self, c, sid):
        cid = self.for_session(c, sid)
        if cid:
            self._delete(c, cid)

    @staticmethod
    def _delete(c, cid):
        owned = 'SELECT snapshot_id FROM review_chat_snapshots WHERE conversation_id=?'
        active = c.execute(f"""SELECT 1 FROM code_reviews WHERE snapshot_id IN ({owned})
                                AND status IN ('queued','running') LIMIT 1""", (cid,)).fetchone()
        if active:
            raise AppError('busy', '这条对话还有审阅任务正在运行，请等任务结束后再删除。', 409)
        snapshots = c.execute(owned, (cid,)).fetchall()
        # Memories keep their own IDs even when their source snapshots are deleted.
        c.execute(f'DELETE FROM code_reviews WHERE snapshot_id IN ({owned})', (cid,))
        c.execute('DELETE FROM review_chat_snapshots WHERE conversation_id=?', (cid,))
        c.executemany('DELETE FROM review_snapshots WHERE id=?', snapshots)
        c.execute('DELETE FROM review_conversations WHERE id=?', (cid,))

    @staticmethod
    def for_session(c, sid):
        row = c.execute('SELECT conversation_id FROM project_review_links WHERE session_id=?', (sid,)).fetchone()
        return row[0] if row else None

    @staticmethod
    def attach(c, snapshot, cid=None, focus='', project_session_id=None):
        sid, repo = snapshot['id'], snapshot['repo_path']
        path = next((f['path'] for f in snapshot['files'] if not f.get('skipped')), None)
        title = focus.strip() or _preview_title(path, repo)
        if project_session_id:
            linked = ReviewConversations.for_session(c, project_session_id)
            if cid and cid != linked:
                raise AppError('different_conversation', '这条审阅不在当前项目对话中。', 409)
            cid = linked
        if cid is None:  # First preview from an unbound page or an older API client.
            cid = sid
            c.execute('INSERT INTO review_conversations VALUES (?,?,?,?)', (cid, title, repo, snapshot['created_at']))
            if project_session_id:
                c.execute('INSERT INTO project_review_links VALUES (?,?)', (project_session_id, cid))
        else:
            saved = c.execute("""UPDATE review_conversations SET repo_path=?,
                              title=CASE WHEN title='' THEN ? ELSE title END WHERE id=?""", (repo,title,cid))
            if not saved.rowcount:
                raise AppError('conversation_not_found', '找不到这条审阅对话。', 404)
        c.execute('INSERT INTO review_chat_snapshots VALUES (?,?)', (sid,cid))

    @staticmethod
    def owner(c, sid):
        row = c.execute('SELECT conversation_id FROM review_chat_snapshots WHERE snapshot_id=?', (sid,)).fetchone()
        if row is None:
            raise AppError('conversation_not_found', '找不到该快照的审阅对话。', 404)
        return row[0]

    def for_snapshot(self, sid):
        with self.db.connection() as c:
            return self.owner(c, sid)

    def list(self):
        with self.db.connection() as c:
            rows = c.execute(_SUMMARY + ''' WHERE NOT EXISTS (
                SELECT 1 FROM project_review_links p WHERE p.conversation_id=c.id)
                GROUP BY c.id ORDER BY updated_at DESC,c.id DESC''')
            return [dict(row) for row in rows]

    def detail(self, cid):
        with self.db.connection() as c:
            c.execute('BEGIN')
            row = c.execute(_SUMMARY + ' WHERE c.id=? GROUP BY c.id', (cid,)).fetchone()
            if row is None:
                raise AppError('conversation_not_found', '找不到这条审阅对话。', 404)
            steps = c.execute("""
                SELECT CASE WHEN k.snapshot_id IS NULL THEN 'preview' ELSE 'recheck' END AS kind,
                       s.id AS id, s.created_at AS created_at, k.review_id, k.finding_id, k.outcome, NULL AS batch_index, NULL AS status
                FROM review_chat_snapshots m JOIN review_snapshots s ON s.id=m.snapshot_id
                LEFT JOIN review_finding_rechecks k ON k.snapshot_id=s.id
                WHERE m.conversation_id=?
                UNION ALL
                SELECT CASE WHEN k.snapshot_id IS NULL THEN 'review' ELSE 'followup' END,
                       r.id,r.created_at,NULL,NULL,NULL,r.batch_index,r.status
                FROM review_chat_snapshots m JOIN code_reviews r ON r.snapshot_id=m.snapshot_id
                LEFT JOIN review_finding_rechecks k ON k.snapshot_id=m.snapshot_id
                WHERE m.conversation_id=? ORDER BY created_at,id
            """, (cid,cid))
            return dict(row) | {'steps': [dict(step) for step in steps]}
