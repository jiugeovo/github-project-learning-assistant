"""SQLite representation of human feedback and rechecks, including the reversible v0 migration."""
from collections import defaultdict
import json


VERSION = 1
RECHECK_FIELDS = ('snapshot_id', 'fingerprint', 'created_at', 'outcome', 'note')


def result_findings(result):
    return result.get('findings', []) + result.get('manual_findings', [])


def insert_finding_feedback(connection, review_id, finding_id, decision='unreviewed', dismiss_reason=None, note=''):
    connection.execute(
        'INSERT INTO review_finding_feedback(review_id,finding_id,decision,dismiss_reason,note) VALUES (?,?,?,?,?)',
        (review_id, finding_id, decision, dismiss_reason, note),
    )


def separate_records(connection, review_id, result):
    """Store feedback and rechecks separately from the original finding details."""
    model_findings, manual_findings = [], []
    for original in result_findings(result):
        finding = original.copy()
        fid = finding['id']
        insert_finding_feedback(connection, review_id, fid, finding.pop('decision', 'unreviewed'),
                                finding.pop('dismiss_reason', None), finding.pop('note', ''))
        for record in finding.pop('rechecks', []):
            connection.execute('''INSERT INTO review_finding_rechecks
                (review_id,finding_id,snapshot_id,fingerprint,created_at,outcome,note) VALUES (?,?,?,?,?,?,?)''',
                (review_id, fid, *(record[key] for key in RECHECK_FIELDS)))
        owned = manual_findings if finding.get('source') == 'manual' else model_findings
        owned.append(finding)
    stored = {**result, 'findings': model_findings}
    if manual_findings:
        stored['manual_findings'] = manual_findings
    return stored


def assemble_result(connection, review_id, result):
    """Build the existing API/Markdown shape from a consistent database read."""
    originals = result_findings(result)
    if not originals:
        return result
    feedback = {fid: (decision, reason, note) for fid, decision, reason, note in connection.execute(
        'SELECT finding_id,decision,dismiss_reason,note FROM review_finding_feedback WHERE review_id=?', (review_id,))}
    rechecks = defaultdict(list)
    for fid, *fields in connection.execute('''SELECT finding_id,snapshot_id,fingerprint,created_at,outcome,note
        FROM review_finding_rechecks WHERE review_id=? ORDER BY seq''', (review_id,)):
        rechecks[fid].append(dict(zip(RECHECK_FIELDS, fields)))
    findings = []
    for original in originals:
        fid = original['id']
        decision, reason, note = feedback[fid]
        finding = {**original, 'decision': decision, 'note': note}
        if reason is not None:
            finding['dismiss_reason'] = reason
        if fid in rechecks:
            finding['rechecks'] = rechecks[fid]
        findings.append(finding)
    public = {**result, 'findings': findings}
    public.pop('manual_findings', None)
    return public


def _create_tables(c):
    # Each statement is part of the caller's transaction (executescript would commit it).
    c.execute('''CREATE TABLE IF NOT EXISTS review_snapshots (
        id TEXT PRIMARY KEY, payload TEXT NOT NULL, created_at TEXT NOT NULL)''')
    c.execute('''CREATE TABLE IF NOT EXISTS code_reviews (
        id TEXT PRIMARY KEY, snapshot_id TEXT NOT NULL REFERENCES review_snapshots(id),
        purpose TEXT NOT NULL, batch_index INTEGER NOT NULL, status TEXT NOT NULL,
        model TEXT NOT NULL, result TEXT, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''')
    c.execute('''CREATE TABLE review_finding_feedback (
        review_id TEXT NOT NULL REFERENCES code_reviews(id) ON DELETE CASCADE, finding_id TEXT NOT NULL,
        decision TEXT NOT NULL CHECK(decision IN ('unreviewed','accepted','dismissed')),
        dismiss_reason TEXT CHECK(dismiss_reason IN ('false_positive','deferred')),
        note TEXT NOT NULL, PRIMARY KEY(review_id,finding_id),
        CHECK(dismiss_reason IS NULL OR decision='dismissed'))''')
    c.execute('''CREATE TABLE review_finding_rechecks (
        seq INTEGER PRIMARY KEY, review_id TEXT NOT NULL, finding_id TEXT NOT NULL,
        snapshot_id TEXT NOT NULL UNIQUE REFERENCES review_snapshots(id), fingerprint TEXT NOT NULL,
        created_at TEXT NOT NULL, outcome TEXT NOT NULL CHECK(outcome IN ('pending','still_present','fixed')),
        note TEXT NOT NULL, UNIQUE(review_id,finding_id,fingerprint),
        FOREIGN KEY(review_id,finding_id) REFERENCES review_finding_feedback(review_id,finding_id) ON DELETE CASCADE)''')


def _check_links(c):
    # In v0 the same relationship was carried by the finding and the frozen snapshot.
    for rid, fid, sid, fingerprint, stored in c.execute('''SELECT r.review_id,r.finding_id,r.snapshot_id,r.fingerprint,s.payload
            FROM review_finding_rechecks r JOIN review_snapshots s ON s.id=r.snapshot_id'''):
        snapshot = json.loads(stored)
        origin = snapshot.get('recheck_of') or {}
        if snapshot['fingerprint'] != fingerprint or (origin.get('review_id'), origin.get('finding_id')) != (rid, fid):
            raise ValueError(f'复查快照与原意见不一致：{rid}/{fid}/{sid}')


def migrate_review_records(connection, target=VERSION):
    """Upgrade or downgrade the business database in one transaction. Calling twice is a no-op."""
    if target not in (0, VERSION):
        raise ValueError('不支持的审阅数据版本')
    with connection:
        connection.execute('BEGIN IMMEDIATE')
        version = connection.execute('PRAGMA user_version').fetchone()[0]
        if version == target:
            return False
        if version not in (0, VERSION):
            raise ValueError(f'数据库版本 {version} 超过当前程序支持的范围。')
        if target == VERSION:
            _create_tables(connection)
        feedback_count = recheck_count = 0
        # Freeze the ID list, then convert one review at a time, without changing its timestamp.
        ids = [row[0] for row in connection.execute('SELECT id FROM code_reviews WHERE result IS NOT NULL')]
        for rid in ids:
            raw = connection.execute('SELECT result FROM code_reviews WHERE id=?', (rid,)).fetchone()[0]
            result = json.loads(raw)
            if not result_findings(result):
                continue
            if target == VERSION:
                converted = separate_records(connection, rid, result)
                restored = assemble_result(connection, rid, converted)
                # Old records may omit defaults. Compare all meaningful values, including order and notes.
                for finding in result['findings']:
                    finding.setdefault('decision', 'unreviewed')
                    finding.setdefault('note', '')
                    if finding.get('dismiss_reason') is None:
                        finding.pop('dismiss_reason', None)
                    if not finding.get('rechecks'):
                        finding.pop('rechecks', None)
                if restored != result:
                    raise ValueError(f'迁移后无法还原审阅 {rid}')
            else:
                converted = assemble_result(connection, rid, result)
                restored = converted
            feedback_count += len(restored['findings'])
            recheck_count += sum(len(f.get('rechecks', [])) for f in restored['findings'])
            connection.execute('UPDATE code_reviews SET result=? WHERE id=?', (json.dumps(converted, ensure_ascii=False), rid))
        actual = connection.execute('''SELECT (SELECT COUNT(*) FROM review_finding_feedback),
                                              (SELECT COUNT(*) FROM review_finding_rechecks)''').fetchone()
        if tuple(actual) != (feedback_count, recheck_count):
            raise ValueError('迁移前后的意见或复查数量不一致。')
        _check_links(connection)
        if target == 0:
            connection.execute('DROP TABLE review_finding_rechecks')
            connection.execute('DROP TABLE review_finding_feedback')
        connection.execute(f'PRAGMA user_version={target}')
    return True
