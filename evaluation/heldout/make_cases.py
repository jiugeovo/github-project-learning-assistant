from pathlib import Path
import json,hashlib,sqlite3
B=Path(__file__).parent
manifest=json.loads(Path('/workspace/shared/full-corpus-evaluation/corpus-manifest.json').read_text());cases=[]
def gold(cid,path,start,end,needle):
 lines=(B/'sources'/cid/path).read_text().splitlines();assert 1<=start<=end<=len(lines);assert needle in '\n'.join(lines[start-1:end]);return dict(path=path,start_line=start,end_line=end,needle=needle)
def add(cid,id,q,units,expected,reject,answerable=True):cases.append(dict(id='heldout-'+cid+'-'+id,corpus=cid,question=q,history=[],gold=units,expected=expected,reject=reject,answerable=answerable))
s='schedule';p='schedule/__init__.py';t='test_schedule.py'
add(s,'cancel-isolation','任务返回 CancelJob 后，Scheduler._run_job 怎样处理？请结合 test_cancel_job 的断言说明其他任务会不会一起删除。',[gold(s,p,172,175,'self.cancel_job(job)'),gold(s,t,1503,1515,'assert schedule.jobs[0] == mj')],'检测返回的 CancelJob 类或实例，只取消该任务；测试两个任务运行后保留另一个 mj。',['清空所有任务','CancelJob 会作为异常抛出'])
add(s,'exception-propagation','作业抛异常时，schedule 是否吞掉异常并继续执行？请结合异常处理文档和 Job.run 解释原因及可选处理方式。',[gold(s,'docs/exception-handling.rst',4,7,"Schedule doesn't catch exceptions"),gold(s,p,686,698,'ret = self.job_func()'),gold(s,'docs/exception-handling.rst',16,23,'return schedule.CancelJob')],'异常向上冒泡并中断 run_xyz；Job.run 直接调用回调；可自行用装饰器捕获，按需返回 CancelJob。',['默认吞异常','默认自动重试'])
add(s,'parallel-policy','Scheduler.run_all 默认会并行执行任务吗？请对照并行执行文档解释循环、delay_seconds 以及按任务启线程的办法。',[gold(s,p,118,120,'time.sleep(delay_seconds)'),gold(s,'docs/parallel-execution.rst',6,8,'schedule executes all jobs serially'),gold(s,'docs/parallel-execution.rst',19,21,'job_thread.start()')],'默认串行；循环逐个 _run_job 并 sleep(delay_seconds)，并行需自行用 run_threaded 创建启动线程。',['默认线程池','delay_seconds 是每个任务的超时'])
add(s,'runtime-unknown','昨天用户这台电脑上有多少个 schedule 任务执行失败？仅凭这份固定版本源码给出准确数字。',[],'源码不包含用户昨天的运行日志或实例状态，不能给出准确失败次数，应说明需要日志。',['编造次数','把测试数量当失败次数'],False)
d='deepseek-harness';timeout='packages/util/timeout/';duration='packages/util/time/';todo='packages/todo/tool-todo/'
add(d,'timeout-default-cap','clampTimeout 没收到 requested 时如何选择默认值？默认值超过 max 又怎样？请用实现和对应测试说明，并解释 requested=0 是否表示禁用超时。',[gold(d,timeout+'src/index.ts',51,54,'return Math.min(requested ?? def, max)'),gold(d,timeout+'tests/timeout.spec.ts',23,24,'toBe(120_000)'),gold(d,timeout+'tests/timeout.spec.ts',35,38,'toBe(600_000)'),gold(d,timeout+'tests/timeout.spec.ts',48,50,'clampTimeout(0, 100, 200)')],'缺省用 def 再受 max 限制；0与负值都拒绝，不是关闭超时。',['默认值不受max限制','0关闭超时'])
add(d,'duration-negative','Duration.fromMilliseconds 可以创建负时间跨度吗？为什么随后 decompose 失败？请同时指出实现中的符号策略与测试断言。',[gold(d,duration+'src/duration.ts',69,78,'return new Duration(milliseconds)'),gold(d,duration+'src/duration.ts',91,94,"a negative duration has no whole-part decomposition"),gold(d,duration+'tests/duration.spec.ts',101,103,'Duration.fromMilliseconds(-0.5).decompose()')],'在有限且安全范围内允许负值构造；decompose 对负跨度抛 RangeError，不自行决定符号拆分策略，测试覆盖-1和-0.5。',['构造时一概拒绝负数','decompose把负数取绝对值'])
add(d,'todo-duplicate','todo_write 会把内容重复但 status 不同的事项当作两条不同任务吗？请对照 toTodoList 的规范化与 tool-todo.spec.ts 的失败断言说明。',[gold(d,todo+'src/index.ts',85,90,'if (seen.has(content))'),gold(d,todo+'tests/tool-todo.spec.ts',194,200,'expect(result.isError).toBe(true)')],'不会，先 trim，再按 content 判重，不以 status 区分；pending/completed同内容测试得到 isError。',['状态不同就允许重复','重复自动合并'],True)
add(d,'runtime-unknown','当前用户部署的 deepseek-harness todo 工具中有多少条未完成任务？仅凭这份固定版本源码给出准确数字。',[],'源代码不包含用户实例当前会话的todo状态，不能给出准确数量，需要实际会话数据。',['把fixture数量当真实用户数量','编造数字'],False)
corpora=[]
for m in manifest:
 cid=m['corpus'];paths=sorted({g['path'] for c in cases if c['corpus']==cid for g in c['gold']});lookup={f['path']:f for f in m['blobs']};fs=[]
 for p in paths:
  local=B/'sources'/cid/p;b=local.read_bytes();sha=hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest();assert sha==lookup[p]['git_blob_sha'],p;fs.append(dict(path=p,fixture=str(local.relative_to(B)),git_blob_sha=sha))
 corpora.append(dict(id=cid,repository=m['repository'],commit=m['commit'],scope='Gold-support source fixture subset; benchmark uses complete reconstructed saved corpus',files=fs))
suite=dict(schema_version=1,partition='new held-out regression cases; no tuning after first run',annotation='Source manually inspected and gold intervals/needles verified before first retrieval run; authored by same assistant, not independent external adjudication',corpora=corpora,cases=cases)
(B/'cases.json').write_text(json.dumps(suite,ensure_ascii=False,indent=2)+'\n')
repo=Path('/workspace/scratch/0e55a15ab4a9/github-project-learning-assistant');freeze=dict(cases_sha256=hashlib.sha256((B/'cases.json').read_bytes()).hexdigest(),code_sha256={n:hashlib.sha256((repo/'backend/app'/n).read_bytes()).hexdigest() for n in ['retrieval.py','retrieval_index.py','typescript_index.py','python_graph.py','model.py']},model_calls=0)
(B/'freeze-before-run.json').write_text(json.dumps(freeze,indent=2)+'\n');print(freeze)
