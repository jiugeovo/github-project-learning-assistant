"""Experimental persistent FTS5 retrieval. Build once per immutable snapshot.

No source is imported or executed. Querying reads only a bounded candidate set;
legacy retrieval remains the production default until corpus evaluation passes.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import time
import zlib

from .retrieval import _definition_index, _explicit_symbols, _file_chunks, _tokens
from .python_graph import SnapshotImports
from .typescript_index import EXTENSIONS, TypeScriptImports, chunks_and_definitions

SCHEMA_VERSION = 3
COMPACT_SCHEMA_VERSION = 4
STORAGE_MODES = ('baseline', 'contentless', 'compressed')
APPLICATION_ID = 0x59554D41  # YUMA: never overwrite an unrelated SQLite database.
CANDIDATE_LIMIT = 128
MAX_QUERY_CHARS = 20_000
MAX_QUERY_TOKENS = 128


class SnapshotIndex:
    def __init__(self, db_path: str | Path, *, storage_mode: str = "baseline"):
        if storage_mode not in STORAGE_MODES:
            raise ValueError(f"Unknown storage mode: {storage_mode}")
        self.path = Path(db_path)
        self.storage_mode = storage_mode

    def _encode(self, value, *, ensure_ascii=False):
        raw = json.dumps(value, ensure_ascii=ensure_ascii)
        return zlib.compress(raw.encode("utf-8"), level=6) if self.storage_mode == "compressed" else raw

    @staticmethod
    def _decode(value):
        return json.loads(zlib.decompress(value) if isinstance(value, bytes) else value)

    @contextmanager
    def _connection(self, *, write=False):
        if write:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, timeout=30)
        else:
            conn = sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            if write:
                conn.commit()
        except BaseException:
            if write:
                conn.rollback()
            raise
        finally:
            conn.close()

    def build(self, files: list[dict]) -> dict:
        """Atomically replace this snapshot; failed builds preserve the old one.

        Rebuild after adding/removing files. The fingerprint covers paths and
        contents rather than trusting caller-provided blob hashes.
        """
        started = time.perf_counter()
        files = sorted(files, key=lambda f: f['path'])
        if len({f['path'] for f in files}) != len(files):
            raise ValueError('Snapshot paths must be unique')
        digest = hashlib.sha256()
        chunks, indexes, ts_imports = [], {}, {}
        for file in files:
            for value in (file['path'], file['content']):
                encoded = value.encode('utf-8')
                digest.update(len(encoded).to_bytes(8, 'big'))
                digest.update(encoded)
            if Path(file['path']).suffix in EXTENSIONS:
                file_chunks, index, bindings = chunks_and_definitions(file)
                indexes[file['path']] = index
                ts_imports[file['path']] = bindings
            else:
                file_chunks = _file_chunks(file)
                indexes[file['path']] = _definition_index(file, file_chunks)
            chunks.extend(file_chunks)
        for i, chunk in enumerate(chunks, 1):
            chunk['id'] = f'C{i}'
        ids = {id(chunk): i for i, chunk in enumerate(chunks, 1)}
        graph = SnapshotImports(files, indexes)
        ts_graph = TypeScriptImports(indexes, ts_imports)
        definitions = [(path, d) for path, idx in indexes.items() for group in idx.values() for d in group]
        df = Counter()
        rows = []
        for i, chunk in enumerate(chunks, 1):
            counts = Counter(_tokens(chunk['text']))
            df.update(counts.keys())
            rows.append((i, chunk['path'], chunk['start_line'], chunk['end_line'],
                         self._encode(chunk), self._encode(counts, ensure_ascii=True),
                         ' '.join(_tokens(chunk['path'])), ' '.join(_tokens(chunk['text']))))
        with self._connection(write=True) as c:
            c.execute('BEGIN IMMEDIATE')
            application_id = c.execute('PRAGMA application_id').fetchone()[0]
            existing = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone()
            if application_id != APPLICATION_ID and (existing or application_id):
                raise ValueError('Refusing to replace an unrelated database; use a dedicated snapshot index')
            c.execute(f'PRAGMA application_id={APPLICATION_ID}')
            for table in ('chunks', 'search', 'symbols', 'links', 'terms', 'metadata'):
                c.execute(f'DROP TABLE IF EXISTS {table}')
            c.execute('CREATE TABLE chunks (id INTEGER PRIMARY KEY, path TEXT, start_line INTEGER, end_line INTEGER, payload TEXT, counts TEXT)')
            content_option = ", content=''" if self.storage_mode != "baseline" else ""
            # Retain positions and column sizes: candidate BM25 is unchanged.
            c.execute("CREATE VIRTUAL TABLE search USING fts5(path_tokens, body_tokens, "
                      "tokenize='unicode61 tokenchars _'" + content_option + ")")
            c.execute('CREATE TABLE symbols (qualified TEXT, name TEXT, chunk_id INTEGER)')
            c.execute('CREATE INDEX symbol_name ON symbols(name)')
            c.execute('CREATE INDEX symbol_qualified ON symbols(qualified)')
            c.execute('CREATE TABLE links (source INTEGER, target INTEGER, kind TEXT, position INTEGER)')
            c.execute('CREATE INDEX link_source ON links(source)')
            c.execute('CREATE TABLE terms (token TEXT PRIMARY KEY, frequency INTEGER)')
            c.execute('CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)')
            c.executemany('INSERT INTO chunks VALUES (?,?,?,?,?,?)', [r[:6] for r in rows])
            c.executemany('INSERT INTO search(rowid,path_tokens,body_tokens) VALUES (?,?,?)', [(r[0], r[6], r[7]) for r in rows])
            c.executemany('INSERT INTO terms VALUES (?,?)', df.items())
            for path, definition in definitions:
                source = ids[id(definition['chunk'])]
                qualified = definition['qualified']
                c.execute('INSERT INTO symbols VALUES (?,?,?)', (qualified, qualified.rsplit('.', 1)[-1], source))
                for position, fragment in enumerate(definition['fragments']):
                    target = ids[id(fragment)]
                    if target != source:
                        c.execute('INSERT INTO links VALUES (?,?,?,?)', (source, target, 'continuation', position))
                callees = []
                for name in sorted(definition['calls']):
                    callees.extend(d for d in indexes[path].get(name.rsplit('.', 1)[-1].lower(), []) if d['qualified'] == name)
                for name in sorted(definition['imported_calls']):
                    resolver = ts_graph if path in ts_imports else graph
                    callees.extend(resolver.resolve_call(path, name))
                targets = list(dict.fromkeys(ids[id(fragment)] for d in callees for fragment in d['fragments']))
                for position, target in enumerate(targets[:128]):
                    c.execute('INSERT INTO links VALUES (?,?,?,?)', (source, target, 'related', position))
            metadata = {'schema_version': SCHEMA_VERSION if self.storage_mode == 'baseline' else COMPACT_SCHEMA_VERSION,
                        'storage_mode': self.storage_mode, 'fingerprint': digest.hexdigest(),
                        'files': len(files), 'chunks': len(chunks), 'symbols': len(definitions)}
            c.executemany('INSERT INTO metadata VALUES (?,?)', [(k, json.dumps(v)) for k, v in metadata.items()])
        return metadata | {'build_ms': (time.perf_counter() - started) * 1000}

    def select_chunks(self, question: str, history: list[dict] | None = None) -> list[dict]:
        question = question[:MAX_QUERY_CHARS]
        query = Counter(_tokens(question)[:MAX_QUERY_TOKENS])
        history_tokens = Counter()
        for message in (history or [])[-6:]:
            history_tokens.update(_tokens(str(message.get('content', ''))[-5000:]))
        with self._connection() as c:
            metadata = {r['key']: json.loads(r['value']) for r in c.execute('SELECT * FROM metadata')}
            if metadata['schema_version'] not in (SCHEMA_VERSION, COMPACT_SCHEMA_VERSION):
                raise ValueError('Index schema changed; rebuild snapshot index')
            forced = {}
            weak_current = {}
            explicit = _explicit_symbols(question)
            history_symbols = set()
            for message in (history or [])[-2:]:
                history_symbols.update(_explicit_symbols(str(message.get('content', ''))[-5000:]))
            for requested in sorted(explicit | history_symbols)[:64]:
                if '.' in requested:
                    # Preserve legacy module-qualified suffix matching.
                    parts = requested.split('.')
                    names = ['.'.join(parts[i:]) for i in range(len(parts) - 1)]
                    found = []
                    for name in names:
                        found.extend(c.execute('SELECT chunk_id FROM symbols WHERE qualified=? LIMIT 128', (name,)))
                    priority = 2
                else:
                    found = c.execute('SELECT chunk_id FROM symbols WHERE name=? LIMIT 128', (requested,)).fetchall()
                    priority = 1
                if requested not in explicit:
                    priority = 0
                elif len(found) > 1 and requested.islower() and '_' not in requested and '.' not in requested:
                    # A common bare word with many definitions is not a clear
                    # topic switch (e.g. a field name in a followup). Preserve
                    # the recent specific symbol instead of forcing unrelated
                    # definitions from across the repository.
                    for row in found:
                        weak_current[row['chunk_id']] = priority
                    continue
                for row in found:
                    forced[row['chunk_id']] = max(forced.get(row['chunk_id'], 0), priority)
            if not forced:
                forced = weak_current
            if any(priority > 0 for priority in forced.values()):
                forced = {key: priority for key, priority in forced.items() if priority > 0}
            # Bound explicit lookups too, preferring qualified symbols.
            forced = dict(sorted(forced.items(), key=lambda item: (-item[1], item[0]))[:CANDIDATE_LIMIT])
            candidates = set(forced)
            # Literal quoted tokens prevent user text from becoming FTS syntax.
            for tokens in (query, history_tokens):
                selected = list(tokens)[:128]
                if not selected:
                    continue
                expression = ' OR '.join('"' + token.replace('"', '""') + '"' for token in selected)
                candidates.update(r['rowid'] for r in c.execute(
                    'SELECT rowid FROM search WHERE search MATCH ? ORDER BY bm25(search,5.0,1.0),rowid LIMIT ?',
                    (expression, CANDIDATE_LIMIT)))
            if not candidates:
                return []
            term_df = {token: (c.execute('SELECT frequency FROM terms WHERE token=?', (token,)).fetchone() or [0])[0] for token in query}
            cache = {}
            def get(chunk_id):
                if chunk_id not in cache:
                    row = c.execute('SELECT payload,counts FROM chunks WHERE id=?', (chunk_id,)).fetchone()
                    cache[chunk_id] = (self._decode(row['payload']), self._decode(row['counts']))
                return cache[chunk_id]
            scores = []
            for chunk_id in candidates:
                chunk, counts = get(chunk_id)
                path_tokens = set(_tokens(chunk['path']))
                score = sum((1 + math.log((metadata['chunks'] + 1) / (term_df[token] + 1))) * min(freq, 2) *
                            (min(counts.get(token, 0), 5) + (5 if token in path_tokens else 0)) for token, freq in query.items())
                score += sum(0.18 * min(freq, 2) * (min(counts.get(token, 0), 3) + (2 if token in path_tokens else 0))
                             for token, freq in history_tokens.items() if token not in query)
                for symbol in re.findall(r'\b(?:async\s+)?(?:def|class)\s+([A-Za-z_][A-Za-z_0-9]*)', chunk['text']):
                    if symbol.lower() in question.lower():
                        score += 18
                if chunk_id in forced:
                    score += 1000
                if forced and not any(word in question.lower() for word in ('test', 'example', 'readme', '测试', '示例', '文档')):
                    path_lower = chunk['path'].lower()
                    if any(part in path_lower for part in ('/tests/', '/test/', '.spec.', '.test.', '/docs/', '.agents/')) or path_lower.startswith(('test_', 'tests/', 'docs/')):
                        score *= 0.5
                score /= 1 + len(chunk['text']) / 18000
                if score > 0:
                    scores.append((chunk_id, score, chunk))
            scores.sort(key=lambda item: (-forced.get(item[0], 0), -item[1], item[2]['path'], item[2]['start_line']))
            seeds = [item[0] for item in scores[:4]]
            continuation, related = [], []
            related_candidates = []
            related_priorities = {}
            for source in seeds:
                for row in c.execute('SELECT * FROM links WHERE source=? ORDER BY position,target', (source,)):
                    if row['kind'] == 'continuation':
                        continuation.append(row['target'])
                    elif row['target'] not in seeds and row['target'] not in related_candidates:
                        related_candidates.append(row['target'])
                    if row['kind'] == 'related':
                        related_priorities[row['target']] = max(related_priorities.get(row['target'], 0), int(source in forced))
            if any(Path(get(seed)[0]['path']).suffix in EXTENSIONS for seed in seeds):
                def relevance(target):
                    chunk, counts = get(target)
                    symbol_tokens = set(_tokens(' '.join(chunk.get('symbols', []) + chunk.get('enclosing_symbols', []))))
                    return sum(min(counts.get(token, 0), 3) + (8 if token in symbol_tokens else 0) for token in query)
                related_candidates.sort(key=lambda target: (-related_priorities.get(target, 0), -relevance(target)))
            related = related_candidates[:4]
            split = max(4, min(len(forced), 10))
            ordered = [item[0] for item in scores[:split]] + continuation + related + [item[0] for item in scores[split:]]
            chosen, seen, length = [], set(), 0
            for chunk_id in ordered:
                if len(chosen) >= 10:
                    break
                if chunk_id in seen:
                    continue
                chunk, _ = get(chunk_id)
                if length + len(chunk['text']) > 28000:
                    continue
                chosen.append(chunk)
                seen.add(chunk_id)
                length += len(chunk['text'])
            return chosen


    def review_context(self, changed_ranges):
        """Find definitions, direct dependencies, callers and lexical references."""
        seeds, candidates, names = {}, [], set()
        with self._connection() as c:
            for change in changed_ranges:
                rows = c.execute('''SELECT DISTINCT s.qualified,s.name,s.chunk_id
                    FROM symbols s JOIN chunks root ON root.id=s.chunk_id
                    LEFT JOIN links continuation ON continuation.source=root.id AND continuation.kind='continuation'
                    LEFT JOIN chunks body ON body.id=continuation.target
                    WHERE root.path=? AND ((root.start_line<=? AND root.end_line>=?)
                        OR (body.start_line<=? AND body.end_line>=?))
                    ORDER BY s.chunk_id,s.qualified LIMIT 32''',
                    (change['path'], change['end_line'], change['start_line'], change['end_line'], change['start_line']))
                for row in rows:
                    seeds[(row['qualified'], row['chunk_id'])] = dict(row)
                    names.add(row['name'])
            seeds = list(seeds.values())[:16]
            root_ids = sorted({seed['chunk_id'] for seed in seeds})
            if not root_ids:
                return {'symbols': [], 'chunks': [], 'candidate_count': 0}
            for root in root_ids:
                candidates.append((root, 'definition'))
            # A changed caller can break state restored by its direct dependency.
            # Prefer one definition per cross-file dependency before distant callers
            # consume the evidence budget. Existing links resolve snapshot imports.
            placeholders = ','.join('?' for _ in root_ids)
            dependencies = c.execute('''SELECT DISTINCT link.target,link.source,link.position
                FROM links link JOIN chunks origin ON origin.id=link.source
                JOIN chunks dependency ON dependency.id=link.target
                JOIN symbols symbol ON symbol.chunk_id=dependency.id
                WHERE link.kind='related' AND link.source IN (''' + placeholders + ''')
                    AND origin.path!=dependency.path
                ORDER BY link.source,link.position,link.target LIMIT 32''', root_ids)
            candidates.extend((row['target'], 'dependency') for row in dependencies)
            targets = list(root_ids)
            for root in root_ids:
                targets.extend(r[0] for r in c.execute("SELECT target FROM links WHERE source=? AND kind='continuation' ORDER BY position", (root,)))
            for depth in range(2):
                if not targets:
                    break
                placeholders = ','.join('?' for _ in targets)
                callers = [r[0] for r in c.execute(
                    "SELECT DISTINCT source FROM links WHERE kind='related' AND target IN (" + placeholders + ') ORDER BY source LIMIT 64', targets)]
                for caller in callers:
                    row = c.execute('SELECT path FROM chunks WHERE id=?', (caller,)).fetchone()
                    test = bool(re.search(r'(^|/)(tests?|test_[^/]*)(/|\.)|\.(test|spec)\.', row['path']))
                    if depth == 1 and not test:
                        continue
                    kind = 'test' if test else 'caller'
                    candidates.append((caller, kind))
                    candidates.extend((r[0], kind) for r in c.execute("SELECT target FROM links WHERE source=? AND kind='continuation' ORDER BY position", (caller,)))
                    names.update(r[0] for r in c.execute('SELECT name FROM symbols WHERE chunk_id=?', (caller,)))
                targets = callers
            # Type/interface definitions mentioned by the changed definition.
            for root in root_ids:
                chunk = self._decode(c.execute('SELECT payload FROM chunks WHERE id=?', (root,)).fetchone()[0])
                type_names = sorted(set(re.findall(r'\b[A-Z][A-Za-z_0-9]*\b', chunk['text'])))[:16]
                for name in type_names:
                    candidates.extend((r[0], 'interface') for r in c.execute('SELECT chunk_id FROM symbols WHERE name=? ORDER BY chunk_id LIMIT 8', (name,)))
            chosen, seen = [], set()
            for chunk_id, kind in candidates:
                if chunk_id in seen:
                    continue
                row = c.execute('SELECT payload FROM chunks WHERE id=?', (chunk_id,)).fetchone()
                chosen.append({**self._decode(row[0]), 'kind': kind})
                seen.add(chunk_id)
        for chunk in self.select_chunks(' '.join(sorted(names)) + ' 测试'):
            key = (chunk['path'], chunk['start_line'], chunk['end_line'])
            if any((item['path'], item['start_line'], item['end_line']) == key for item in chosen):
                continue
            test = bool(re.search(r'(^|/)(tests?|test_[^/]*)(/|\.)|\.(test|spec)\.', chunk['path']))
            chosen.append({**chunk, 'kind': 'test_reference' if test else 'reference'})
        return {'symbols': seeds, 'chunks': chosen, 'candidate_count': len(chosen)}
