# Recovered pinned-source evaluation

## Recovery status, 2026-11-03

The earlier cloud workspace disappeared. This is a **reconstruction**, not a byte-identical recovery of the lost evaluation scripts or raw measurements. All upstream fixtures were downloaded again at immutable commits and verified against their original Git blob SHAs. The same 10 questions and evidence units were reconstructed from retained task context and the original pinned schedule rubric. Some expected-answer wording and code formatting differ. Gold sources and ranges are validated before each run.

Fresh verification after reconstruction:
- 10 metric tests passed.
- A fresh actual legacy/index run completed using the reconstructed index and assistant baseline checkout `1251a7a1e581c4a8e2b9ab9666bf7b223a16531e`.
- `results/recovered-subset.json` contains current raw durations, source code hashes and input-manifest digests. Earlier lost JSON is **not** recreated from memory.
- Schedule: both Recall@10 1.0; warm median approximately 30.21 ms legacy / 2.49 ms index.
- DSH: both Recall@10 .9375; warm median approximately 10.33 ms legacy / 5.13 ms index.
- Both miss the `MAX_TITLE_LENGTH = 120` definition at domain.ts line 54 for the title-validation question.

## Run

Place this directory at `evaluation/` in the assistant checkout. From the checkout root, using a backend Python environment:

```sh
.venv/bin/python evaluation/benchmark.py --repo . --repeat 5 --output evaluation/results/local.json
python -m unittest discover -s evaluation -p 'test_benchmark.py' -v
```

`--modes legacy` needs no index module. Both modes include the existing `_bounded_chunks` final context validation. The index API is `SnapshotIndex(path).build(files)` and `.select_chunks(question, history)`. Fixtures are only read, never executed. No model is called.

## Inputs and scope

- schedule: dbader/schedule at `82a43db1b938d8fdf60103bd41f329e06c8d3651`, one complete source file, six questions (five answerable plus an evidence-insufficient case).
- deepseek-harness: deepseek-ai/deepseek-harness at `22ddee3792402c3e70ec5f86a63c3e3e895a2f60`, three complete TypeScript source files, four questions covering title validation, cross-file creation/persistence, missed recurrence handling and a conversational follow-up.
- Upstream MIT licenses are retained. `cases.json` records exact paths, lines, source needles and Git blob identities.
- This is NOT the original 12-file schedule session or 18,840-file DSH session. Historical 15.19 seconds in `docs/testing/2026-10-24-repository-import.md` is full-corpus local retrieval, not model latency. Never compare this subset timing against it to claim a speedup.

Replay actual saved sessions read-only:

```sh
.venv/bin/python evaluation/benchmark.py --repo . --session-db data/live/sessions.sqlite3 --session schedule=YOUR_ID --session deepseek-harness=c75d6d5cbbb1410f9aceccb290e7d310 --repeat 5 --output evaluation/results/session.json
```

The adapter checks repository/commit and required source hashes. It records actual file counts/bytes and full input manifest digest; session completeness is not assumed. The reconstructed adapter has a fresh smoke test recorded in recovery verification only if explicitly reported; no real saved session is present here.

## Definitions and controls

Recall@10 is the fraction of gold evidence units whose full line interval is covered by the union of the first ten chunks, with matching path. It is not merely any overlap. Report the macro-average over answerable cases, separately by corpus. No-answer cases are null, not a free perfect result. Same question/history/files and final context budget are used across modes.

Build time is separate. First-query time is recorded but is not a controlled cold-OS-cache experiment. Five subsequent repetitions give raw samples, median/min/max. Timings are hardware-dependent. This tiny suite is regression evidence, not a statistically powered study.

`score_review` computes cited-claim semantic accuracy only after every cited claim has a human Boolean `supported` label; line validity is separate. Empty/unreviewed answers receive null accuracy. Review records also include answer_correct and refusal_correct. Citation overlap or existing paths do not prove an answer's claims are supported.

## Not yet measured

Real agent mode, model answers, semantic citation accuracy, end-to-end latency, and full-corpus performance. Do not label scripted queries, mock loops or an oracle as the agent comparator. Once a real bounded agent exists, use the same input manifest, questions/histories, fixed model/prompt/sampling/context budget and capture final chunks, citations, tool calls/results, stop reason, rewrite/retrieval/generation/tool/total timings. Review atomic claims against expected/reject rubrics independently of retrieval scores.
