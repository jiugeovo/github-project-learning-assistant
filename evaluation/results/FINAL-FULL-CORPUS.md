# Final full-corpus development evaluation

## What was actually tested

Unchanged ten-question regression set, unchanged pinned source corpora, three warm repeats. Nine answerable questions are scored; one evidence-insufficient question has null recall and still needs a real-model abstention check. No model calls were made, so neither agent behavior nor semantic answer/citation quality was evaluated.

The original full-corpus baseline is retained. This is explicitly a **development set**: fixes were designed after observing its failures. Perfect recall here is not held-out generalization evidence.

## Results

| Full supported corpus | Legacy engine | Initial index engine | Final index engine | Final integrated Store | Legacy Recall@10 | Initial index Recall@10 | Final Recall@10 |
|---|---:|---:|---:|---:|---:|---:|---:|
| schedule, 30 files | 130.03 ms | 6.99 ms | 8.53 ms | 9.21 ms | .80 | .80 | 1.00 |
| deepseek-harness, 18,840 files | 16,408.73 ms | 37.12 ms | 34.93 ms | 308.61 ms | .25 | .25 | 1.00 |

Engine timing includes final context bounds but excludes database source loading/cache fingerprinting. Integrated Store timing includes source loading, session/cache locks, fingerprint/check/query and final context bounds. It does NOT include HTTP dispatch, concurrency contention, model query rewriting, planning or generation. The legacy integrated path was not separately benchmarked, so these numbers do not establish a matched end-to-end speedup.

Final DSH integrated phase medians: source load113.18ms; Store retrieval185.78ms. Each question has three raw warm samples plus first-call timing in integrated-results.json. Its engine samples use the same index/source/context budget. Independent phase medians need not sum exactly.

Final full Store import plus index took60.14seconds (with concurrent lock probes). DSH schema-v2 index:153,600chunks,50,236symbols,582,729,728bytes(about556MiB), roughly4.80 times raw source bytes. Faster questions cost import time and cache storage.

## Main database availability during the real-sized build

The final Store/cache lifecycle uses separate per-session lock databases instead of holding the main sessions database write lock during index construction. A concurrent probe attempted BEGIN IMMEDIATE then rolled back every100ms with a0.2second timeout throughout the full DSH import/index. Of442 attempts, one was busy during initial source insertion; none after the first second during the long index build. Maximum observed probe duration245.12ms includes that initial timeout. These are lock-acquisition probes, not full HTTP concurrency/load tests. Raw probes are preserved in integrated-results.json.

## What changed and what remains

The final rerun includes parameter/local destructuring shadow protection and the per-session lock lifecycle changes. Earlier pre-fix runs remain included for provenance.

Generic TypeScript definition boundaries and symbol/reference indexing repaired source-definition misses; exact recent-symbol carry-forward repaired both conversational follow-ups. Intermediate v2 reached DSH .75; final ambiguity handling reached1.0 without changing gold, questions or source. All stages are included rather than replacing the unfavorable baseline.

The same code must next be evaluated on additional held-out questions, with semantic claim/citation review and actual bounded-agent runs after model-call authorization. Retrieval recall alone cannot prove an answer is correct, a citation supports its claim, or an agent improves outcomes.

## Reproduction and provenance

This package includes exact executed source snapshots and SHA256s, unchanged cases.json, platform/parser versions, the final integrated benchmark script and all result stages. cases.json SHA256 is f5f9174f0bdca1d9729db7aee738e4a6e4ed177907789106007f008ee468e458 across all three stages.

Source corpora: schedule@82a43db1b938d8fdf60103bd41f329e06c8d3651 and deepseek-harness@22ddee3792402c3e70ec5f86a63c3e3e895a2f60. Full source DB and per-file Git blob manifest are preserved in the separate full-corpus-evaluation.zip artifact, nested pinned-full-snapshots.zip. The original application DB was unavailable; these are verified reconstructed Git snapshots. DSH counts/skip breakdown match the historical import exactly; the original session was not available for byte comparison.

To run integrated_benchmark.py, set R to the assistant checkout and place reconstructed-snapshots.sqlite3 and corpus-manifest.json beside the script. It creates a fresh temporary production-schema Store, imports/indexes both corpora, measures the real Store path and standalone queries on that same index, and deletes the temporary Store on completion. Never point it at a production data directory. The saved reconstructed DB is read-only and has a minimal evaluation schema, not a drop-in application database.
