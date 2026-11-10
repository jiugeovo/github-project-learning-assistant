# Frozen held-out cross-file corroboration evaluation

## Result

Eight new questions were frozen before the first retrieval run: three answerable questions plus one runtime-information-unanswerable question per repository. No retrieval/code tuning followed this run. All code and question hashes were verified unchanged afterward.

| Corpus | Answerable questions | Legacy Recall@10 | Index Recall@10 | Legacy engine median | Index engine median |
|---|---:|---:|---:|---:|---:|
| schedule,30files |3|.7778|.7778|130.03ms|7.13ms|
| deepseek-harness,18,840files |3|.8333|.8333|17,028.43ms|53.01ms|

Both modes retrieved all primary gold evidence for four of six answerable questions. Indexing sped retrieval but showed **no primary recall gain on these new questions**. Same recall does not mean identical returned evidence.

These timings cover the retrieval engine plus final bounded-context validation, not Store source loading/fingerprinting, HTTP, query rewriting or model answering. Build time was separate: DSH53.28seconds. Raw first-call and three warm measurements are retained. The earlier integrated Store benchmark cannot be substituted as a measurement on these new questions.

## Remaining misses

- schedule exception handling: both retrieved Job.run, but missed docs/exception-handling.rst lines4–7 and16–23. The source-only answer is insufficient for the explicit request to corroborate with the document and show the wrapping alternative.
- DSH todo duplicate: legacy retrieved the rejecting test but missed toTodoList implementation lines85–90. Index retrieved implementation but missed test lines194–200. Both score.5 for different reasons.

Full returned paths/ranges and missing evidence appear in misses.json. These failures were not used to tune code afterward.

## Predeclared wider-context sensitivity check

A separate source-only annotation review, performed without viewing retrieval output, confirmed all original expected answers, paths, lines and10gold-source blob identities. It identified two useful context extensions: include seen initialization/update in todo's algorithm, and include Duration's explanatory sign-policy comment immediately above decompose. These wider spans were registered in annotation-review.json before result inspection; the original primary gold was not changed.

With those wider spans, DSH legacy remains.8333; index falls to.7222 because its Duration method chunk omits the adjacent policy comment. The todo extension changes neither score. This exposes sensitivity to tight TypeScript chunk boundaries; report it alongside the primary score rather than hiding it. See secondary-coverage.json.

## No-answer cases

Two questions ask for actual runtime information absent from static source: yesterday's failures on the user's machine, and current unfinished todos in the user's deployed session. They correctly require logs/session state. Their retrieval recall is null and they are excluded from recall averages. **Actual model abstention is not tested**; returning chunks does not establish an incorrect answer. No paid or free model calls were made. Semantic answer correctness, citation accuracy and real bounded-agent behavior remain not run.

## Independence and limitations

This is question-level holdout, not an externally adjudicated or repository-disjoint test set. No question duplicates the ten tuned development questions. DSH uses different timeout/duration/todo modules; schedule necessarily shares its core module and some functions but asks new behaviors with new docs/tests. Exact novelty audit is saved.

The six answerable questions explicitly request cross-file corroboration with tests/docs. They are not six intrinsically multi-hop problems: much of each behavior is visible in its implementation alone. Each has gold evidence in at least two files. Three questions per repository are too few for broad quality or statistical claims. The same assistant authored the questions after development, though source annotations received an additional independent review pass without results. Once these results are used to tune, the set becomes development data and a fresh holdout is needed.

## Reproduce

Pinned corpus identities and full input-manifest digests are in results.json. DSH uses the complete reconstructed supported-text corpus of18,840files/121,527,041bytes; schedule uses30files/166,281bytes. Source blobs were verified against immutable Git identities. Original saved sessions were unavailable; reconstructed source DB is retained in the separate full-corpus-evaluation.zip artifact, nested pinned-full-snapshots.zip.

Place this directory at evaluation/heldout/ in the assistant checkout, then use its backend environment:

```sh
.venv/bin/python evaluation/benchmark.py --repo . \
 --cases evaluation/heldout/cases.json \
 --session-db /path/to/reconstructed-snapshots.sqlite3 \
 --session schedule=schedule --session deepseek-harness=deepseek-harness \
 --repeat 3 --output evaluation/heldout/results-rerun.json
```

Use the frozen source snapshots under executed-code/ and the matching project dependencies when reproducing exact behavior. Fixtures under sources/ provide gold support only; do not benchmark them as though they were the whole repository. Do not regenerate or change cases after observing results. freeze-before-run.json contains the pre-run case/code hashes. Upstream MIT licenses are included.
