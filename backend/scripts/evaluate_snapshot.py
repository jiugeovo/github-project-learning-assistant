"""Read-only regression against a saved source snapshot; no API/model calls.

The output separates retrieval checks from the human semantic-answer rubric.
It never treats identifier overlap as proof that a generated answer is true.
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import ROOT
from app.model import _bounded_chunks
from app.retrieval import select_chunks


def evaluate(files, cases):
    results = []
    for case in cases:
        chunks = _bounded_chunks(files, select_chunks(files, case['question'], case['history']))
        missing = [item for item in case['required'] if not any(
            chunk['path'] == item['path'] and item['symbol'] in chunk.get('symbols', []) and item['needle'] in chunk['text']
            for chunk in chunks
        )]
        results.append({
            'id': case['id'], 'retrieval': 'miss' if missing else ('pass' if case['required'] else 'no_answer_case'),
            'missing': missing, 'sources': [{key: c[key] for key in ('path', 'start_line', 'end_line', 'symbols')} for c in chunks],
            'answer_review': 'not_run', 'expected': case['expected'], 'reject': case['reject'],
        })
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--session', required=True)
    parser.add_argument('--db', type=Path, default=ROOT / 'data/live/sessions.sqlite3')
    args = parser.parse_args()
    rubric = json.loads((ROOT / 'docs/testing/schedule-questions.json').read_text(encoding='utf-8'))
    with sqlite3.connect(args.db.resolve().as_uri() + '?mode=ro', uri=True) as connection:
        connection.row_factory = sqlite3.Row
        session = connection.execute('SELECT repo FROM sessions WHERE id=?', (args.session,)).fetchone()
        if session is None:
            raise SystemExit('Session not found.')
        repo = json.loads(session['repo'])
        if repo['full_name'] != rubric['repository'] or repo['commit'] != rubric['commit']:
            raise SystemExit('Snapshot does not match the pinned evaluation rubric.')
        files = [dict(row) for row in connection.execute('SELECT path,content FROM files WHERE session_id=? ORDER BY path', (args.session,))]
    results = evaluate(files, rubric['cases'])
    print(json.dumps({'repository': repo['full_name'], 'commit': repo['commit'], 'results': results}, ensure_ascii=False, indent=2))
    return 1 if any(item['retrieval'] == 'miss' for item in results) else 0


if __name__ == '__main__':
    raise SystemExit(main())
