# 系统设计与开发契约

2026-11-21。功能参照 R1–R17 与[全面重构 V1 需求](refactor-requirements-V1.md)。源码学习验收见 `testing/2026-10-17-workbench.md`，学习工作台与固定练习见 `testing/2026-11-15-learning-workspace.md`，本地审阅 M1、M2 及反馈迁移分别见 `testing/2026-11-10-code-review-m1.md`、`testing/2026-11-12-code-review-m2.md` 和 `testing/2026-11-19-review-refactor.md`。

## 模块和数据流

React / TypeScript / Vite → FastAPI → SQLite。应用入口装配项目、审阅和设置路由。`ProjectService` 管理仓库载入、提问和对话投影，`ReviewService` 管理预览、审阅和复查。两个服务共用 `JobRunner` 和状态处理，各自按事务保存结果。启动将未完成任务标记为 `interrupted`，失败可依各入口原有行为手动重试。

GitHub 和本地 Git 提供不同的版本来源。普通问答读取会话保存的提交，审阅证据和审阅追问读取对应的修改前后快照。问答和审阅各有提示和结果校验，共用 `ModelClient.invoke_json` 完成请求、用量统计与错误映射。检索索引是由已存源码生成的派生数据。

### 工作台边界

`App.tsx` 按 `#review/` 地址选择旧审阅入口，项目对话通过 `?session=` 恢复。新旧入口共用审阅视图、模型配置和轮询规则。旧审阅的地址拼装和恢复由 `conversationNavigation` 管理。项目的审阅弹窗打开时跟踪当前审阅详情，关闭后由项目对话刷新和跟踪列表。

`LearningWorkspace` 管理选中源码、草稿和面板，`useLearningSession` 管理项目会话及其任务，`useLearningProgress` 串行保存进度。项目详情及审阅列表接口增加 `activity`，以 `kind` 和 `id` 指向已有消息或审阅。页面和 Markdown 使用同一套活动排序。原记录字段、地址和 SQLite 表保留，项目记忆可独立管理。

### 固定代码预测练习

资料区提供“项目资料／预测练习”切换。`exercises/PredictionExercise` 独立管理版本、预测、提交结果和当前步骤，不写入学习会话，也不触发模型。它保持挂载以保留页面内答案；刷新后重新预测。选择不同版本时重置该次预测。回到会话、重新载入项目或点击问答引用时显示项目资料，原问答草稿和源码状态保留。

2026-11-17 调整开始与练习体验。`LearningStart` 只提供已有操作的入口：聚焦仓库输入、打开固定练习、进入审阅，不新增后台行为。桌面无会话或打开练习时，`learning-focus` 让资料区使用剩余宽度，并隐藏但不卸载问答组件；回到已有会话资料后恢复并排问答。手机仍沿用历史／资料／问答切换。

练习使用原生单选卡片、可选提示和三阶段进度。提交后的执行步骤同时更新状态卡片和源码位置，刷新阶段展示读取方源码。预测、提示和当前步骤只由练习组件管理，不进入会话 Hook；两个版本和预先执行的答案轨迹不变。

初版只包含导航缺陷／修复这一组固定样例。`navigationCase.json` 保存历史源码片段、路径行号、输入指纹和预先执行的状态轨迹。核对取轨迹中的返回地址和刷新读取值，提交前不显示答案；提交后可按步骤检查地址、ref 和初始化读取结果。`frontend/scripts/verify-navigation-exercise.cjs` 从同一份样例源码执行局部状态／地址测试桩，对照保存的轨迹。应用只展示这些已核对资料，不在浏览器执行任意仓库代码；局部测试桩范围在案例依据中说明。

## HTTP 接口

本地 Git 审阅采用独立路由和结果协议，详见本文末尾的 M1 契约。

前缀 /api，JSON 使用 snake_case；错误为 {error:{code,message}}，不返回上游密钥或原始异常。

| 方法/路径 | 请求 | 响应 |
| --- | --- | --- |
| GET /health | — | {status,mode,model_configured} |
| GET /settings/model | — | {mode,base_url,model,timeout,max_output_tokens,thinking_mode,api_key_configured,config_error,last_request,source_name,models}；绝不返回密钥 |
| PUT /settings/model | {base_url,model,timeout,api_key?,clear_api_key?,source_name?,models?,max_output_tokens?,thinking_mode?} | 同上；仅本机保存与格式校验，不测试连接 |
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
使用 ChatPromptTemplate、ChatOpenAI 和输出解析；请求超时、可选输出上限、不自动付费重试。模型返回chunk ID，由服务端绑定commit/path/行号并拒绝不存在引用。仓库文本作为不可信数据，不执行其中指令。

检索按 AST 定义起止行切分，建立类、函数及限定方法名索引；明确指定的定义优先，并补齐高排名函数续片。单片段最多 80 行 / 4,800 字符，整体最多 10 个片段 / 28,000 字符；模型侧重建真实源码范围。超长函数保留定义与末尾正文，再在预算内补充，不承诺任意长函数全量进入上下文。

`python_graph.py` 只解析当前会话已读取的文件，补充高排名入口的一层调用目标：支持同文件调用及跨文件绝对/相对导入、别名、src 布局、包重导出。重导出最多解析 8 跳，循环或模块根冲突停止；局部绑定遮蔽、动态导入、星号导入及未读取文件不猜测。该索引不是完整 Python 类型/运行时调用图。

片段 `symbols` 仅代表其中实际出现的定义；`enclosing_symbols` 由 AST 确认片段属于哪个函数，解决函数续片没有重复 def 行的问题。校验器可据此识别限定函数名，源码链接仍只指向真实片段行范围。

`generation` 保存 strategy、chunk_count、context_chars、warnings 与 calls；调用仅包含 purpose/status/duration_ms/mode 和服务商返回的 input_tokens/output_tokens/cache_read_tokens，不保存原始响应头、密钥或推算金额。缺失计数为 null。每个请求使用独立容器，避免并发串用量；guide 随 JSON 保存，回答按版本保存在 answer_versions.generation。旧库添加可空列，历史记录维持原状。页面版本切换同步切换正文、引用和用量，导出只读最新版。

模型设置通过同源本机接口保存到被 Git 忽略的 `data/model-settings.json`，以原子替换写入；启动时该文件覆盖 `.env` 中对应的模型字段。API Key 可选，响应只返回 `api_key_configured` 布尔值；无鉴权 OpenAI 兼容端点使用固定占位密钥。保存期间不发起模型请求；offline 模式保持离线且不访问该端点。Host/Origin 校验同样保护设置写接口。

模型设置读取失败时清空生效配置，返回安全的 config_error，页面仍可打开；重新保存前将原文件复制为 model-settings.corrupt-<随机编号>.json。修改服务地址（去除末尾斜杠后比较）且已有密钥时，必须重新填写密钥或明确 clear_api_key，否则409；同端点留空可保留。保存失败不修改运行配置；运行中任务禁止换配置。last_request 为 not_run/succeeded/failed，是本次服务运行期间的最近兼容模型调用状态，保存/重启重置，离线模拟或无片段短路不标记网络成功；不表示答案语义已核验。

模型切换位于问答输入框底部，菜单列出当前来源的可选模型，使用同一设置接口保存所选 model；不发送问题，不改写草稿与历史。来源设置通过菜单“管理模型来源”或顶栏“设置”打开。source_name为最多80字符的显示名称，留空按端点主机名显示；models为至多50个模型ID，去空白和重复，当前模型自动加入。旧配置缺少字段时按当前模型生成菜单，保存后一起持久化。省略新字段且端点不变时保留原值；换端点时不自动沿用旧列表。当前仍只有一套来源，不自动探测服务商的模型列表。

`max_output_tokens` 可以是 `null` 或 256–32768 的整数，默认 `null`。更新时显式 `null` 清空上限，省略字段保留当前值；旧文件已保存的整数仍有效，缺失字段默认无额外上限。为 `null` 时创建 ChatOpenAI 不传 `max_tokens`，SDK 实际序列化也不含 `max_tokens/max_completion_tokens`；由服务端决定生成上限。数值设置继续映射为 `max_tokens`。页面留空表示 `null`，环境变量 `MODEL_MAX_OUTPUT_TOKENS` 留空或缺失也使用此语义。

模型请求超时支持 1–600 秒，默认 600 秒；设置、配置恢复、环境变量示例和页面范围一致。普通学习任务外层沿用 `max(180, model_timeout * 2 + 20)`，因此当前 600 秒配置下外层为 1220 秒，留出最多两次模型调用；审阅沿用同一个模型请求超时。当前策略为普通 retrieval，独立只读学习 Agent 的既有总预算本轮不变。

`thinking_mode` 仍为 `default/off`。off 向兼容服务发送 `extra_body.chat_template_kwargs.enable_thinking=false`，default 不发送该扩展。换端点且省略 thinking_mode 时恢复 default；同端点旧客户端更新保留原值。此开关需要服务支持，不自动判断模型能力。上限、超时和思考模式随配置持久化，离线模拟不发请求。上游 `finish_reason=length` 仍返回 `model_output_truncated`，拒绝保存不完整结果；未设本机输出上限时，提示检查服务端限制，避免将 `None` 显示为数值预算。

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

## 2026-11-10 本地 Git 审阅 M1

审阅请求从 `review_api.py` 进入，由 `ReviewService` 串起预览、过期检查、后台审阅和复查。`local_repository.py` 捕获固定版本，`review_context.py` 补充跨文件证据，`review.py` 的 `build_review_request` 统一组装模型指令、材料和覆盖范围。`ReviewStore` 负责 SQLite 读写，`review_views.py` 组织对外展示的快照和 Markdown。

前端入口位于 `frontend/src/features/review/ReviewWorkspace.tsx`。左侧 `ReviewSidebar` 按最近活动排列对话，`ConversationHistory` 在中央列出当前对话各阶段的原始记录。`ReviewMaterials` 和 `ReviewFindings` 显示本批材料、项目记忆与意见。底部 `ReviewComposer` 可选择下一次审阅的模型，关注点和未提交范围草稿按对话 ID 在浏览器本机保存。右侧 `ReviewInspector` 从固定快照读源码、差异和原复查依据。上述读取均使用 GET，发起复查和启动模型审阅使用原有提交入口。收起证据时恢复原意见和中央阅读位置。

| 方法及路径 | 契约 |
| --- | --- |
| GET、POST /api/review-conversations | 按最近活动列出审阅对话，或显式新建空对话 |
| GET /api/review-conversations/{id} | 返回这一条对话的预览、审阅、人工复查和修改后复审，按创建时间排列 |
| DELETE /api/review-conversations/{id} | 事务内删除该对话的快照、审阅、人工反馈和复查。成功和重复删除均返回 204。有排队或运行中的审阅时返回 409 |
| GET /api/review-memories | 列出已保存的项目记忆，附带原审阅和来源快照是否还可打开 |
| DELETE /api/review-memories/{id} | 移除指定的一条项目记忆。成功和重复删除均返回 204 |
| POST /api/reviews/preview | repo_path、scope、base_ref、head_ref、include_untracked，返回固定快照、diff、批次和未覆盖内容 |
| GET /api/reviews | 本机最近 50 条审阅及历史标题。include_previews=true 时附带最近 50 次普通预览中各项目最新一条的入口 |
| POST /api/reviews | snapshot_id、batch_index、purpose、use_project_memory（布尔值，默认 false），返回审阅记录及异步状态，202 |
| GET /api/reviews/{id} | 状态、快照元信息、结果、覆盖范围、实际调用用量及已保存的本次记忆上下文 |
| POST /api/reviews/{id}/check | 重新捕获指定范围，返回 stale |
| GET /api/reviews/{id}/source | path 和 old/new 侧，读取已保存源码 |
| GET /api/reviews/{id}/sources | 返回原审阅中可选的快照文件路径与修改侧 |
| POST /api/reviews/{id}/findings | 为已完成的原审阅添加人工意见，填写标题、触发条件、影响和有效快照行号。返回意见 ID 及更新后的同一审阅，201 |
| PATCH /api/reviews/{id}/findings/{fid} | 保留 decision 和 note。dismissed 可附 dismiss_reason，取 false_positive（误报）或 deferred（暂不处理） |
| POST /api/reviews/{id}/findings/{fid}/rechecks | 从已完成意见的原仓库和范围捕获新快照，返回实际关联的文件对照和可选批次 |
| GET /api/reviews/{id}/findings/{fid}/rechecks/{sid} | 只读已保存的复查快照、人工结论与关联的模型复审记录 |
| PUT /api/reviews/{id}/findings/{fid}/rechecks/{sid} | 保存 outcome（pending、still_present、fixed）及 note |
| GET /api/reviews/{id}/export | 已保存内容的 UTF-8 Markdown |

人工意见记录在同一审阅的 `manual_findings` 字段中。读取时按 `source: manual` 区分来源。模型摘要、原意见及用量单独保留。人工意见复用现有反馈、项目对话和从原意见复查的接口。

工作区为 HEAD 到工作区内容，暂存区为 HEAD 到 index blob，分支为 merge-base(base, head) 到解析后的目标提交。捕获使用 Git 参数数组和文件读取，禁用可选 Git 锁、外部 diff 与 textconv，捕获末尾核对可变输入。路径、旧/新内容 SHA-256、范围及基准组成目标指纹。开始审阅前再次捕获，变化返回 409。

读取沿用文本类型和大小限制，默认排除 `.env`、`.env.*`、`.npmrc`、`.pypirc`，跳过符号链接、子模块和无法读取的文件。M1 快照保存变更文件的修改前后内容，M2 还保存入选证据所在的源码。

审阅证据窗口最多 60 行、4,000 字符，每批变更资料最多 22,000 字符。过长单行单独记入未覆盖项。每次选定一批，复用现有 `_invoke` 一次，结果定位和证据必须属于该批快照，主位置必须在实际修改行上。其余批次由用户分别发起。M1 使用修改文件及邻近行，M2 的取证范围见下节。

审阅后台任务共用现有全局运行集合，运行期间模型设置写入受同一约束。任务失败持久化错误，重启将未完成审阅标记 interrupted。旧源码定位始终来自保存的内容。

| SQLite 表 | 保存的内容 |
| --- | --- |
| `review_snapshots` | 固定的 Git 版本、源码、证据及复查来源 |
| `code_reviews` | 审阅任务、模型、原始意见内容与编号、调用用量 |
| `review_finding_feedback` | 某次审阅中某条意见的人工决定、忽略原因和备注，以审阅 ID 与意见 ID 共同定位 |
| `review_finding_rechecks` | 这条意见每次复查的快照、指纹、时间、人工结论和依据，同一意见的同一版本只保存一次 |
| `review_memories` | 独立保存的项目经验，包含人工依据、引用过的文件和定义以及原审阅、意见、快照的来源编号 |
| `review_memory_contexts` | 本次审阅的开关和实际选用内容，按审阅编号保存。删除审阅记录时一并清理 |
| `review_conversations`、`review_chat_snapshots` | 对话 ID、标题依据、仓库及所含快照。正式审阅通过它已有的快照归入对话，复查快照继承原意见的归属 |

对话入口为 `#review/chat/{id}`，原审阅、意见、复查和固定预览链接仍打开指定版本。界面发起预览时传 `conversation_id`，可传 `focus` 为初次预览命名。旧 API 调用方单独创建的预览自动拥有对话。历史数据仅按同一快照、原意见和复查之间的已保存关系归组。项目记忆继续以 Git 根目录为范围，另开对话也能匹配同一项目的人工经验。

详情和导出在读取时拼回原有字段。历史“忽略”且无原因的记录保留为“已忽略（原因未分类）”。更新人工反馈会写入人工记录及审阅更新时间，并取消已变更依据对应的项目记忆。数据库迁移与反向迁移都在单个事务中核对数量和关联，回退时会把最新备注和复查结论写回旧格式。操作步骤见[迁移与回退记录](testing/2026-11-19-review-refactor.md)。

项目记忆预览 V1 在明确误报、已修复或问题仍在的记录旁提供「记到本项目」。修改原判断或依据会取消相应记忆，原意见及复查仍可查看。`PUT /api/reviews/{rid}/findings/{fid}/project-memory` 负责记入和移出，可用 `recheck_snapshot_id` 指定某次复查。

旧记忆表升级后，每条记忆有自己的编号。删掉来源对话后，来源编号作为历史标记保留，记忆仍可按保存的文件和定义匹配。界面标出来源已删除，并展示保存时的理由。

正式审阅启动时，以固定快照和所选批次重新匹配。最多三条候选。程序合并空白，分别把标题、触发条件和理由限制在 180、320、480 字符，标记有截短的记录。请求携带历史结论和本次证据编号。原始来源编号、版本时间和当次文字随审阅保存。模型核对结果使用 `memory_checks`，验证当前证据编号及源码版本后才显示为适用或不适用。缺少可验证的核对时显示待核对，原缺陷意见继续按修改行规则独立校验。

预览以 Git 根目录和当前批次为范围，最多展示三条候选。Python 和 TypeScript 使用文件内的定义定位，缺少可识别定义的历史引用按文件匹配。理由指向本次改动或已选的关联证据，可以另开原意见或原复查。通过 `GET /api/review-snapshots/{sid}/preview` 重开固定代码快照时，会按当前生效的项目记忆重新匹配。这些候选只在本地预览中展示。

2026-11-19 的意见复查复用 `review_snapshots` 和 `code_reviews`。在同一事务内创建新快照并把它关联到原意见，重复打开相同版本复用已有结论。两次对照使用各自的目标代码，原意见的引用仍标明原先的旧／新侧。捕获会保留已脱离当前差异的被引文件。已进入新批次的相关文件按实际路径匹配。模型复审通过现有开始审阅接口发起，沿用快照过期校验，并将原意见标题和触发条件提供给模型。人工结论由用户保存。

## 2026-11-12 跨文件审阅 M2

预览新增 `context_mode=direct|crossfile`，新请求默认 crossfile，旧快照缺省 direct。M2 捕获目标版本的支持文本，读取预算 256 MiB，逐文件限制仍为 4 MiB。index/commit 内容用 Git batch 读取，工作区捕获后复核内容哈希。输入指纹包含用于索引的内容身份，开始审阅时重新捕获核对。

`SnapshotIndex.review_context` 查找修改所在定义，通过反向调用关系查找调用方，并继续一层查找关联测试。FTS5 补充命名引用和测试候选，类型名用于补充接口定义。`review_context.attach_context` 按批保留最多 8 段、14,000 字符，去除 diff 已完整包含的片段。候选与跳过数单独展示。

快照 JSON 新增 `context_batches`、`context_files` 和 `context_summary`，现有两张审阅表结构沿用。索引临时创建，完成取证后清理，SQLite 只保留选中证据文件。模型只获得本批 diff 和选中片段，补充证据使用 X 系列 ID，主位置仍须为 E 系列实际修改行。

`GET /api/review-snapshots/{sid}/source` 支持发起模型请求前查看证据，原 `GET /api/reviews/{rid}/source` 复用同一快照读取逻辑。两条入口均只匹配保存的文件路径。前端展开跨文件证据可查看修改符号、索引范围、调用关系及词法候选，点击后打开目标版本源码。Markdown 包含审阅方式、跨文件证据及超预算候选数量。

2026-11-12 的误报/漏检改进在定义之后优先取一层静态解析的跨文件直接依赖，再取反向调用者、接口及词法候选；界面标为“直接依赖”。沿用八段/14000字符预算，未增加解析器、网络取证或模型请求数。模型收到的业务改动排在同批测试文本之前，证据 ID 与原始行号不变。

候选意见增加可选 `verification=confirmed|dismissed`，提示要求在说明之后填写最终判定。显式 dismissed 候选不显示为问题，仅记录 `self_check.dismissed_candidates`；confirmed 仍须通过原有修改行及引用校验。缺少字段的旧格式按 confirmed 处理，历史记录保持不变。这是模型显式撤回机制，不是语义验证器；模型错误确认的意见仍可能误报。零意见页面显示“模型未报告问题”，不表示代码已通过检查。实际模型对照尚未通过质量门禁，见 `testing/2026-11-12-review-quality.md`。
