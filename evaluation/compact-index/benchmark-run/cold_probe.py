import ast,json,resource,sys,time,re,sqlite3,os
from pathlib import Path
root=Path(__file__).resolve().parent
mode,cid=sys.argv[1:];repo=root/'baseline' if mode=='original' else root.parent/'compact_source';sys.path.insert(0,str(repo/'backend'))
from app.retrieval_index import SnapshotIndex
from app.domain import AppError
node=next(n for n in ast.parse((repo/'backend/app/model.py').read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='_bounded_chunks');exec(compile(ast.Module(body=[node],type_ignores=[]),'bounded','exec'))
cases=json.loads((root.parent/'benchmark-inputs/full-corpus-final-comparison/full-corpus-final/cases.json').read_text())['cases'];case=next(c for c in cases if c['corpus']==cid and c['answerable'])
def rss():return int(next(l.split()[1] for l in Path('/proc/self/status').read_text().splitlines() if l.startswith('VmRSS:')))
r=dict(mode=mode,corpus=cid,case_id=case['id'],pid=os.getpid(),initial_rss_kib=rss(),os_cache_flushed=False)
t=time.perf_counter()
with sqlite3.connect(root/'corpus/reconstructed-snapshots.sqlite3') as c:files=[dict(path=r[0],content=r[1]) for r in c.execute('SELECT path,content FROM files WHERE session_id=? ORDER BY path',(cid,))]
r['source_load_ms']=(time.perf_counter()-t)*1000;r['loaded_rss_kib']=rss();idx=SnapshotIndex(root/'indexes'/f'{mode}-{cid}.sqlite3');t=time.perf_counter();raw=idx.select_chunks(case['question'],case['history']);t1=time.perf_counter();chunks=_bounded_chunks(files,raw);t2=time.perf_counter();r.update(engine_ms=(t1-t)*1000,bound_ms=(t2-t1)*1000,query_rss_kib=rss(),peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss);print(json.dumps(r))
