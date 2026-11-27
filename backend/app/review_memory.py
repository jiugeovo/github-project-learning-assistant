"""Human-selected project memories and deterministic matches against a frozen review batch."""
import ast
from collections import defaultdict
import json
import os
from pathlib import PurePosixPath

from .db import dump, now
from .domain import AppError
from .review_records import result_findings
from .review_recheck import _current_path, _target_path
from .typescript_index import EXTENSIONS, parse_file


def _definitions(path, text):
    """Return qualified names with precise line ranges, including the body of a method."""
    suffix = PurePosixPath(path).suffix
    if suffix in EXTENSIONS:
        nodes, _ = parse_file({'path': path, 'content': text})
        return [(name, n.start_point.row + 1, n.end_point.row + 1) for name, n in nodes]
    if suffix != '.py':
        return []
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    scopes = []
    def visit(node, parent):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            parent = parent + '.' + node.name if parent else node.name
            start = min((d.lineno for d in node.decorator_list), default=node.lineno)
            scopes.append((parent, start, node.end_lineno))
        for child in ast.iter_child_nodes(node):
            visit(child, parent)
    visit(tree, '')
    return scopes


class _Symbols:
    def __init__(self, snapshot):
        self.text = {(f['path'], 'new'): f['content'] for f in snapshot.get('context_files', [])}
        for f in snapshot['files']:
            self.text[f['path'], 'new'] = f['after']
            self.text[f['old_path'], 'old'] = f['before']
        self.ranges = {}

    def at(self, path, side, start, end):
        key = (path, side)
        if key not in self.ranges:
            self.ranges[key] = sorted(_definitions(path, self.text.get(key) or ''), key=lambda s: s[2] - s[1])
        return next((name for name, first, last in self.ranges[key] if first <= start <= end <= last), None)


def _targets(original, finding, recheck):
    symbols = _Symbols(original)
    targets = defaultdict(set)
    for ref in [finding['location'], *finding['evidence']]:
        path = _target_path(original, ref)
        if recheck:
            path = _current_path(recheck, path)
        name = symbols.at(ref['path'], ref['side'], ref['start_line'], ref['end_line'])
        names = targets[path]
        if name:
            names.add(name)
    return {path: sorted(names) for path, names in targets.items()}


def _batch_locations(batch, context, paths, symbols):
    # Prefer a current changed line over the previous side of the same edit.
    locations = {}
    def add(path, side, start, end, kind, evidence_id):
        if path in paths:
            symbol = symbols.at(path, side, start, end)
            key = (path, symbol, kind)
            if key not in locations or (side == 'new' and locations[key]['side'] == 'old'):
                locations[key] = {'path': path, 'side': side, 'start_line': start, 'end_line': end,
                                  'kind': kind, 'symbol': symbol, 'evidence_id': evidence_id}
    for unit in batch['units']:
        for e in unit['evidence']:
            for line in e['changed_lines']:
                add(e['path'], e['side'], line, line, 'change', e['id'])
    for e in context.get('evidence', []):
        add(e['path'], e['side'], e['start_line'], e['end_line'], e['kind'], e['id'])
    return locations.values()


def _ranked_matches(memories, locations):
    ranked = []
    for memory in memories:
        hits = {}
        for loc in locations:
            names = memory['targets'].get(loc['path'])
            if names is None or (names and loc['symbol'] not in names):
                continue
            kind = loc['kind']
            priority = 0 if kind == 'change' else 2 if kind in ('reference', 'test_reference') else 1
            rank = (not bool(names), priority, loc['side'] == 'old', loc['path'], loc['start_line'])
            symbol = loc['symbol'] if names else None
            key = (loc['path'], symbol)
            if key not in hits or rank < hits[key][0]:
                hits[key] = (rank, {**loc, 'symbol': symbol})
        if hits:
            ordered = sorted(hits.values(), key=lambda h: h[0])
            ranked.append((ordered[0][0][:3], {k: v for k, v in memory.items() if k != 'targets'} |
                           {'matches': [loc for _, loc in ordered[:2]]}))
    # Ties preserve the database order (most recently remembered, then stable IDs).
    ranked.sort(key=lambda item: item[0])
    return [item for _, item in ranked[:3]]


_MEMORY_FIELDS = 'review_id,finding_id,source_snapshot_id,project,kind,title,trigger,reason,targets,updated_at'
_MEMORY_SELECT = '''SELECT m.*, (r.id IS NOT NULL AND s.id IS NOT NULL) AS source_available
    FROM review_memories m
    LEFT JOIN code_reviews r ON r.id=m.review_id
    LEFT JOIN review_snapshots s ON s.id=m.source_snapshot_id'''


def _public_memory(row):
    memory = dict(row)
    sid = memory.pop('source_snapshot_id')
    memory['recheck_snapshot_id'] = None if memory['kind'] == 'false_positive' else sid
    memory['source_available'] = bool(memory['source_available'])
    memory['targets'] = json.loads(memory['targets'])
    return memory


class ProjectMemories:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def initialize(c):
        # Keep source IDs as provenance after the original records are deleted.
        legacy = c.execute('PRAGMA foreign_key_list(review_memories)').fetchone() is not None
        if legacy:
            c.execute('ALTER TABLE review_memories RENAME TO review_memories_legacy')
        c.execute('''CREATE TABLE IF NOT EXISTS review_memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            review_id TEXT NOT NULL, finding_id TEXT NOT NULL,
            source_snapshot_id TEXT NOT NULL, project TEXT NOT NULL,
            kind TEXT NOT NULL, title TEXT NOT NULL, trigger TEXT NOT NULL, reason TEXT NOT NULL,
            targets TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(review_id,finding_id,source_snapshot_id))''')
        if legacy:
            c.execute(f'INSERT INTO review_memories ({_MEMORY_FIELDS}) SELECT {_MEMORY_FIELDS} FROM review_memories_legacy ORDER BY rowid')
            c.execute('DROP TABLE review_memories_legacy')
        c.execute('CREATE INDEX IF NOT EXISTS review_memories_project ON review_memories(project)')

    def list(self):
        with self.db.connection() as c:
            rows = c.execute(_MEMORY_SELECT + ' ORDER BY m.project,m.updated_at DESC,m.id DESC')
            return [_public_memory(row) for row in rows]

    def delete(self, memory_id):
        with self.db.connection() as c:
            c.execute('DELETE FROM review_memories WHERE id=?', (memory_id,))

    def sources(self, rid):
        with self.db.connection() as c:
            rows = c.execute('SELECT finding_id,source_snapshot_id FROM review_memories WHERE review_id=? ORDER BY finding_id,source_snapshot_id', (rid,))
            sources = defaultdict(list)
            for fid, sid in rows:
                sources[fid].append(sid)
            return dict(sources)

    def set(self, rid, fid, recheck_id, remember, reason):
        with self.db.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('''SELECT r.snapshot_id,r.result,f.decision,f.dismiss_reason,f.note
                FROM code_reviews r JOIN review_finding_feedback f ON f.review_id=r.id
                WHERE r.id=? AND f.finding_id=?''', (rid, fid)).fetchone()
            if row is None:
                raise AppError('finding_not_found', '找不到这条审阅意见。', 404)
            sid = recheck_id or row['snapshot_id']
            if not remember:
                c.execute('DELETE FROM review_memories WHERE review_id=? AND finding_id=? AND source_snapshot_id=?', (rid, fid, sid))
                return
            if recheck_id:
                record = c.execute('SELECT outcome,note FROM review_finding_rechecks WHERE review_id=? AND finding_id=? AND snapshot_id=?',
                                   (rid, fid, recheck_id)).fetchone()
                if record is None:
                    raise AppError('recheck_not_found', '找不到这条意见的复查记录。', 404)
                kind, note = record
            else:
                kind = row['dismiss_reason'] if row['decision'] == 'dismissed' else None
                note = row['note']
            if kind not in ('false_positive', 'fixed', 'still_present'):
                raise AppError('memory_ineligible', '请先标为误报，或保存明确的人工复查结论。', 409)
            basis = note.strip() or (reason or '').strip()
            if not basis:
                raise AppError('memory_reason_required', '请补充下次要核对的依据。', 422)
            original = json.loads(c.execute('SELECT payload FROM review_snapshots WHERE id=?', (row['snapshot_id'],)).fetchone()[0])
            recheck = json.loads(c.execute('SELECT payload FROM review_snapshots WHERE id=?', (recheck_id,)).fetchone()[0]) if recheck_id else None
            finding = next(f for f in result_findings(json.loads(row['result'])) if f['id'] == fid)
            c.execute('''INSERT INTO review_memories
                (review_id,finding_id,source_snapshot_id,project,kind,title,trigger,reason,targets,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(review_id,finding_id,source_snapshot_id) DO UPDATE SET
                kind=excluded.kind,reason=excluded.reason,updated_at=excluded.updated_at
                WHERE review_memories.reason<>excluded.reason OR review_memories.kind<>excluded.kind''',
                (rid, fid, sid, os.path.normcase(original['repo_path']), kind, finding['title'], finding['trigger'],
                 basis, dump(_targets(original, finding, recheck)), now()))

    def for_preview(self, snapshot, batches):
        return self._matches(snapshot, list(enumerate(batches)))

    def for_review(self, snapshot, index, batch):
        """Freeze the small set of historical notes and current evidence IDs sent to the model."""
        matches = self._matches(snapshot, [(index, batch)])[0]
        entries = []
        for number, memory in enumerate(matches, start=1):
            entry = {key: memory[key] for key in ('id', 'review_id', 'finding_id', 'recheck_snapshot_id', 'kind', 'updated_at')}
            entry['label'] = f'M{number}'
            entry['evidence_ids'] = list(dict.fromkeys(match['evidence_id'] for match in memory['matches']))
            entry['truncated'] = False
            for field, limit in (('title', 180), ('trigger', 320), ('reason', 480)):
                value = ' '.join(memory[field].split())
                if len(value) > limit:
                    value = value[:limit - 1] + '…'
                    entry['truncated'] = True
                entry[field] = value
            entries.append(entry)
        return entries

    def _matches(self, snapshot, indexed_batches):
        with self.db.connection() as c:
            rows = c.execute(_MEMORY_SELECT + '''
                WHERE m.project=? ORDER BY m.updated_at DESC,m.review_id,m.finding_id,m.source_snapshot_id''',
                (os.path.normcase(snapshot['repo_path']),))
            memories = [_public_memory(row) for row in rows]
        if not memories:
            return [[] for _ in indexed_batches]
        paths = {path for memory in memories for path in memory['targets']}
        symbols = _Symbols(snapshot)
        contexts = snapshot.get('context_batches')
        return [_ranked_matches(memories, _batch_locations(batch, contexts[i] if contexts else {}, paths, symbols))
                for i, batch in indexed_batches]
