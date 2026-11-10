# Compact index experiment (2026-11-05)

This is an opt-in experiment. Production integration still constructs the baseline
schema-3 index. No deployment or application cache migration is included.

## Alternatives

- `SnapshotIndex(path, storage_mode='baseline')`: original FTS5 stored-content
  layout with JSON chunks/counts. Remains the default.
- `storage_mode='contentless'`: FTS5 `content=''`; retains full positional detail
  and document sizes so candidate BM25 continues to use identical inputs. Source
  snippets and token counts still live in the chunks table. Schema 4.
- `storage_mode='compressed'`: contentless FTS5 plus independently zlib-compressed
  (level 6) chunk JSON and token-count JSON BLOBs. Hydrates only selected candidates
  and related chunks. Schema 4.

Both alternatives keep tokenization, document frequency, symbol lookup, import
links, candidate limits, reranking, evidence ordering, and source ranges unchanged.
This is a design intent, not a universal proof of equivalent ranking: compare the
ordered outputs and frozen quality cases in the accompanying measurements.

Queries can reopen any supported index without remembering its build mode.
Rebuilds drop and recreate the full index transactionally. Contentless FTS update
or delete commands are intentionally not implemented because snapshots are
immutable. Do not infer incremental-update support from these experiments.

`retrieval_index_baseline.py` preserves the original source for comparison. The
storage changes do not reduce the source corpus, symbol table, or link graph.
Peak build RAM can remain high: the builder still retains chunks, definitions,
rows, and token strings. On-disk savings are not a claim of equal RAM savings.

## Focused validation

203 tests passed: all inherited Python retrieval/index lifecycle tests and TS/TSX
index tests parametrized across three storage modes, plus exact mode equivalence,
empty/punctuation queries, Unicode, reopen, schema transitions, and content storage
checks. Command (with dependencies on PYTHONPATH):

    cd backend
    python3 -m pytest tests/test_retrieval_index.py tests/test_typescript_index.py tests/test_compact_index.py -q

The complete application test suite is separate from these focused tests.
