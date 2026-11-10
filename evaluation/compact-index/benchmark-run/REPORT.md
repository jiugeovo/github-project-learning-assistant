# 阅码 compact-index experiment

## Scope and interpretation

Offline retrieval-only experiment on the exact pinned full corpora: schedule 30 files / 166,281 UTF-8 bytes; deepseek-harness 18,840 files / 121,527,041 UTF-8 bytes. No repository source was executed. No model, network inference, or paid calls were made. All source blobs and annotated gold ranges were verified against the saved manifest.

Original schema3 code hashes match the prior benchmark exactly. Alternatives change only storage: A removes duplicate FTS5 content; B additionally zlib-compresses chunk JSON and token-count JSON. Candidate generation, reranking, graph expansion, and exact 10-chunk / 28,000-character context bounding remain the same.

## Full-corpus results (deepseek-harness)

| Mode | Index MiB | Build seconds | Build peak RSS MiB | Query peak RSS MiB | Dev engine ms | Frozen-case engine ms | Dev integrated components ms | Frozen integrated components ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| original | 550.15 | 58.46 | 1137.39 | 214.20 | 30.97 | 51.97 | 286.15 | 326.08 |
| contentless | 410.16 | 51.25 | 1137.45 | 213.91 | 28.00 | 58.64 | 274.80 | 293.30 |
| compressed | 239.70 | 64.28 | 876.17 | 213.54 | 39.64 | 54.39 | 317.66 | 318.78 |

“Integrated components” means source reload + complete fingerprint + retrieval + exact context bounding. It deliberately excludes Store lifecycle locks and session validation, so it is not a full HTTP or agent latency measurement. Exact component samples are in results/*.json.

## Quality

| Corpus | Development recall@10 | Previously frozen recall@10 | Equal ordered bounded outputs |
|---|---:|---:|---|
| schedule | 1.000000 (5 answerable) | 0.777778 (3 answerable) | original 10/10; contentless 10/10; compressed 10/10 |
| deepseek-harness | 1.000000 (4 answerable) | 0.833333 (3 answerable) | original 8/8; contentless 8/8; compressed 8/8 |

The 10 development and 8 historically frozen cases are reused regression data, not a new independent test set. Three cases have no gold answer and are excluded from recall. No-answer/refusal correctness, semantic citation accuracy, real answer quality, and end-to-end model latency are unmeasured. Bounded-context validation confirms ranges exist; it does not prove answers are correct.

## Cold-process versus warm queries

Each mode/corpus was built in its own new subprocess and queried in another new subprocess. Warm metrics use three repeats per case. Additional cold-process probes use three fresh subprocesses per fixed representative case. OS page cache was not flushed or controlled; none of these numbers is labeled true cold-disk latency.

| Mode | Corpus | Representative case | Cold-process engine median ms | Cold-process source load median ms |
|---|---|---|---:|---:|
| original | schedule | schedule-entry-periodic | 7.25 | 0.46 |
| original | deepseek-harness | dsh-title-validation | 18.34 | 151.00 |
| contentless | schedule | schedule-entry-periodic | 8.36 | 0.43 |
| contentless | deepseek-harness | dsh-title-validation | 19.29 | 157.56 |
| compressed | schedule | schedule-entry-periodic | 8.64 | 0.40 |
| compressed | deepseek-harness | dsh-title-validation | 18.85 | 150.55 |

## Memory and disk meaning

Linux resource.getrusage(RUSAGE_SELF).ru_maxrss is reported in KiB. /proc/self/status VmRSS is sampled before load, after load/build/query, and after deleting source references plus gc.collect(). Query and build peaks come from different subprocesses. Residual allocator memory after gc is still process RSS and is not represented as live source bytes.

SQLite index bytes are on-disk capacity, not RAM. The OS can retain file pages outside process RSS; this experiment neither attributes nor flushes that global cache. SQLite reads use the normal per-connection cache. Source-loading memory remains in every tested query design.

dbstat reports per-table/index pages including FTS shadow tables; sidecar files are separately enumerated. The original deepseek FTS search_content table alone occupies 146,788,352 bytes and is absent from both contentless variants. The authoritative corpus database (134,455,296 bytes) is common to all variants and excluded from index-only sizes.

## Reproduction and limitations

Run with Python 3.12.14 and pinned tree-sitter 0.25.2, tree-sitter-typescript 0.23.2. Exact interpreter/SQLite/platform/source hashes are recorded per result. For each mode original/contentless/compressed and each corpus, run harness.py build then harness.py query in fresh processes. original uses the included baseline/backend directory via --repo; alternatives use the provided compact source. Then run cold_probe.py in three fresh processes per mode/corpus, redirect its JSON lines to cold-probes.jsonl, and run summarize.py and report.py.

One build trial per mode/corpus and short query repetitions are directional microbenchmarks, not confidence intervals. Fixed-order runs and uncontrolled OS cache can bias small timing differences. CPU/storage host details beyond the reported environment were not controlled. No architecture changes such as streaming construction, source-on-demand, or separate workers were implemented in these two storage-only alternatives.

Raw measurements, corpus/archive hashes, exact-output comparisons, and manifest-validation counts are in summary.json and results/.

## Regression tests

Implementation worker ran the full backend suite: 421 passed in 16.31 seconds. The raw test log is included as compact-full-test-results.txt.
