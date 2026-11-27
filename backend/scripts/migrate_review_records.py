"""While the service is stopped, migrate an existing Yuema database or restore the old storage format."""
import argparse
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.review_records import migrate_review_records


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('direction', choices=('up', 'down'))
    parser.add_argument('--database', type=Path, required=True)
    args = parser.parse_args()
    database = args.database.resolve()
    with sqlite3.connect(database.as_uri() + '?mode=rw', uri=True) as connection:
        connection.execute('PRAGMA foreign_keys=ON')
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'sessions', 'tasks'}.issubset(tables):
            parser.error('请选择阅码的 sessions.sqlite3 业务数据库。')
        changed = migrate_review_records(connection, target=int(args.direction == 'up'))
        print(database, 'version', connection.execute('PRAGMA user_version').fetchone()[0],
              'converted' if changed else 'already current')
