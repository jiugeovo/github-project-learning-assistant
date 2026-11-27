"""Review history shares the existing backed-up database, with separate tables."""
import json
import uuid

from .db import now
from .domain import AppError
from .review_conversations import ReviewConversations
from .review_memory import ProjectMemories
from .review_records import assemble_result, insert_finding_feedback, migrate_review_records, result_findings, separate_records
from .review_source import read_snapshot_source, snapshot_sources


def _insert_snapshot(connection, snapshot):
    snapshot.pop('_context_input', None)
    saved = {**snapshot, 'id': uuid.uuid4().hex, 'created_at': now()}
    connection.execute('INSERT INTO review_snapshots VALUES (?,?,?)',
                       (saved['id'], json.dumps(saved, ensure_ascii=False), saved['created_at']))
    return saved


def _finding(result, fid):
    for finding in result_findings(result):
        if finding['id'] == fid:
            return finding
    raise AppError('finding_not_found', '这条意见不在所选审阅中。', 404)


class ReviewStore:
    def __init__(self, store):
        self.store = store
        self.memories = ProjectMemories(store)
        self.conversations = ReviewConversations(store)

    def initialize(self):
        with self.store.connection() as c:
            migrate_review_records(c)
            c.execute('BEGIN IMMEDIATE')
            self.memories.initialize(c)
            self.conversations.initialize(c)
            c.execute('''CREATE TABLE IF NOT EXISTS review_memory_contexts (
                review_id TEXT PRIMARY KEY REFERENCES code_reviews(id) ON DELETE CASCADE, context TEXT NOT NULL)''')
            c.execute('''CREATE TABLE IF NOT EXISTS review_read_steps (
                review_id TEXT NOT NULL REFERENCES code_reviews(id) ON DELETE CASCADE,
                seq INTEGER NOT NULL, action TEXT NOT NULL, PRIMARY KEY (review_id, seq))''')
            c.execute("UPDATE code_reviews SET status='interrupted',error=? WHERE status IN ('queued','running')",
                      (json.dumps({'code': 'interrupted', 'message': '服务中断，历史快照已保留，可重新开始审阅。'}, ensure_ascii=False),))

    def save_snapshot(self, snapshot, conversation_id=None, focus='', project_session_id=None):
        with self.store.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            if project_session_id:
                self.store._session(c, project_session_id)
            elif conversation_id and c.execute('SELECT 1 FROM project_review_links WHERE conversation_id=?',
                                               (conversation_id,)).fetchone():
                raise AppError('project_conversation', '请在关联的项目对话里预览改动。', 409)
            saved = _insert_snapshot(c, snapshot)
            self.conversations.attach(c, saved, conversation_id, focus, project_session_id)
            if project_session_id:
                c.execute('UPDATE sessions SET updated_at=? WHERE id=?', (saved['created_at'], project_session_id))
            return saved

    def for_project(self, sid):
        with self.store.connection() as c:
            c.execute('BEGIN')
            self.store._session(c, sid)
            cid = self.conversations.for_session(c, sid)
            rows = c.execute('''SELECT r.id,r.status,r.created_at,r.purpose,r.result,r.error
                FROM code_reviews r JOIN review_chat_snapshots s ON s.snapshot_id=r.snapshot_id
                WHERE s.conversation_id=? ORDER BY r.created_at,r.id''', (cid,))
            entries = []
            for row in rows:
                result = json.loads(row['result']) if row['result'] else {}
                entries.append({key: row[key] for key in ('id', 'status', 'created_at', 'purpose')} | {
                    'summary': result.get('summary', ''), 'simulated': result.get('simulated', False),
                    **({'check_outcome': result['behavior_check']['outcome']} if result.get('behavior_check') else {}),
                    'error': json.loads(row['error']) if row['error'] else None,
                    'findings': [{key: f[key] for key in ('id', 'title', 'severity', 'location', 'source') if key in f}
                                 for f in result_findings(result)]})
            return {'conversation_id': cid, 'reviews': entries}

    def project_finding(self, sid, rid, fid):
        with self.store.connection() as c:
            row = c.execute('''SELECT r.snapshot_id,r.result FROM project_review_links p
                JOIN review_chat_snapshots m ON m.conversation_id=p.conversation_id
                JOIN code_reviews r ON r.snapshot_id=m.snapshot_id
                WHERE p.session_id=? AND r.id=? AND r.status='succeeded' ''', (sid, rid)).fetchone()
            if row is None:
                raise AppError('review_not_found', '这条已完成的审阅不在当前项目对话中。', 404)
            return row['snapshot_id'], _finding(json.loads(row['result']), fid)

    def snapshot(self, sid):
        with self.store.connection() as c:
            row = c.execute('SELECT payload FROM review_snapshots WHERE id=?', (sid,)).fetchone()
            if row is None:
                raise AppError('review_not_found', '审阅快照不存在。', 404)
            return json.loads(row[0])

    def create(self, sid, purpose, batch_index, model, memory_context=None):
        rid, timestamp = uuid.uuid4().hex, now()
        with self.store.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT 1 FROM review_snapshots WHERE id=?', (sid,)).fetchone() is None:
                raise AppError('review_not_found', '审阅快照不存在。', 404)
            active = c.execute("""SELECT r.id, COALESCE(json_extract(m.context,'$.enabled'),0)
                FROM code_reviews r LEFT JOIN review_memory_contexts m ON m.review_id=r.id
                WHERE r.snapshot_id=? AND r.batch_index=? AND r.status IN ('queued','running')""", (sid, batch_index)).fetchone()
            if active:
                if bool(active[1]) != bool((memory_context or {}).get('enabled')):
                    raise AppError('busy', '本批已有审阅正在运行，请等任务结束后再切换项目记忆。', 409)
                return active[0]
            c.execute('INSERT INTO code_reviews VALUES (?,?,?,?,?,?,?,?,?,?)',
                      (rid, sid, purpose, batch_index, 'queued', model, None, None, timestamp, timestamp))
            c.execute('''UPDATE sessions SET updated_at=? WHERE id=(
                SELECT p.session_id FROM project_review_links p
                JOIN review_chat_snapshots m ON m.conversation_id=p.conversation_id WHERE m.snapshot_id=?)''',
                      (timestamp, sid))
            if memory_context is not None:
                c.execute('INSERT INTO review_memory_contexts(review_id,context) VALUES (?,?)',
                          (rid, json.dumps(memory_context, ensure_ascii=False)))
        return rid

    def append_read_step(self, rid, seq, entry):
        fields = ('tool', 'status', 'side', 'path', 'start_line', 'end_line', 'evidence_id', 'matches')
        action = {key: entry[key] for key in fields if key in entry}
        with self.store.connection() as c:
            c.execute('''INSERT INTO review_read_steps (review_id,seq,action)
                SELECT id,?,? FROM code_reviews WHERE id=? AND status='running'
                ON CONFLICT(review_id,seq) DO NOTHING''', (seq, json.dumps(action, ensure_ascii=False), rid))

    def update(self, rid, status, *, result=None, error=None):
        with self.store.connection() as c:
            updated = c.execute("""UPDATE code_reviews SET status=?,error=?,updated_at=?
                                   WHERE id=? AND status IN ('queued','running')""",
                                (status, json.dumps(error, ensure_ascii=False) if error else None, now(), rid))
            if updated.rowcount and result is not None:
                model_result = separate_records(c, rid, result)
                c.execute('UPDATE code_reviews SET result=? WHERE id=?', (json.dumps(model_result, ensure_ascii=False), rid))
                if 'exploration' in model_result:
                    # The final result now owns the complete trace in this same transaction.
                    c.execute('DELETE FROM review_read_steps WHERE review_id=?', (rid,))

    def detail(self, rid):
        with self.store.connection() as c:
            c.execute('BEGIN')
            row = c.execute('''SELECT r.*,m.context AS memory_context
                FROM code_reviews r LEFT JOIN review_memory_contexts m ON m.review_id=r.id WHERE r.id=?''', (rid,)).fetchone()
            if row is None:
                raise AppError('review_not_found', '审阅记录不存在。', 404)
            detail = dict(row)
            context = detail.pop('memory_context')
            if context is not None:
                detail['memory_context'] = json.loads(context)
            detail['result'] = assemble_result(c, rid, json.loads(row['result'])) if row['result'] else None
            if not row['result']:
                steps = c.execute('SELECT action FROM review_read_steps WHERE review_id=? ORDER BY seq', (rid,))
                detail['read_steps'] = [json.loads(step['action']) for step in steps]
            detail['error'] = json.loads(row['error']) if row['error'] else None
            return detail

    def list(self):
        with self.store.connection() as c:
            rows = c.execute('''SELECT r.id,r.status,r.model,r.created_at,r.batch_index,
                                json_extract(s.payload,'$.repo_path') AS repo_path, json_extract(s.payload,'$.scope') AS scope,
                                COALESCE('复审 · ' || json_extract(s.payload,'$.recheck_of.title'),
                                         json_extract(r.result,'$.findings[0].title'), r.purpose) AS title
                                FROM code_reviews r JOIN review_snapshots s ON s.id=r.snapshot_id
                                ORDER BY r.created_at DESC LIMIT 50''').fetchall()
            return [dict(row) for row in rows]

    def recent_previews(self):
        # Recheck snapshots belong to their original finding, not to the project's preview shortcut.
        with self.store.connection() as c:
            rows = c.execute("""SELECT id, json_extract(payload,'$.repo_path') AS repo_path FROM review_snapshots
                                WHERE json_extract(payload,'$.recheck_of') IS NULL ORDER BY created_at DESC LIMIT 50""")
            projects = {}
            for row in rows:
                projects.setdefault(row['repo_path'], dict(row))
            return list(projects.values())

    def snapshot_id_for_review(self, rid):
        with self.store.connection() as c:
            row = c.execute('SELECT snapshot_id FROM code_reviews WHERE id=?', (rid,)).fetchone()
            if row is None:
                raise AppError('review_not_found', '审阅记录不存在。', 404)
            return row['snapshot_id']

    def source(self, rid, path, side):
        return self.snapshot_source(self.snapshot_id_for_review(rid), path, side)

    def source_options(self, rid):
        snapshot = self.snapshot(self.snapshot_id_for_review(rid))
        return [{'path': path, 'side': side} for (side, path), content in snapshot_sources(snapshot).items() if content]

    def snapshot_source(self, sid, path, side):
        return read_snapshot_source(self.snapshot(sid), path, side)

    def add_manual_finding(self, rid, draft):
        with self.store.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('''SELECT r.status, r.result, s.payload FROM code_reviews r
                JOIN review_snapshots s ON s.id=r.snapshot_id WHERE r.id=?''', (rid,)).fetchone()
            if row is None:
                raise AppError('review_not_found', '审阅记录不存在。', 404)
            if row['status'] != 'succeeded' or row['result'] is None:
                raise AppError('review_not_complete', '审阅完成后才能添加人工意见。', 409)
            location = draft['location']
            source = read_snapshot_source(json.loads(row['payload']), location['path'], location['side'])
            if not 1 <= location['start_line'] <= location['end_line'] <= source['line_count']:
                raise AppError('invalid_source_range', '请选择原审阅快照中的有效源码行。', 422)
            result = json.loads(row['result'])
            number = max((int(finding['id'][1:]) for finding in result_findings(result)), default=0) + 1
            fid = f'F{number}'
            finding = {**draft, 'id': fid, 'source': 'manual', 'severity': 'medium', 'explanation': '', 'suggestion': '',
                       'evidence': [{**location, 'id': fid}]}
            result.setdefault('manual_findings', []).append(finding)
            insert_finding_feedback(c, rid, fid)
            c.execute('UPDATE code_reviews SET result=?, updated_at=? WHERE id=?',
                      (json.dumps(result, ensure_ascii=False), now(), rid))
            return fid

    def finding_context(self, rid, fid):
        detail = self.detail(rid)
        if detail['status'] != 'succeeded':
            raise AppError('review_not_found', '找不到已完成的审阅。', 404)
        return self.snapshot(detail['snapshot_id']), _finding(detail['result'], fid), detail['purpose']

    @staticmethod
    def _feedback_row(c, rid, fid):
        row = c.execute('SELECT dismiss_reason,note FROM review_finding_feedback WHERE review_id=? AND finding_id=?',
                        (rid, fid)).fetchone()
        if row is None:
            if not c.execute("SELECT 1 FROM code_reviews WHERE id=? AND status='succeeded'", (rid,)).fetchone():
                raise AppError('review_not_found', '找不到已完成的审阅。', 404)
            raise AppError('finding_not_found', '这条意见不在所选审阅中。', 404)
        return row

    def feedback(self, rid, fid, decision, note, dismiss_reason=None):
        with self.store.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            previous = self._feedback_row(c, rid, fid)
            if decision != 'dismissed':
                dismiss_reason = None
            elif dismiss_reason is None:
                dismiss_reason = previous['dismiss_reason']
            if previous['dismiss_reason'] == 'false_positive' and (
                    dismiss_reason != 'false_positive' or (note is not None and note != previous['note'])):
                c.execute("DELETE FROM review_memories WHERE review_id=? AND finding_id=? AND kind='false_positive'", (rid, fid))
            c.execute('''UPDATE review_finding_feedback SET decision=?,dismiss_reason=?,note=COALESCE(?,note)
                         WHERE review_id=? AND finding_id=?''', (decision, dismiss_reason, note, rid, fid))
            c.execute('UPDATE code_reviews SET updated_at=? WHERE id=?', (now(), rid))

    def save_recheck(self, rid, fid, current):
        with self.store.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            self._feedback_row(c, rid, fid)
            existing = c.execute('''SELECT snapshot_id FROM review_finding_rechecks
                                    WHERE review_id=? AND finding_id=? AND fingerprint=?''', (rid, fid, current['fingerprint'])).fetchone()
            if existing:
                return existing['snapshot_id']
            saved = _insert_snapshot(c, current)
            owner = c.execute('''SELECT m.conversation_id FROM code_reviews r JOIN review_chat_snapshots m
                                 ON m.snapshot_id=r.snapshot_id WHERE r.id=?''', (rid,)).fetchone()[0]
            self.conversations.attach(c, saved, owner)
            c.execute('''INSERT INTO review_finding_rechecks
                      (review_id,finding_id,snapshot_id,fingerprint,created_at,outcome,note)
                      VALUES (?,?,?,?,?,'pending','')''', (rid, fid, saved['id'], saved['fingerprint'], saved['created_at']))
            c.execute('UPDATE code_reviews SET updated_at=? WHERE id=?', (now(), rid))
            return saved['id']

    def child_reviews(self, sid):
        with self.store.connection() as c:
            rows = c.execute('SELECT id,status,batch_index FROM code_reviews WHERE snapshot_id=? ORDER BY created_at DESC', (sid,)).fetchall()
            return [dict(row) for row in rows]

    def save_recheck_outcome(self, rid, fid, sid, outcome, note):
        with self.store.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            self._feedback_row(c, rid, fid)
            c.execute('''DELETE FROM review_memories WHERE review_id=? AND finding_id=? AND source_snapshot_id=?
                AND EXISTS (SELECT 1 FROM review_finding_rechecks WHERE snapshot_id=? AND (outcome<>? OR note<>?))''',
                (rid, fid, sid, sid, outcome, note))
            updated = c.execute('''UPDATE review_finding_rechecks SET outcome=?,note=?
                                   WHERE review_id=? AND finding_id=? AND snapshot_id=?''', (outcome, note, rid, fid, sid))
            if not updated.rowcount:
                raise AppError('recheck_not_found', '找不到这条意见对应的复查记录。', 404)
            c.execute('UPDATE code_reviews SET updated_at=? WHERE id=?', (now(), rid))
            row = c.execute('SELECT snapshot_id,fingerprint,created_at,outcome,note FROM review_finding_rechecks WHERE snapshot_id=?', (sid,)).fetchone()
            return dict(row)
