# Experimental persistent retrieval index

Legacy retrieval remains the default. Set `RETRIEVAL_BACKEND=sqlite_fts5` before
starting the app to opt into persistent indexed retrieval for answers and
regeneration. Reading-guide retrieval is unchanged. No saved conversations are
rewritten, and enabling the setting does not invoke a model.

## API

```python
from app.retrieval_index import SnapshotIndex

index = SnapshotIndex('data/experiments/my-snapshot.sqlite3')
stats = index.build(files)  # list of {"path": ..., "content": ...}
chunks = index.select_chunks('Scheduler.every 如何工作？', history=[])
```

Use a **dedicated database path per snapshot**, not the application's
`sessions.sqlite3`. `build` replaces this index's tables transactionally. Never
point it at another database. Old readers see the old complete snapshot until a
successful rebuild commits. Reopening the same index requires no source files or
AST parsing. Query connections open read-only and do not create a missing DB.

The index stores source fragments, pretokenized FTS5 fields, document frequencies,
Python and TypeScript symbol definitions, bounded continuation/call relationships and metadata.
The manifest fingerprint uses content and paths, not unverified supplied hashes.
For the standalone API, build after adding/removing/changing selected files.
The application integration manages this automatically: per-session directories
contain schema-versioned, content-addressed indexes. Successful imports trigger
best-effort indexing; existing sessions are lazily backfilled on first query.
Schema/content changes build a new derived index without modifying sessions DB.
Deleted sessions remove all derived indexes, even when the backend is disabled.
Old derived versions remain until session deletion; monitor cache disk usage.
Missing FTS5, corrupt caches and other index errors fall back to legacy retrieval
with a warning and sanitized exception-type diagnostics. Corrupt cache files
are retained; remove the derived session cache while the app is stopped to rebuild.
Fingerprints still read and hash the selected source snapshot, so warm end-to-end
retrieval includes that linear preparation cost. Generation metadata separates
prepare_ms, query_ms and total_ms from model-call duration.

## Retrieval and limits

- Shares the existing tokenizer, exact source-line chunking and conservative
  Python import resolver. It never imports or executes indexed source.
- FTS5 selects up to 128 candidates for the current query, 128 for recent history
  and 128 exact-symbol candidates. The existing lexical score reranks their union
  using global document frequencies. This is an approximation, not a guarantee
  of identical legacy top-k on larger corpora.
- Current question is bounded to 20,000 characters and 128 tokens; exact-symbol
  lookup considers at most 64 symbols. History uses the existing last six
  messages / last 5,000 characters each.
- Literal FTS tokens and parameterized SQL prevent question text from injecting
  FTS operators or SQL. Qualified symbols retain priority over loose matches.
- Precomputed one-hop callees and long-definition continuations supplement four
  seeds; the final result remains at most 10 chunks and 28,000 characters.
- Build holds snapshot/chunk structures in memory. This stage reduces repeated
  query work; it does not yet establish the 256 MiB import-limit memory envelope.
- Python definitions use the existing AST resolver. TS/TSX definitions use pinned
  tree-sitter grammar packages: functions, qualified class methods, top-level
  variables/schemas, classes, interfaces and type aliases. Parsed comments and
  strings cannot invent definitions. Other supported text remains searchable.
- TS declaration chunks retain immediately adjacent standalone comments,
  including exported declarations and class methods. Blank-line-separated
  comments or trailing comments on a previous statement are not associated.
  Comments remain untrusted source evidence, not instructions or verified facts.
- TS references resolve a single conservative relative-import hop, including
  named aliases and namespace imports. Package aliases, dynamic calls, ambiguous
  roots and re-exports are not inferred. No TypeScript is executed or compiled.
- Exact symbols from recent conversation anchor followups when the current
  question has no matching definition. A current matched definition takes
  precedence; explicit test/docs questions are not given a source-code bias.
- Requires SQLite FTS5, tree-sitter==0.25.2 and tree-sitter-typescript==0.23.2.
  Install the updated locked backend requirements before enabling this backend.
- Schema version 3 rebuilds prior caches. Development-corpus improvements need
  held-out evaluation before any general quality claim.

## Validation

Run `.venv/bin/python -m pytest -c backend/pytest.ini backend/tests` on Linux
(or the existing Windows venv equivalent). `test_retrieval_index.py` reuses the
legacy retrieval, complete-definition, schedule and package snapshot assertions
against the new backend, in addition to lifecycle and safety tests.

Report cold index build time separately from per-query retrieval. Query timing
must not include model calls; neither a fast query nor a fixture test proves a
sub-100 ms end-to-end answer. Compare recall, source-range coverage and context
size before enabling the backend for production. Synthetic scaling tests are
stress evidence, not real-project quality evidence.

## Concurrent deletion and availability

Cache builds and deletion acquire a nonblocking, per-session cross-process lock
in a separate SQLite file under the derived cache's `.locks` directory. These
lock files contain no source and are retained after deletion to avoid inode races.
The authoritative sessions database is **not** write-locked during index builds.
A deletion racing a build returns HTTP 409 promptly; retry after indexing finishes.
A query racing the same session's build uses legacy retrieval without publishing
a new index. Unrelated sessions and database writers remain available. Deletion
runs off the event loop. Authoritative existence checks happen after acquiring
the lifecycle lock, so a deleted session cannot be republished from stale memory.
