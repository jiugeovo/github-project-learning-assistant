# 系统设计与开发契约

2026-10-17 · 对应 R1–R11；实际验收见 `testing/2026-10-17-workbench.md`。

## 模块和数据流

React / TypeScript / Vite → FastAPI → SQLite。GitHub 模块只读公开仓库；LangChain 模块完成检索、提示词、模型调用及引用绑定。
输入 URL → 预览任务 → 固定 commit 与目录 → 调整文件 → 创建会话读取文件 → 生成建议 → 连续问答 → 保存/恢复/导出。
单进程后台任务，状态入库；启动将未完成任务标记 interrupted；一个会话同时执行一个修改任务；失败可手动重试。

## HTTP 接口

前缀 /api，JSON 使用 snake_case；错误为 {error:{code,message}}，不返回上游密钥或原始异常。

| 方法/路径 | 请求 | 响应 |
| --- | --- | --- |
| GET /health | — | {status,mode,model_configured} |
| GET /settings/model | — | {mode,base_url,model,timeout,api_key_configured,config_error,last_request,source_name,models}；绝不返回密钥 |
| PUT /settings/model | {base_url,model,timeout,api_key?,clear_api_key?,source_name?,models?} | 同上；仅本机保存与格式校验，不测试连接 |
| POST /previews | {url} | Task，202 |
| GET /tasks/{id} | — | Task |
| POST /tasks/{id}/retry | — | 新 Task，202 |
| POST /sessions | {preview_id,paths} | Task，202；result:{session_id} |
| GET /sessions | ?archived=false（默认）；true 只列归档 | {sessions:SessionSummary[]} |
| GET /sessions/{id} | — | SessionDetail |
| GET /sessions/{id}/source | ?path=完整文件路径 | {path,content,size,sha,commit,line_count}；只读当前会话 SQLite 快照 |
| PUT /sessions/{id}/learning | 部分 LearningState 字段 | 完整 LearningState；不创建模型任务 |
| DELETE /sessions/{id} | — | {deleted:true}；删除快照、问答、版本、任务和学习记录 |
| POST /sessions/{id}/files | {paths} | Task，202 |
| POST /sessions/{id}/guide | {} | Task，202 |
| POST /sessions/{id}/messages | {question} | Task，202 |
| POST /sessions/{id}/messages/{message_id}/regenerate | {expected_version:正整数} | regenerate Task，202 |
| GET /sessions/{id}/export | — | UTF-8 Markdown |

Task: id,kind,session_id,status,result,error,created_at,updated_at。status=queued/running/succeeded/failed/interrupted；成功 preview 的 result 是 RepoPreview；error 为 {code,message}。

RepoPreview: full_name,url,description,default_branch,commit,tree,recommended_paths。tree元素为 {path,size,supported,recommended,reason}。
SessionSummary: id,full_name,commit,created_at,updated_at,file_count,title,archived。
SessionDetail: id,repo,files,guide,messages,created_at,updated_at,active_task,last_task,mode,learning。last_task供历史恢复失败/中断任务。repo为RepoPreview；files为 {path,size,line_count}[]；guide为 {steps:[{title,path,reason,citation}],insufficient?} 或 null；messages为 {id,role,content,citations,created_at}[]。

LearningState: title（至多120字符）,archived,current_path,current_line（1起）,completed（步骤索引，0起）,notes（{text,path}[]）。旧会话没有记录时返回空默认值，不改写旧消息和源码。笔记至多100条，每条非空且至多4000字符；路径必须属于已读取文件。阅读行号和步骤索引按快照/当前建议校验；重新生成建议会清除步骤完成标记。活动任务期间学习写入和删除返回409。前端删除需要明确确认，笔记随 Markdown 导出。

源码接口按 session_id 与完整 path 做参数化查询；不读任意磁盘、不访问 GitHub、不执行仓库代码。行数按 splitlines 计算；空文件为0行，阅读位置保留1。引用定位采用当前显示回答版本的来源；越界提示，不改为最新分支。源码区只渲染可见范围附近的行，单行固定24px；拖选加入对应完整行。代码加入受控草稿，超过4000字符提示并保留原稿，不自动发送。阅读位置350ms防抖保存，切换页签时尝试提交尚未保存位置；关闭页面前应等待保存完成。

重试任务通过retry_of关联原任务，每个失败任务只能创建一个后继重试；后继仍失败时重试最新任务，避免重复发送成功问答。
Citation: id（可选片段编号）,path,start_line,end_line,url；离线样例 url 为空。

## 回答版本（C2）

- `messages` 仍然一问一答，回答 ID 保持不变，content/citations 为最新版本的投影；助手消息额外返回 `version` 与 `versions:[{version,content,citations,created_at}]`。
- `answer_versions` 以 `(message_id,version)` 为主键保存完整正文、引用和生成时间。升级时将旧回答幂等补为第 1 版，不改变原消息 ID、内容和创建时间。
- 仅最后一条助手消息可重新生成。`expected_version` 在任务创建、执行和提交时校验；会话仍只允许一个修改任务，旧页面、重复点击、跨会话 ID 或非末轮均在模型调用前拒绝。
- 使用当前已保存文件、同一 commit、原问题及其之前的消息。该轮问题只作为 question 传入，其旧回答不进入 history；上轮使用最新答案，不传历史版本正文。
- 调用原 `AnswerEngine.answer`，保留检索和引用校验。校验成功后，在同一事务内插入新版本、更新最新投影、更新会话时间并标记任务成功；失败/中断不追加消息或版本。
- regenerate 失败任务沿用手动 retry 机制。若其后已经新增一轮或生成了更新版本，则旧任务重试被拒绝。
- 前端只读切换版本，切换时正文与引用同步；新版本到达自动显示最新，不清空输入框草稿。追问始终使用最新投影，Markdown 仅导出最新并标明版本号。
- 真实模式点击重新生成会调用模型；不自动付费重试。离线模式结果可能相同，仍可验证版本保存流程。

## 内部模块契约

- app/config.py: Settings，data_dir:Path,mode:str,github_token:str,github_proxy:str,openai_api_key:str,openai_base_url:str,openai_model:str,model_timeout:float。mode仅live/offline。
- app/domain.py: AppError(code,message,status_code=400)；MAX_FILES=100000, MAX_FILE_BYTES=4194304, MAX_TOTAL_BYTES=268435456, MAX_TREE_ENTRIES=100000。
- app/github.py: GitHubClient(settings)；async preview(url)->dict；async read_files(repo,paths)->list[dict]；文件dict含path/content/size/sha。固定GitHub API主机、commit读取；拒绝符号链接/submodule/二进制/超限/不在tree中的路径。
- app/retrieval.py: select_chunks(files,question,history)->list[dict]，chunk含id,path,start_line,end_line,text。关键词/路径/Python符号匹配，保留行号。
- app/model.py: AnswerEngine(settings)；async answer(repo,files,question,history)->{content,citations,insufficient?}；async reading_guide(repo,files)->{steps,insufficient?}。history为消息字典列表。
- app/db.py 与 app/main.py: SQLite、接口、任务重试、导出和生产静态资源。
- app/settings_api.py、learning_api.py、tasks_api.py：模型配置、快照/学习状态、任务查询/重试路由；引擎用公开 update_settings 清理模型客户端。
- frontend/src/components：ModelSettingsPanel、SourceReader、FilePanel、LearningPanel、Messages、HistoryPanel、Composer；hooks/useTaskPolling 与 useSessionRestore 管理轮询/恢复。App 保留工作区编排；归档筛选不重跑启动恢复，学习更新按队列保存并忽略旧会话的延迟响应。

## 检索、模型和文件

文件按行和 Python 符号切分。明确问题直接使用本地检索与近期历史权重；含指代的追问才额外调用模型改写。改写格式无效时记录警告并回退本地检索；认证、连接、超时失败直接报错，不自动重试。
使用 ChatPromptTemplate、ChatOpenAI 和输出解析；超时、有限输出、不自动付费重试。模型返回chunk ID，由服务端绑定commit/path/行号并拒绝不存在引用。仓库文本作为不可信数据，不执行其中指令。

检索按 AST 定义起止行切分，建立类、函数及限定方法名索引；明确指定的定义优先，并补齐高排名函数续片。单片段最多 80 行 / 4,800 字符，整体最多 10 个片段 / 28,000 字符；模型侧重建真实源码范围。超长函数保留定义与末尾正文，再在预算内补充，不承诺任意长函数全量进入上下文。

`python_graph.py` 只解析当前会话已读取的文件，补充高排名入口的一层调用目标：支持同文件调用及跨文件绝对/相对导入、别名、src 布局、包重导出。重导出最多解析 8 跳，循环或模块根冲突停止；局部绑定遮蔽、动态导入、星号导入及未读取文件不猜测。该索引不是完整 Python 类型/运行时调用图。

片段 `symbols` 仅代表其中实际出现的定义；`enclosing_symbols` 由 AST 确认片段属于哪个函数，解决函数续片没有重复 def 行的问题。校验器可据此识别限定函数名，源码链接仍只指向真实片段行范围。

`generation` 保存 strategy、chunk_count、context_chars、warnings 与 calls；调用仅包含 purpose/status/duration_ms/mode 和服务商返回的 input_tokens/output_tokens/cache_read_tokens，不保存原始响应头、密钥或推算金额。缺失计数为 null。每个请求使用独立容器，避免并发串用量；guide 随 JSON 保存，回答按版本保存在 answer_versions.generation。旧库添加可空列，历史记录维持原状。页面版本切换同步切换正文、引用和用量，导出只读最新版。

模型设置通过同源本机接口保存到被 Git 忽略的 `data/model-settings.json`，以原子替换写入；启动时该文件覆盖 `.env` 中对应的模型字段。API Key 可选，响应只返回 `api_key_configured` 布尔值；无鉴权 OpenAI 兼容端点使用固定占位密钥。保存期间不发起模型请求；offline 模式保持离线且不访问该端点。Host/Origin 校验同样保护设置写接口。

模型设置读取失败时清空生效配置，返回安全的 config_error，页面仍可打开；重新保存前将原文件复制为 model-settings.corrupt-<随机编号>.json。修改服务地址（去除末尾斜杠后比较）且已有密钥时，必须重新填写密钥或明确 clear_api_key，否则409；同端点留空可保留。保存失败不修改运行配置；运行中任务禁止换配置。last_request 为 not_run/succeeded/failed，是本次服务运行期间的最近兼容模型调用状态，保存/重启重置，离线模拟或无片段短路不标记网络成功；不表示答案语义已核验。

模型切换位于问答输入框底部，菜单列出当前来源的可选模型，使用同一设置接口保存所选 model；不发送问题，不改写草稿与历史。来源设置通过菜单“管理模型来源”或顶栏“设置”打开。source_name为最多80字符的显示名称，留空按端点主机名显示；models为至多50个模型ID，去空白和重复，当前模型自动加入。旧配置缺少字段时按当前模型生成菜单，保存后一起持久化。省略新字段且端点不变时保留原值；换端点时不自动沿用旧列表。当前仍只有一套来源，不自动探测服务商的模型列表。

新增 learning_state 表通过 CREATE TABLE IF NOT EXISTS 迁移，sessions 原列保持不变；迁移前做一致性备份。恢复时停服务并保留旧目录，以备份建立新的数据库目录，避免混用旧 WAL。

`app/evidence.py` 检查正文引用列表一致性、逐句来源、文件及代码标识覆盖；失败不写入历史。不通过词语重叠推断语义真值，固定问题集分别核对必需实现是否召回，以及回答是否符合源码行为。运行时不为核验增加模型请求。
离线模式独立数据库和固定样例，用FakeListChatModel执行测试链，页面标明“离线样例”；live不自动降级为样例。
SQLite保存repo JSON、文件内容、guide、消息/citations、任务payload/result/error。成功问答同事务保存一对；失败不插入孤立用户消息。导出只读取数据库。
默认文件推荐考虑README、依赖、打包入口、__main__.py/main.py/app.py、包入口、示例和测试。最多100000文件、单文件4MiB、总256MiB、目录100000条；GitHub 返回截断目录时单独提示。

## 页面与运行

左历史，中间目录选择/阅读建议，右聊天；手机切换区域。可追加同commit文件并重新生成建议。
生产127.0.0.1:8000提供frontend/dist；开发Vite127.0.0.1:5173代理/api；校验本机Origin。前端Markdown禁用HTML，外链仅http/https；API密钥只在服务端。

## 验证与学习

pytest覆盖URL/大小/编码、检索/引用、SQLite恢复、任务失败/重试、隔离/导出。前端类型检查/构建；浏览器测主流程、恢复、下载、错误及390px。
先讲 GitHub数据→快照，再讲 检索→Prompt→模型→引用，最后讲 接口→持久化→测试。
真实GitHub、离线模型、真实模型结果分开记录。模型配置后进行真实问答并人工核对引用。


## 2026-10-24：整仓读取

默认交互为“读取整个仓库”。POST /api/sessions 和 POST /api/sessions/{sid}/files 接受 all_files=true，paths 可省略；显式 paths 的选读接口仍保留。整仓读取固定 commit 的 codeload ZIP，单次下载上限256MiB，直接从压缩包读文本，不解压到工作区，不执行代码。逐文件校验目录大小及 Git blob SHA，失败不提交部分快照。跳过原因保存在 repo.import_summary，随会话恢复。已有会话补全时更新目录及读取摘要，保留问答、笔记和阅读位置。整仓任务超时600秒，普通任务保持原时限。

本地关键词检索支持所有已载入文本；Python 额外保留 AST/调用定位。源码按路径分组避免每个文件重复遍历所有片段，检索在线程中运行；发送模型仍限制为至多10片段、28000字符。非 Python 语言没有新增语法分析器。
