"""Consistent SQLite backup, including WAL, without changing the source DB."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import ROOT


def backup(mode):
    source = ROOT / 'data' / mode / 'sessions.sqlite3'
    if not source.is_file():
        raise SystemExit(f'No {mode} database found.')
    directory = ROOT / 'data/backups'
    directory.mkdir(parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target = directory / f'{mode}-{name}-{uuid.uuid4().hex[:6]}.sqlite3'
    with sqlite3.connect(source.as_uri() + '?mode=ro', uri=True) as original:
        with sqlite3.connect(target) as copied:
            original.backup(copied)
            if copied.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('Backup integrity check failed')
    print(target)
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=['live', 'offline'], default='live')
    backup(parser.parse_args().mode)
