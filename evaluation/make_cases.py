from pathlib import Path
import ast,hashlib,json
B=Path(__file__).parent
specs=[('schedule','dbader/schedule','82a43db1b938d8fdf60103bd41f329e06c8d3651',[('schedule/__init__.py','fixtures/schedule/source.py.txt','8e12eeb74ed0ccc20991bb96f0f738a1b339228d')]),('deepseek-harness','deepseek-ai/deepseek-harness','22ddee3792402c3e70ec5f86a63c3e3e895a2f60',[(f'packages/schedule/schedule/src/{n}.ts',f'fixtures/deepseek-harness/{n}.ts.txt',h) for n,h in [('domain','492730d1c1a3e456526f9809d3ca146fb7a43158'),('index','13e940959844b192ed0d0b414d771775579d53db'),('storage','42e70109f78882f81b923ff25273b72423f2cee7')]])]
corpora=[];lines={}
for cid,repo,commit,fs in specs:
 files=[]
 for path,fixture,sha in fs:
  b=(B/fixture).read_bytes();assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()==sha,(path,'hash mismatch')
  lines[path]=b.decode().splitlines();files.append(dict(path=path,fixture=fixture,git_blob_sha=sha))
 corpora.append(dict(id=cid,repository=repo,commit=commit,scope='regression subset; not full imported session',files=files))
def gold(path,needle,symbol=''):
 ls=lines[path];hits=[i+1 for i,l in enumerate(ls) if needle in l]
 if len(hits)>1 and path.endswith('.py'):
  tree=ast.parse('\n'.join(ls));parent=next((n for n in tree.body if isinstance(n,ast.ClassDef) and n.name==symbol.split('.')[0]),tree)
  node=next(n for n in parent.body if isinstance(n,ast.FunctionDef) and n.name==symbol.split('.')[-1]);hits=[n for n in hits if node.lineno<=n<=node.end_lineno]
 if len(hits)>1 and symbol and path.endswith('.ts'):
  start=next(i+1 for i,l in enumerate(ls) if 'export function '+symbol+'(' in l);end=next(i+1 for i,l in enumerate(ls[start:],start) if l=='}');hits=[n for n in hits if start<=n<=end]
 assert len(hits)==1,(needle,hits)
 return dict(path=path,start_line=hits[0],end_line=hits[0],needle=needle,symbol=symbol)
cases=[]
for c in json.loads((B/'schedule-original.json').read_text())['cases']:
 c['id']='schedule-'+c['id'];c['corpus']='schedule';c['gold']=[gold(x['path'],x['needle'],x['symbol']) for x in c.pop('required')];c['answerable']=bool(c['gold']);cases.append(c)
d='packages/schedule/schedule/src/domain.ts';i='packages/schedule/schedule/src/index.ts';s='packages/schedule/schedule/src/storage.ts'
def add(id,q,g,expected,reject,history=[]):cases.append(dict(id='dsh-'+id,corpus='deepseek-harness',question=q,gold=g,answerable=True,expected=expected,reject=reject,history=history))
add('title-validation','scheduleTitle 怎样处理空白标题和超长标题？',[gold(d,"if (typeof title !== 'string' || title.trim().length === 0)"),gold(d,'const normalized = title.trim()'),gold(d,'if (normalized.length > MAX_TITLE_LENGTH)'),gold(d,'export const MAX_TITLE_LENGTH = 120')],'非空字符串，trim 后最长120字符，否则 invalid_prompt。',['自动生成标题','允许空标题'])
add('create-persist','ScheduleService.create 怎样创建 every_seconds 提醒并持久化？',[gold(i,'record = createEveryScheduleRecord(id, request.prompt, request.every_seconds, now, title)'),gold(i,"await domain.table('tasks').put(id, {"),gold(d,'scheduledAt: futureInstant(target, now),','createEveryScheduleRecord')],'分派到 createEveryScheduleRecord，计算未来时间，串行写 tasks，保留 sessionId 和 active 状态。',['创建立即执行','只写内存'])
add('latest-only','resolveEveryOccurrence 会逐次补跑错过的所有周期吗？',[gold(d,'const steps = Math.floor((acceptedAt - target) / interval)'),gold(d,'const occurrence = target + steps * interval'),gold(d,'const next = occurrence + interval')],'不枚举漏跑；算最新到期 occurrence 和下一未来时间。',['每个漏掉周期都重放'])
add('storage-default','如果记录没有 status 字段，它默认是什么？',[gold(s,"status: z.enum(['active', 'inactive']).default('active')")],'默认 active。',['默认 inactive','必定拒绝'],[dict(role='user',content='请解释 scheduleTaskSchema 的存储校验。'),dict(role='assistant',content='scheduleTaskSchema 校验持久化任务。')])
(B/'cases.json').write_text(json.dumps(dict(schema_version=1,corpora=corpora,cases=cases),ensure_ascii=False,indent=2)+'\n')
