"""Historical feedback, scoped finding IDs and reversible storage."""
import json
import sqlite3

import pytest
from app.db import Store
from app.review_records import migrate_review_records
from app.review_store import ReviewStore


def old_database(tmp_path, *, broken_origin=False):
    db = Store(tmp_path)
    db.initialize()
    record = {'snapshot_id': 'again', 'fingerprint': 'v2', 'created_at': 'capture time',
              'outcome': 'pending', 'note': '原依据'}
    old = {
        'one': {'findings': [{'id': 'F1', 'title': '空值', 'location': {'path': 'page.py'}, 'decision': 'accepted',
                              'note': '原理由', 'rechecks': [record]}], 'summary': '原始模型摘要'},
        'two': {'findings': [{'id': 'F1', 'decision': 'dismissed', 'note': '旧版忽略'}]},
    }
    with db.connection() as c:
        c.executescript('''
            CREATE TABLE review_snapshots (id TEXT PRIMARY KEY, payload TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE TABLE code_reviews (id TEXT PRIMARY KEY, snapshot_id TEXT NOT NULL REFERENCES review_snapshots(id),
                purpose TEXT NOT NULL, batch_index INTEGER NOT NULL, status TEXT NOT NULL,
                model TEXT NOT NULL, result TEXT, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        ''')
        c.execute("INSERT INTO review_snapshots VALUES ('first','{}','initial')")
        snapshot = {'fingerprint': 'v2', 'recheck_of': {'review_id': 'two' if broken_origin else 'one', 'finding_id': 'F1'}}
        c.execute("INSERT INTO review_snapshots VALUES ('again',?,'capture time')", (json.dumps(snapshot),))
        for rid, result in old.items():
            c.execute("INSERT INTO code_reviews VALUES (?,'first','',0,'succeeded','stub',?,NULL,'created','saved')",
                      (rid, json.dumps(result)))
    return db, old


def test_split_records_and_rollback_with_later_human_edits(tmp_path):
    db, old = old_database(tmp_path)
    reviews = ReviewStore(db)
    reviews.initialize()
    reviews.initialize()
    assert {rid: reviews.detail(rid)['result'] for rid in old} == old
    with db.connection() as c:
        raw = c.execute("SELECT result FROM code_reviews WHERE id='one'").fetchone()[0]
        assert json.loads(raw)['findings'][0] == {'id': 'F1', 'title': '空值', 'location': {'path': 'page.py'}}
        assert c.execute('SELECT COUNT(*) FROM review_finding_feedback').fetchone()[0] == 2
        assert c.execute('SELECT COUNT(*) FROM review_finding_rechecks').fetchone()[0] == 1
    reviews.feedback('one', 'F1', 'dismissed', '稍后修复', 'deferred')
    reviews.save_recheck_outcome('one', 'F1', 'again', 'fixed', '缺少账号时显示提示')
    wanted = {rid: reviews.detail(rid)['result'] for rid in old}
    assert wanted['two'] == old['two']
    with db.connection() as c:
        assert c.execute("SELECT result FROM code_reviews WHERE id='one'").fetchone()[0] == raw
        assert migrate_review_records(c, 0)
        assert not migrate_review_records(c, 0)
        assert {rid: json.loads(result) for rid, result in c.execute('SELECT id,result FROM code_reviews')} == wanted
        assert c.execute('PRAGMA user_version').fetchone()[0] == 0
        assert not c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'review_finding_%'").fetchall()
        assert migrate_review_records(c)
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
    assert reviews.detail('one')['result'] == wanted['one']


def test_migration_rolls_back_tables_and_results_if_link_points_to_another_finding(tmp_path):
    db, old = old_database(tmp_path, broken_origin=True)
    with db.connection() as c:
        with pytest.raises(ValueError, match='one/F1/again'):
            migrate_review_records(c)
        assert c.execute('PRAGMA user_version').fetchone()[0] == 0
        assert not c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'review_finding_%'").fetchall()
        assert {rid: json.loads(result) for rid, result in c.execute('SELECT id,result FROM code_reviews')} == old
