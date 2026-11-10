# Reproduce

Extract this archive under a new working directory. Restore `full-corpus-evaluation.zip` (Library libfile_1cef6968efb08191a805d91d5c66f8f5, SHA256 recorded in summary.json), then extract its nested `pinned-full-snapshots.zip` into `benchmark-run/corpus/`. Obtain the accompanying compact-index source archive and place its repository root at `compact_source/`. The report archive includes exact original baseline code and both evaluation case files at the relative paths expected by the harness.

Install tree-sitter==0.25.2 and tree-sitter-typescript==0.23.2 in a Python3.12 environment. No models are needed. Start with no index files in benchmark-run/indexes. From the extraction root:

```
for mode in original contentless compressed; do
  for corpus in schedule deepseek-harness; do
    extra=""
    if [ "$mode" = original ]; then extra="--repo $PWD/benchmark-run/baseline"; fi
    python3 benchmark-run/harness.py build "$mode" "$corpus" $extra
    python3 benchmark-run/harness.py query "$mode" "$corpus" $extra
  done
done
for rep in 1 2 3; do
  for mode in original contentless compressed; do
    for corpus in schedule deepseek-harness; do
      python3 benchmark-run/cold_probe.py "$mode" "$corpus"
    done
  done
done > benchmark-run/cold-probes.jsonl
python3 benchmark-run/summarize.py
python3 benchmark-run/report.py
```

Place original downloaded input archives in benchmark-inputs if you also want summarize.py to record their checksums. They are already recorded for this run. Full manifest verification requires corpus-manifest.json from the nested corpus archive.

Single trials and uncontrolled OS page cache mean timings will vary. Existing indexes should not be reused for a fresh-build timing run, since old SQLite free pages may change results.
