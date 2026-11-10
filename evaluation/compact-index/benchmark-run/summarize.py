import hashlib,json,sqlite3,statistics,platform,sys
from pathlib import Path
R=Path(__file__).resolve().parent
modes=['original','contentless','compressed'];corpora=['schedule','deepseek-harness'];out={'methodology':{'build_trials':1,'warm_repeats_per_case':3,'integrated_repeats_per_case':3,'cold_process_repeats_per_representative_case':3,'os_cache_flushed':False,'integrated':'source reload + full fingerprint + engine + exact bounding; excludes Store session validation and lifecycle locks','model_calls':0,'quality':'first10 exact bounded chunks; source coverage recall only; answer/citation semantics and refusal unmeasured','heldout':'historically frozen 8 cases reused for regression, not newly independent test'},'build':[],'query':[],'output_equality':[]}
for cid in corpora:
 base=json.loads((R/'results'/f'query-original-{cid}.json').read_text());bmap={x['id']:x for x in base['results']}
 for mode in modes:
  b=json.loads((R/'results'/f'build-{mode}-{cid}.json').read_text());q=json.loads((R/'results'/f'query-{mode}-{cid}.json').read_text());out['build'].append({k:b[k] for k in ['mode','corpus','build_ms','build_peak_rss_kib','source_load_ms','source_loaded_rss_kib','after_build_rss_kib','idle_rss_kib','disk_bytes','dbstat_bytes','stats']});out['query'].append({k:q[k] for k in ['mode','corpus','baseline_rss_kib','loaded_rss_kib','after_query_rss_kib','query_peak_rss_kib','idle_rss_kib','summary']});out['output_equality'].append(dict(mode=mode,corpus=cid,cases=len(q['results']),identical=sum(x['result_sha256']==bmap[x['id']]['result_sha256'] for x in q['results']),mismatches=[x['id'] for x in q['results'] if x['result_sha256']!=bmap[x['id']]['result_sha256']]))
rows=[json.loads(l) for l in (R/'cold-probes.jsonl').read_text().splitlines()];out['cold_process']=[dict(mode=m,corpus=c,case_id=rr[0]['case_id'],engine_median_ms=statistics.median(r['engine_ms'] for r in rr),source_load_median_ms=statistics.median(r['source_load_ms'] for r in rr),peak_rss_max_kib=max(r['peak_rss_kib'] for r in rr),samples=rr) for m in modes for c in corpora for rr in [[r for r in rows if r['mode']==m and r['corpus']==c]]]
# Check every original Git blob and every annotated range against pinned full source.
man=json.loads((R/'corpus/corpus-manifest.json').read_text());valid=[]
with sqlite3.connect(R/'corpus/reconstructed-snapshots.sqlite3') as conn:
 for corpus in man:
  cid=corpus['corpus'];expected={x['path']:x['git_blob_sha'] for x in corpus['blobs']};actual={}
  for path,text in conn.execute('SELECT path,content FROM files WHERE session_id=?',(cid,)):
   b=text.encode();actual[path]=hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
  assert actual==expected,(cid,'manifest mismatch');valid.append(dict(corpus=cid,verified_blob_count=len(actual),commit=corpus['commit']))
 for f in [R.parent/'benchmark-inputs/full-corpus-final-comparison/full-corpus-final/cases.json',R.parent/'benchmark-inputs/heldout-evaluation/heldout-evaluation/cases.json']:
  suite=json.loads(f.read_text())
  for case in suite['cases']:
   for g in case['gold']:
    text=conn.execute('SELECT content FROM files WHERE session_id=? AND path=?',(case['corpus'],g['path'])).fetchone()[0];lines=text.splitlines();assert 1<=g['start_line']<=g['end_line']<=len(lines);assert g['needle'] in '\n'.join(lines[g['start_line']-1:g['end_line']])
out['corpus_validation']=valid
out['archive_sha256']={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (R.parent/'benchmark-inputs').glob('*.zip')}
(R/'summary.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps({k:out[k] for k in ['output_equality','corpus_validation']},indent=2))
