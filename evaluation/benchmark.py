"""Offline pinned-source retrieval comparison. No model calls or source execution."""
import argparse,hashlib,json,platform,sqlite3,statistics,sys,tempfile,time
from pathlib import Path
HERE=Path(__file__).resolve().parent

def blob_sha(content):
 b=content.encode();return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()

def load_suite(path=HERE/'cases.json'):
 suite=json.loads(path.read_text(encoding='utf-8'));corpora={}
 for spec in suite['corpora']:
  files=[]
  for f in spec['files']:
   content=(path.parent/f['fixture']).read_bytes().decode()
   if blob_sha(content)!=f['git_blob_sha']:raise ValueError('Fixture hash mismatch: '+f['path'])
   files.append(dict(path=f['path'],content=content))
  corpora[spec['id']]=files
 ids=set()
 for case in suite['cases']:
  if case['id'] in ids:raise ValueError('Duplicate case')
  ids.add(case['id'])
  if case['answerable']!=bool(case['gold']):raise ValueError('Invalid answerability')
  fs={f['path']:f['content'].splitlines() for f in corpora[case['corpus']]}
  for g in case['gold']:
   lines=fs[g['path']]
   if not 1<=g['start_line']<=g['end_line']<=len(lines):raise ValueError('Gold range invalid')
   if g['needle'] not in '\n'.join(lines[g['start_line']-1:g['end_line']]):raise ValueError('Gold needle invalid')
 return suite,corpora

def recall_at_10(gold,chunks):
 if not gold:return None
 hits=0
 for g in gold:
  covered=set()
  for c in chunks[:10]:
   if c['path']==g['path']:covered.update(range(max(c['start_line'],g['start_line']),min(c['end_line'],g['end_line'])+1))
  hits+=len(covered)==g['end_line']-g['start_line']+1
 return hits/len(gold)

def citation_valid(c,files):
 fs={f['path']:f['content'].splitlines() for f in files}
 return c.get('path') in fs and type(c.get('start_line')) is int and type(c.get('end_line')) is int and 1<=c['start_line']<=c['end_line']<=len(fs[c['path']])

def score_review(review,files):
 claims=review.get('claims',[]);cs=[c for claim in claims for c in claim.get('citations',[])];labels=[c.get('supported') for c in claims if c.get('citations')]
 return dict(citation_validity=sum(citation_valid(c,files) for c in cs)/len(cs) if cs else None,citation_accuracy=sum(labels)/len(labels) if labels and all(type(x) is bool for x in labels) else None,cited_claims=len(labels),reviewed_cited_claims=sum(type(x) is bool for x in labels),answer_correct=review.get('answer_correct'),refusal_correct=review.get('refusal_correct'))

def load_sessions(suite,corpora,db,mappings):
 specs={c['id']:c for c in suite['corpora']}
 with sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True) as conn:
  for mapping in mappings:
   cid,sid=mapping.split('=',1);spec=specs[cid]
   row=conn.execute('SELECT repo FROM sessions WHERE id=?',(sid,)).fetchone()
   if row is None:raise ValueError('Session missing')
   meta=json.loads(row[0])
   if meta['full_name']!=spec['repository'] or meta['commit']!=spec['commit']:raise ValueError('Session repository/commit mismatch')
   files=[dict(path=r[0],content=r[1]) for r in conn.execute('SELECT path,content FROM files WHERE session_id=? ORDER BY path',(sid,))]
   by_path={f['path']:f['content'] for f in files}
   for f in spec['files']:
    if f['path'] not in by_path or blob_sha(by_path[f['path']])!=f['git_blob_sha']:raise ValueError('Required source missing/changed')
   corpora[cid]=files;spec['scope']='Saved session '+sid+'; completeness not assumed'

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repo',required=True,type=Path);p.add_argument('--cases',type=Path,default=HERE/'cases.json');p.add_argument('--modes',nargs='+',choices=['legacy','index'],default=['legacy','index']);p.add_argument('--repeat',type=int,default=5);p.add_argument('--output',required=True,type=Path);p.add_argument('--session-db',type=Path);p.add_argument('--session',action='append',default=[]);args=p.parse_args()
 if args.repeat<1:p.error('repeat must be positive')
 if bool(args.session_db)!=bool(args.session):p.error('Supply both session-db and session mappings')
 suite,corpora=load_suite(args.cases)
 if args.session_db:load_sessions(suite,corpora,args.session_db,args.session)
 sys.path.insert(0,str(args.repo.resolve()/'backend'))
 from app.retrieval import select_chunks
 from app.model import _bounded_chunks
 report=dict(schema_version=1,python=platform.python_version(),platform=platform.platform(),scope='retrieval only; per-corpus imported subset',model_calls=0,repeat=args.repeat,corpora=suite['corpora'],inputs={},code_sha256={},build=[],results=[],agent=dict(status='not_run',reason='Real agent and model execution not provided'),semantic_citation_accuracy=None,end_to_end_latency_ms=None)
 for name in ['retrieval.py','model.py','python_graph.py']+(['retrieval_index.py'] if 'index' in args.modes else []):report['code_sha256'][name]=hashlib.sha256((args.repo/'backend/app'/name).read_bytes()).hexdigest()
 for cid,files in corpora.items():report['inputs'][cid]=dict(file_count=len(files),utf8_bytes=sum(len(f['content'].encode()) for f in files),manifest_sha256=hashlib.sha256(json.dumps([(f['path'],blob_sha(f['content'])) for f in files],ensure_ascii=False).encode()).hexdigest())
 with tempfile.TemporaryDirectory(prefix='retrieval-eval-') as tmp:
  indexes={}
  if 'index' in args.modes:
   from app.retrieval_index import SnapshotIndex
   for cid,files in corpora.items():
    idx=SnapshotIndex(Path(tmp)/(cid+'.sqlite3'));start=time.perf_counter_ns();stats=idx.build(files);report['build'].append(dict(corpus=cid,latency_ms=(time.perf_counter_ns()-start)/1e6,stats=stats));indexes[cid]=idx
  for case in suite['cases']:
   files=corpora[case['corpus']]
   for mode in args.modes:
    def retrieve():
     raw=select_chunks(files,case['question'],case['history']) if mode=='legacy' else indexes[case['corpus']].select_chunks(case['question'],case['history'])
     return _bounded_chunks(files,raw)
    start=time.perf_counter_ns();chunks=retrieve();first_ms=(time.perf_counter_ns()-start)/1e6;durations=[]
    for _ in range(args.repeat):
     start=time.perf_counter_ns();chunks=retrieve();durations.append((time.perf_counter_ns()-start)/1e6)
    report['results'].append(dict(id=case['id'],corpus=case['corpus'],mode=mode,question=case['question'],first_query_ms=first_ms,warm_ms=durations,warm_median_ms=statistics.median(durations),warm_min_ms=min(durations),warm_max_ms=max(durations),recall_at_10=recall_at_10(case['gold'],chunks),answerable=case['answerable'],chunks=[{k:c[k] for k in ('path','start_line','end_line')} for c in chunks],answer_review='not_run'))
 report['summary']=[]
 for mode in args.modes:
  for cid in corpora:
   rows=[r for r in report['results'] if r['mode']==mode and r['corpus']==cid];rs=[r['recall_at_10'] for r in rows if r['recall_at_10'] is not None];report['summary'].append(dict(mode=mode,corpus=cid,answerable_cases=len(rs),macro_recall_at_10=statistics.mean(rs) if rs else None,median_warm_query_ms=statistics.median(r['warm_median_ms'] for r in rows)))
 args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str)+'\n',encoding='utf-8');print(json.dumps(report['summary'],indent=2))
if __name__=='__main__':main()
