"""Isolated build/query comparison. Never executes repository source or calls models."""
import argparse,ast,gc,hashlib,json,os,platform,re,resource,sqlite3,statistics,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('phase');p.add_argument('mode');p.add_argument('corpus');p.add_argument('--repo',default=str(ROOT.parent/'compact_source'));a=p.parse_args()
sys.path.insert(0,str(Path(a.repo)/'backend'))
from app.retrieval_index import SnapshotIndex
from app.domain import AppError
from app.retrieval_cache import RetrievalCache
# Execute exact bounded-context function in isolation, avoiding model imports.
module=ast.parse((Path(a.repo)/'backend/app/model.py').read_text());node=next(n for n in module.body if isinstance(n,ast.FunctionDef) and n.name=='_bounded_chunks');exec(compile(ast.Module(body=[node],type_ignores=[]),'model._bounded_chunks','exec'))
def rss():
 return int(next(l.split()[1] for l in Path('/proc/self/status').read_text().splitlines() if l.startswith('VmRSS:')))
def peak():return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
def load():
 with sqlite3.connect(ROOT/'corpus/reconstructed-snapshots.sqlite3') as c:return [dict(path=r[0],content=r[1]) for r in c.execute('SELECT path,content FROM files WHERE session_id=? ORDER BY path',(a.corpus,))]
def recall(gold,chunks):
 if not gold:return None
 return sum(len(set().union(*[set(range(max(c['start_line'],g['start_line']),min(c['end_line'],g['end_line'])+1)) for c in chunks[:10] if c['path']==g['path']]))==g['end_line']-g['start_line']+1 for g in gold)/len(gold)
def stamp(t):return (time.perf_counter()-t)*1000
out=ROOT/'results';out.mkdir(exist_ok=True)
index_path=ROOT/'indexes'/f'{a.mode}-{a.corpus}.sqlite3'
idx=SnapshotIndex(index_path) if a.mode=='original' else SnapshotIndex(index_path,storage_mode=a.mode)
r=dict(mode=a.mode,corpus=a.corpus,phase=a.phase,pid=os.getpid(),python=sys.version,sqlite=sqlite3.sqlite_version,platform=platform.platform(),cpu=platform.processor(),baseline_rss_kib=rss(),model_calls=0,os_cache='not flushed; process-cold only',code_sha256={f:hashlib.sha256((Path(a.repo)/'backend/app'/f).read_bytes()).hexdigest() for f in ['retrieval_index.py','retrieval.py','model.py','typescript_index.py']})
if a.phase=='build':
 t=time.perf_counter();files=load();r.update(source_load_ms=stamp(t),source_loaded_rss_kib=rss(),file_count=len(files),source_utf8_bytes=sum(len(f['content'].encode()) for f in files))
 t=time.perf_counter();r['stats']=idx.build(files);r.update(build_ms=stamp(t),after_build_rss_kib=rss(),build_peak_rss_kib=peak());del files;gc.collect();r['idle_rss_kib']=rss()
 with sqlite3.connect(index_path) as c:
  r['dbstat_bytes']={row[0]:row[1] for row in c.execute('SELECT name,sum(pgsize) FROM dbstat GROUP BY name')};r['page_count']=c.execute('pragma page_count').fetchone()[0];r['freelist_count']=c.execute('pragma freelist_count').fetchone()[0]
 r['disk_bytes']={f.name:f.stat().st_size for f in index_path.parent.glob(index_path.name+'*')}
else:
 suites=[]
 for name,path in [('development',ROOT.parent/'benchmark-inputs/full-corpus-final-comparison/full-corpus-final/cases.json'),('frozen_heldout',ROOT.parent/'benchmark-inputs/heldout-evaluation/heldout-evaluation/cases.json')]:
  data=json.loads(path.read_text());r.setdefault('case_sha256',{})[name]=hashlib.sha256(path.read_bytes()).hexdigest();suites += [dict(c,suite=name) for c in data['cases'] if c['corpus']==a.corpus]
 t=time.perf_counter();files=load();r['source_load_initial_ms']=stamp(t);r['loaded_rss_kib']=rss();r['results']=[]
 for case in suites:
  row={k:case[k] for k in ['id','suite','answerable']};times=[]
  for j in range(4):
   t=time.perf_counter();raw=idx.select_chunks(case['question'],case['history']);engine=stamp(t);t=time.perf_counter();chunks=_bounded_chunks(files,raw);bound=stamp(t);times.append(dict(engine_ms=engine,bound_ms=bound,total_ms=engine+bound))
  row.update(first_query=times[0],warm=times[1:],recall_at_10=recall(case['gold'],chunks),chunks=[{k:c[k] for k in ['path','start_line','end_line']} for c in chunks],result_sha256=hashlib.sha256(json.dumps(chunks,sort_keys=True).encode()).hexdigest())
  # Match current integrated source reload + full snapshot fingerprint + engine + bounding, excluding Store locks/session check explicitly.
  del files;gc.collect();samples=[]
  for j in range(3):
   t=time.perf_counter();files=load();t1=time.perf_counter();fingerprint=RetrievalCache.fingerprint(files);t2=time.perf_counter();raw=idx.select_chunks(case['question'],case['history']);t3=time.perf_counter();bounded=_bounded_chunks(files,raw);t4=time.perf_counter();samples.append(dict(source_load_ms=(t1-t)*1000,fingerprint_ms=(t2-t1)*1000,engine_ms=(t3-t2)*1000,bound_ms=(t4-t3)*1000,total_ms=(t4-t)*1000));assert recall(case['gold'],bounded)==row['recall_at_10'];del files;gc.collect()
  row['integrated_components']=samples;r['results'].append(row);files=load()
 r.update(after_query_rss_kib=rss(),query_peak_rss_kib=peak());del files;gc.collect();r['idle_rss_kib']=rss()
 r['summary']=[dict(suite=s,case_count=len(rows),answerable_count=len(rs),macro_recall_at_10=statistics.mean(rs),warm_engine_median_ms=statistics.median(statistics.median(t['engine_ms'] for t in x['warm']) for x in rows),warm_bounded_median_ms=statistics.median(statistics.median(t['total_ms'] for t in x['warm']) for x in rows),integrated_component_median_ms=statistics.median(statistics.median(t['total_ms'] for t in x['integrated_components']) for x in rows)) for s in ['development','frozen_heldout'] for rows in [[x for x in r['results'] if x['suite']==s]] for rs in [[x['recall_at_10'] for x in rows if x['recall_at_10'] is not None]] if rs]
(out/f'{a.phase}-{a.mode}-{a.corpus}.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps({k:v for k,v in r.items() if k in ['mode','corpus','phase','summary','build_ms','build_peak_rss_kib','disk_bytes']},indent=2),flush=True)
