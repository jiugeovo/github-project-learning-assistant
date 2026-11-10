"""Reconstruct pinned imported-text corpus using the app's actual decoder. No source execution."""
import sys,subprocess,json,sqlite3,hashlib,time
from pathlib import Path
REPO=Path('/workspace/scratch/0e55a15ab4a9/github-project-learning-assistant')
sys.path.insert(0,str(REPO/'backend'))
from app.github import _entry,GitHubClient
from app.domain import AppError,MAX_FILE_BYTES,MAX_FILES,MAX_TOTAL_BYTES
specs=[('schedule','dbader/schedule','82a43db1b938d8fdf60103bd41f329e06c8d3651','/workspace/shared/schedule-full-benchmark'),('deepseek-harness','deepseek-ai/deepseek-harness','22ddee3792402c3e70ec5f86a63c3e3e895a2f60','/workspace/shared/dsh-full-benchmark')]
out=Path(__file__).parent;db=out/'reconstructed-snapshots.sqlite3'
if db.exists():raise SystemExit('Use a fresh destination, database already exists')
conn=sqlite3.connect(db);conn.execute('CREATE TABLE sessions (id TEXT PRIMARY KEY,repo TEXT)');conn.execute('CREATE TABLE files (session_id TEXT,path TEXT,content TEXT,PRIMARY KEY(session_id,path))')
manifest=[]
for cid,repo,commit,root in specs:
 started=time.perf_counter();raw=subprocess.check_output(['git','-C',root,'ls-tree','-rlz',commit]);entries=[];skipped=[];kept=[];total=0
 for record in raw.split(b'\0'):
  if not record:continue
  meta,path=record.split(b'\t',1);mode,kind,sha,size=meta.decode().split();path=path.decode();entry=_entry(dict(path=path,mode=mode,type=kind,sha=sha,size=0 if size=='-' else int(size)));entries.append(entry)
  if not entry['supported'] or entry['size']>MAX_FILE_BYTES:skipped.append(dict(path=path,reason=entry['reason']));continue
  # Read exact Git blob bytes, independent of checkout line-ending conversion.
  kept.append(entry)
 if len(kept)>MAX_FILES or sum(e['size'] for e in kept)>MAX_TOTAL_BYTES:raise RuntimeError('Corpus exceeds application limit')
 proc=subprocess.Popen(['git','-C',root,'cat-file','--batch'],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
 conn.execute('INSERT INTO sessions VALUES (?,?)',(cid,json.dumps(dict(full_name=repo,commit=commit))))
 blobs=[]
 for entry in kept:
  proc.stdin.write((entry['sha']+'\n').encode());proc.stdin.flush();header=proc.stdout.readline().decode().split();size=int(header[2]);payload=proc.stdout.read(size);assert proc.stdout.read(1)==b'\n';assert size==entry['size'];assert hashlib.sha1(b'blob '+str(size).encode()+b'\0'+payload).hexdigest()==entry['sha']
  try:f=GitHubClient._decode_file(entry,payload)
  except AppError as e:
   if e.code not in {'binary_file','invalid_encoding'}:raise
   skipped.append(dict(path=entry['path'],reason=e.code));continue
  conn.execute('INSERT INTO files VALUES (?,?,?)',(cid,f['path'],f['content']));total+=len(payload);blobs.append(dict(path=f['path'],git_blob_sha=f['sha'],bytes=len(payload)))
 proc.stdin.close();proc.wait();conn.commit()
 record=dict(corpus=cid,repository=repo,commit=commit,scope='all supported texts reconstructed from pinned Git tree using app import filters',tree_file_entries=len(entries),imported_files=len(blobs),bytes=total,skipped=skipped,blobs=blobs,import_seconds=time.perf_counter()-started)
 manifest.append(record);print(json.dumps({k:v for k,v in record.items() if k not in {'blobs','skipped'}}),flush=True)
conn.close();(out/'corpus-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
