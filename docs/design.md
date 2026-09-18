# 系统设计与开发契约

2026-09-14 · 对应 R1–R7

## 模块和数据流

React / TypeScript / Vite → FastAPI → SQLite。GitHub 模块只读公开仓库；LangChain 模块完成检索、提示词、模型调用及引用绑定。
输入 URL → 预览任务 → 固定 commit 与目录 → 调整文件 → 创建会话读取文件 → 生成建议 → 连续问答 → 保存/恢复/导出。
单进程后台任务，状态入库；启动将未完成任务标记 interrupted；一个会话同时执行一个修改任务；失败可手动重试。

## HTTP 接口

前缀 /api，JSON 使用 snake_case；错误为 {error:{code,message}}，不返回上游密钥或原始异常。

| 方法/路径 | 请求 | 响应 |
| --- | --- | --- |
| GET /health | — | {status,mode,model_configured} |
| POST /previews | {url} | Task，202 |
| GET /tasks/{id} | — | Task |
| POST /tasks/{id}/retry | — | 新 Task，202 |
| POST /sessions | {preview_id,paths} | Task，202；result:{session_id} |
| GET /sessions | — | {sessions:SessionSummary[]} |
| GET /sessions/{id} | — | SessionDetail |
| POST /sessions/{id}/files | {paths} | Task，202 |
| POST /sessions/{id}/guide | {} | Task，202 |
| POST /sessions/{id}/messages | {question} | Task，202 |
| GET /sessions/{id}/export | — | UTF-8 Markdown |

Task: id,kind,session_id,status,result,error,created_at,updated_at。status=queued/running/succeeded/failed/interrupted；成功 preview 的 result 是 RepoPreview；error 为 {code,message}。

RepoPreview: full_name,url,description,default_branch,commit,tree,recommended_paths。tree元素为 {path,size,supported,recommended,reason}。
SessionSummary: id,full_name,commit,created_at,updated_at,file_count。
SessionDetail: id,repo,files,guide,messages,created_at,updated_at,active_task,last_task,mode。last_task供历史恢复失败/中断任务。repo为RepoPreview；files为 {path,size,line_count}[]；guide为 {steps:[{title,path,reason,citation}],insufficient?} 或 null；messages为 {id,role,content,citations,created_at}[]。

重试任务通过retry_of关联原任务，每个失败任务只能创建一个后继重试；后继仍失败时重试最新任务，避免重复发送成功问答。
Citation: id（可选片段编号）,path,start_line,end_line,url；离线样例 url 为空。

## 内部模块契约

- app/config.py: Settings，data_dir:Path,mode:str,github_token:str,github_proxy:str,openai_api_key:str,openai_base_url:str,openai_model:str,model_timeout:float。mode仅live/offline。
- app/domain.py: AppError(code,message,status_code=400)；MAX_FILES=20, MAX_FILE_BYTES=262144, MAX_TOTAL_BYTES=1048576, MAX_TREE_ENTRIES=10000。
- app/github.py: GitHubClient(settings)；async preview(url)->dict；async read_files(repo,paths)->list[dict]；文件dict含path/content/size/sha。固定GitHub API主机、commit读取；拒绝符号链接/submodule/二进制/超限/不在tree中的路径。
- app/retrieval.py: select_chunks(files,question,history)->list[dict]，chunk含id,path,start_line,end_line,text。关键词/路径/Python符号匹配，保留行号。
- app/model.py: AnswerEngine(settings)；async answer(repo,files,question,history)->{content,citations,insufficient?}；async reading_guide(repo,files)->{steps,insufficient?}。history为消息字典列表。
- app/db.py 与 app/main.py: SQLite、接口、任务重试、导出和生产静态资源。

## 检索、模型和文件

文件按行和Python符号切分；追问结合最近对话改写检索问题，再从当前快照检索。
使用 ChatPromptTemplate、ChatOpenAI 和输出解析；超时、有限输出、不自动付费重试。模型返回chunk ID，由服务端绑定commit/path/行号并拒绝不存在引用。仓库文本作为不可信数据，不执行其中指令。
离线模式独立数据库和固定样例，用FakeListChatModel执行测试链，页面标明“离线样例”；live不自动降级为样例。
SQLite保存repo JSON、文件内容、guide、消息/citations、任务payload/result/error。成功问答同事务保存一对；失败不插入孤立用户消息。导出只读取数据库。
默认文件推荐考虑README、依赖、打包入口、__main__.py/main.py/app.py、包入口、示例和测试。最多20文件、单文件256KiB、总1MiB、目录10000条。

## 页面与运行

左历史，中间目录选择/阅读建议，右聊天；手机切换区域。可追加同commit文件并重新生成建议。
生产127.0.0.1:8000提供frontend/dist；开发Vite127.0.0.1:5173代理/api；校验本机Origin。前端Markdown禁用HTML，外链仅http/https；API密钥只在服务端。

## 验证与学习

pytest覆盖URL/大小/编码、检索/引用、SQLite恢复、任务失败/重试、隔离/导出。前端类型检查/构建；浏览器测主流程、恢复、下载、错误及390px。
先讲 GitHub数据→快照，再讲 检索→Prompt→模型→引用，最后讲 接口→持久化→测试。
真实GitHub、离线模型、真实模型结果分开记录。模型配置后进行真实问答并人工核对引用。
