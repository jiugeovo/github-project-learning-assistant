# 阅码项目开发交接

更新时间：2026-11-10（Asia/Shanghai）。项目：GitHub 开源项目学习助手，页面名称“阅码”。

2026-11-10：按用户要求同步 compact-index 源码及基准报告附件，包含前置 FTS5/符号索引、TypeScript 解析、派生缓存和可选只读 Agent。默认检索与回答策略保持 legacy/retrieval；compact 两种格式只供独立实验 API 使用，未自动迁移真实数据或启用付费调用。原始报告、测量、基线代码及复现条件位于 `evaluation/compact-index/`；同步验证见 `testing/2026-11-10-compact-index-sync.md`。附件性能数字属于原 Linux 实验，不是本机实测。

2026-11-03：用户授权将现有源码、测试与文档整理为提交并同步 GitHub。同步前核对远程 main 与本地起点一致，密钥检查无命中；`.env`、`data/`、依赖目录和构建产物保持忽略。本轮未增加业务功能或调用模型，功能验证沿用下方实际验收记录。

最新实际使用结果见 `testing/2026-10-22-local-use.md`：正常版8000已启动，新增 `start.cmd` 双击入口；修复失效可选 GitHub Token 与 SOCKS 缺失依赖；按用户指定保存 `gpt-6.1-sol`，一条真实问题成功，人工核对源码引用及页面阅读/恢复/导出通过。本轮不重复全量回归。

同日根据使用反馈将模型入口改成右上角“模型设置”文字按钮，支持直接编辑自定义模型ID；历史每条会话增加确认删除入口。前端构建及3项相关浏览器检查通过，验证没有删除真实数据或再次调用模型。

随后按用户要求调整为输入框底部的模型选择菜单，顶栏“设置”单独管理当前来源名称、接口、密钥和可选模型列表；菜单也可直接进入来源设置。配置兼容旧文件，切换模型保留草稿；相关后端6项和浏览器3项检查通过，没有真实模型调用。详见同日实际使用记录。

10月24日按用户要求默认整仓读取：固定 commit ZIP 一次下载、逐文件 Git blob SHA 校验，支持 TypeScript/JavaScript 等文本源码；已有会话补全保留问答和笔记。当前 DSH 会话已从12个文件补全为18,840个（115.9 MiB），跳过348个并显示原因，既有数据核对不变。模型上下文保持有界，没有真实模型调用。实测全库本地检索约15秒，后续性能事项仅记录。结果见 testing/2026-10-24-repository-import.md。

## 1. 对话分工与接手范围

- **新对话负责项目开发**：讨论需求、解释设计、实现、测试、记录实际结果。
- **原对话主要负责周报**：根据真实完成内容整理，不把计划、建议或离线演示写成真实实现结果。
- 工作台迭代和本机落地已完成；10月22日按用户授权调用一次真实模型。此前迭代保存在本地，11月3日用户授权提交并同步 GitHub；本轮不改周报。
- 后续开发完成后，给用户一段简短摘要：做了什么、为何这样改、验证了什么、还剩哪些具体问题。用户可以把摘要带回原对话写周报；不要自行跨对话发消息或提交周报。

接手时先阅读本文件、需求、设计及 `testing/2026-10-17-workbench.md`，再检查工作区。原下一轮计划已执行，后续按用户反馈决定新任务。

## 2. 本地位置与当前状态

| 项目 | 状态 |
| --- | --- |
| 本地目录 | `E:\codex\github-project-learning-assistant` |
| GitHub | https://github.com/jiugeovo/github-project-learning-assistant |
| 当前分支 | `main` |
| 本地 HEAD | 本轮同步提交，以 `git log -1` 为准；此前起点为 MVP 提交 `bd8ec61` |
| 工作区 | 本轮纳入现有源码、测试、文档及启动脚本；私密配置与运行数据不进入版本管理 |
| 正常使用入口 | http://127.0.0.1:8000/ （live；双击 start.cmd 启动） |
| 本轮真实会话 | http://127.0.0.1:8000/?session=e6048328edd44339aeb4f9611ca97162 |
| 旧学习会话 | live 数据库仍保留 `a849e8035edf49cc992961cd57860cfa`；启动默认 live 后可恢复 |
| 服务复核 | 2026-10-22 正常版8000健康正常，本轮启动；没有运行8001测试服务。8002演示按需手动启动 |

运行状态可能随终端关闭而变化。`model_configured=true` 只表示配置存在，不表示本次重新验证过上游连通性。

**直接接着此本地目录开发。** 2026-11-03 同步前已核对远程最新提交。后续以 `git status` 和同步结果确认状态，不要通过重新克隆、重置或清理工作区覆盖未提交成果。

旧会话只读复核：`dbader/schedule`，固定 commit `82a43db1b938d8fdf60103bd41f329e06c8d3651`，12 个已读取文件、7 步阅读建议、2 条消息（一问一答）。旧回答可能仍包含当时的检索遗漏描述；算法更新不会自动改写已保存答案。验证新算法请使用回归测试或独立验收，不要静默替换旧历史。

## 3. 已确认的产品范围

这是单用户、本机使用、面向公开代码仓库的源码学习工具。当前更接近有固定步骤的检索问答工作流，不是可自主规划、任意执行工具的 Agent。

| 编号 | 已实现的功能 |
| --- | --- |
| R1 | 输入 GitHub 地址，预览仓库信息与目录，将默认分支解析为固定 commit |
| R2 | 推荐 README、依赖、入口、源码和测试；用户选择文件，并可补充同版本文件 |
| R3 | 生成包含阅读顺序、理由、文件路径和源码链接的阅读建议 |
| R4 | 当前仓库连续问答，按已读取源码检索并绑定行号引用 |
| R5 | SQLite 保存文件快照、阅读建议和问答，刷新及服务重启后恢复 |
| R6 | 导出 Markdown，使用本地已保存数据，不额外调用模型或 GitHub |
| R7 | 异常原因展示，失败或中断任务支持手动重试 |
| R8 / C2 | 重新生成最后一轮回答，保留版本；切换旧版不影响追问与导出所用的最新版 |
| R9 | 页面自定义兼容模型、密钥与端点关联、损坏配置恢复和请求状态 |
| R10 | 固定快照站内阅读、来源高亮、完整代码行加入问题草稿 |
| R11 | 阅读位置和步骤完成、名称、归档/恢复、确认删除、文件笔记和导出 |

固定限制：目录最多 100,000 条；每会话最多 100,000 文件；单文件 4 MiB；总文本 256 MiB。默认整仓保存支持的文本，问答按需检索，不执行下载的代码。

暂不包含：私有仓库、多用户、登录认证、公网部署、跨设备同步、任意代码执行或修改、中间轮次重新生成及对话分支。用户此前明确撤回了本机项目的双 Token 登录需求，不要重新加入。

## 4. 技术与代码地图

前端：React 19、TypeScript、Vite、Lucide 图标、React Markdown + remark-gfm。

后端：Python、FastAPI、SQLite、LangChain；通过用户配置的兼容聊天接口调用模型，本地服务可使用无密钥方式。检索以本地关键词、路径、Python AST 符号和有限调用关系为主，没有接入 Embedding 或向量数据库。

下列路径均相对于项目根目录：

| 文件 | 职责 |
| --- | --- |
| `frontend/src/App.tsx`、`components/`、`hooks/` | App编排；独立历史/文件/源码/消息/模型/笔记/输入框组件；轮询与恢复 hooks |
| `frontend/src/styles.css` | 本次完整重写的明亮蓝白主题、三栏及移动布局 |
| `frontend/src/api.ts`、`types.ts` | API 调用、错误处理、安全链接与数据类型 |
| `backend/app/github.py` | GitHub 地址校验、固定 commit、目录预览和限量读取 |
| `backend/app/retrieval.py` | 带行号分块、关键词与符号排序、长函数续片和调用目标补充 |
| `backend/app/python_graph.py` | 已读取 Python 文件的静态导入及一层调用定位 |
| `backend/app/model.py` | LangChain 提示词、模型调用、上下文预算、检索词改写与用量记录 |
| `backend/app/evidence.py` | 引用编号、来源与代码标识覆盖检查；不等于语义真值判断 |
| `backend/app/main.py`、`settings_api.py`、`learning_api.py`、`tasks_api.py` | 工作流执行、设置、源码与学习状态、任务路由、静态资源服务 |
| `backend/app/db.py` | SQLite、事务、历史、回答版本迁移与导出相关持久化 |
| `backend/app/config.py`、`domain.py` | 环境及本机模型配置、文件数量/体积等边界 |
| `backend/scripts/serve_test.py` | 独立临时数据库的离线浏览器测试服务 |
| `backend/scripts/evaluate_snapshot.py` | 对保存的源码快照执行只读检索回归，不调用接口 |
| `backend/scripts/accept_live.py` | 显式启用的真实 GitHub + 模型验收，使用独立数据库 |
| `backend/scripts/backup_data.py` | 包含 WAL 内容的一致性 SQLite 备份 |

接口契约见 `docs/design.md`，不要为 UI 调整随意改动响应字段。长操作返回任务，前端查询状态；同一会话同时只有一个修改任务，失败不保存孤立用户消息。

## 5. 最近完成的内容

### 5.1 检索与完整本地版（2026-09-25）

- 长函数：基于 AST 范围补齐高排名函数续片，优先保留定义与末尾；消除原模型侧按 5,000 字符截断造成的内容丢失。
- 跨文件：支持已读取文件的绝对/相对导入、别名、`src` 布局和有限包重导出。最多补一层调用，重导出最多 8 跳。
- 引用校验：用 `enclosing_symbols` 关联函数续片所属符号，减少合法回答被误拒，同时保留对未读取符号、同名错引及无来源断言的检查。
- 成本可见性：明确问题直接检索；含指代的追问才额外改写。保存服务商实际返回的 Token、缓存 Token、调用次数及耗时；缺失值显示“未返回”，不估算费用或缓存命中率。
- 完善安装、隔离测试、备份、旧库迁移和回答版本功能。

限制仍在：单片段最多 80 行 / 4,800 字符，总上下文最多 10 片段 / 28,000 字符。不能承诺任意长函数全部进入模型；动态导入、运行时类型推断、任意深度调用图不支持；歧义和局部遮蔽保守跳过。

进一步排查时注意：只对排名前 4 个种子定义补续片和调用；调用相关片段最多追加 4 个。超过 4,800 字符的单行被跳过，AST 解析失败退回文本检索。跨文件定位不跟踪星号导入或函数内局部导入。模型历史只取最近 6 条、每条前 1,500 字符。阅读建议主要校验结构和引用存在性，不要把回答的逐句覆盖检查也当作它已有的能力。

### 5.2 前端重写（2026-09-26）

用户最后批准实施的是“前端 UI 重写”，本轮没有改后端业务、周报或个人主页。

- 蓝白工作台替代原绿灰主题；桌面三栏为历史、资料、问答，扩大聊天区，正文与来源分层显示。
- 资料区增加真实文件数/阅读步骤/问答轮数；文件名与目录分开，增加全部/已读取/推荐筛选及路径搜索。
- 历史搜索、当前回答版本的 Markdown 复制、清晰的导出入口。
- 手机/平板在历史、资料、问答间切换；输入框固定、消息独立滚动；代码与表格内部滚动。
- 回答版本、草稿、旧记录、重新生成、错误提示和手动重试保持可用。
- 打开旧会话从开头显示，仅当前会话新增回答时自动滚动；支持减少动画设置。
- 页签方向键/Home/End、跳转工作区、清除搜索后焦点恢复；慢复制操作切换版本不会误显示复制成功。

主要改动文件：`frontend/src/App.tsx`、`frontend/src/styles.css`、`frontend/index.html`、`frontend/public/favicon.svg`；新增 `frontend/e2e/ui-layout.spec.ts`。

### 5.3 本机模型设置（2026-09-27）

- 顶栏模型设置支持配置 OpenAI 兼容 Base URL、模型名、可选 API Key 和超时；支持本机兼容端点，空密钥使用固定占位值。
- `GET/PUT /api/settings/model` 只回传密钥是否已配置，不回显密钥；同源 Host/Origin 校验保护写接口。
- 配置原子保存至 Git 忽略的 `data/model-settings.json`，重启恢复；页面保存不测试连接、不调用模型。offline 模式仍完全离线。
- 新增 `frontend/e2e/model-settings.spec.ts`，覆盖设置保存、清除、密钥不回显和离线无外呼。

### 5.4 源码学习工作台（2026-10-17）

- 已按 `next-iteration-plan.md` 完成第0–4批。升级前源码与数据库备份位于 `data/backups/before-workbench-20261017T100442Z`；本轮原 live/offline 数据恢复检查使用副本。
- 修复配置 JSON 损坏导致服务无法启动；保存前保留损坏副本。换端点要求重填密钥或显式无密钥，同端点留空可保留，保存失败不改变运行配置。
- 源码来自当前会话 SQLite 快照；引用在站内定位并高亮，按显示中的回答版本选来源；选择完整代码行加入草稿，不自动发送。长文件按可见窗口渲染。
- 新增 learning_state 表，保存文件/行、步骤完成、会话名、归档和简单文件笔记；删除需要确认，导出包含笔记及进度。旧 sessions 列保持不变，旧消息/版本不被重写。
- 归档筛选不会重跑会话初始化；学习写入队列化，旧会话迟到响应不覆盖当前会话。任务轮询与恢复已抽 hooks，前端七类组件、后端设置/学习/任务路由按职责拆分。
- 附加 packaging 与 python-dotenv 的本机固定源码版本/哈希/许可证回归，与 schedule 真实快照和演示样例分开；验证召回和引用绑定，未运行真实模型语义评测。
- `start.ps1` 默认 live；`-Offline` 只演示固定仓库与模拟答案。支付/登录/多用户/云端部署不在本轮。

## 6. 验证记录与结果边界

当前工作台最终结果见 `testing/2026-10-17-workbench.md`；后端176项、浏览器23项通过，临时服务重启后6项新增流程再次通过，类型检查和生产构建通过。下表为9月历史基线，不能当作当前新增功能的验收。

| 检查 | 最近结果与来源 |
| --- | --- |
| 后端 pytest | 162 passed；1 个 Starlette/anyio 第三方弃用警告。完整版本记录见 `docs/testing/2026-09-25-local-release.md`；UI 开发时也已回归通过 |
| TypeScript + 生产构建 | 2026-09-26 `npm run build` 通过 |
| 全部浏览器测试 | 2026-09-26 **17 passed**：原 6 项功能测试 + 新 11 项 UI 测试，最终全量执行通过 |
| 模型设置回归 | 2026-09-27 后端相关测试通过；浏览器全量 **18 passed**，含配置与密钥脱敏用例 |
| 最新构建 | 2026-09-27 TypeScript 检查、生产构建、`git diff --check` 通过；后端全量 **165 passed** |
| 新 UI 布局 | 1440、1024、768、390、320px；长仓库名、路径、标识符、代码、表格无页面/主要面板横向溢出 |
| 原有真实会话只读检查 | 历史成功恢复；无浏览器运行异常；未发送新问题、未重新生成、未调用模型 |
| 附加可用性 | 1101×700、390×600 等尺寸输入控件仍在视口内；手机滚动到底可访问来源与回答版本操作 |
| Git 格式检查 | `git diff --check` 通过 |

新 UI 用例将 `/api/**` 替换为浏览器 fixture；原功能用例连接临时离线数据库。两者不代表本轮重新做了真实模型验收。

2026-09-25 已有完整真实验收：

- 记录：`data/acceptance/20260925T152224Z-64530e/result.json`，同目录独立数据库；交接时确认文件存在。
- 主案例 `dbader/schedule`；辅助案例 `pypa/sampleproject`。
- 包括建议、连续追问、长函数、回答版本、资料缺失、隔离、恢复、断网导出及人工源码核对。
- 该次通过轮次实际调用 8 次，不是整个项目调试的总次数。详细用量、源码行号与逐条核对见交付记录。

不要把“引用存在”写成“结论必定正确”，也不要把少量通过案例写成全仓库语义准确率。旧文档的 `6 passed` 是 9 月 25 日的历史结果，新 UI 后的总数是 17；后续若新增测试应以最新实际输出为准。

截图和 Playwright 运行结果位于被 Git 忽略的 `frontend/test-results/`，下一次测试可能覆盖。代表截图：`live-ui-desktop.png`、`live-ui-files.png`、`live-ui-welcome.png`、`live-ui-mobile-answer-end.png`。

## 7. 启动、开发与检查

环境：Windows / PowerShell；README 的安装基线为 Python 3.12、Node.js 22。本地已有 `.venv`、依赖、构建产物与 `.env`，无需先重新安装。

### 本机预览

先检查端口，已有正确服务就直接访问，不重复启动或停止无关进程：

```powershell
Get-NetTCPConnection -State Listen -LocalPort 8000,8001 -ErrorAction SilentlyContinue
Invoke-RestMethod http://127.0.0.1:8000/api/health
```

需要启动时：

```powershell
Set-Location E:\codex\github-project-learning-assistant
.\start.ps1 -Port 8000
```

后端提供 `frontend/dist`。修改前端后重新构建，刷新浏览器；后端代码或配置变化后重启服务。需要热更新时，在已有 8000 后端之外运行：

```powershell
Set-Location E:\codex\github-project-learning-assistant\frontend
npm run dev
```

开发页为 http://127.0.0.1:5173/，`/api` 代理到 8000。它仍连接正常学习数据，不要直接在真实历史上跑写入型测试。

### 自动化检查

```powershell
Set-Location E:\codex\github-project-learning-assistant
.\.venv\Scripts\python.exe -m pytest -c backend/pytest.ini backend/tests
Set-Location frontend
npm run typecheck
npm run build
```

独立终端启动测试服务：

```powershell
Set-Location E:\codex\github-project-learning-assistant
.\.venv\Scripts\python.exe -B backend/scripts/serve_test.py --port 8001
```

再运行浏览器测试：

```powershell
Set-Location E:\codex\github-project-learning-assistant\frontend
npx playwright test
```

默认 8001，拒绝 live 服务；新增 UI fixture 明确限定 `http://127.0.0.1:8001`。默认使用已安装的 Edge。结束后只停止自己的测试服务，保留用户正在预览的 8000。

已有真实快照的只读检索回归，不产生接口费用：

```powershell
Set-Location E:\codex\github-project-learning-assistant
.\.venv\Scripts\python.exe backend/scripts/evaluate_snapshot.py --session a849e8035edf49cc992961cd57860cfa
```

脚本输出区分召回与人工答案评审；`answer_review=not_run` 不能写成回答评审通过。

只有用户要求真实验收并确认接口开销时，才运行；10月22日的一次真实问答授权已经使用完毕：

```powershell
.\.venv\Scripts\python.exe backend/scripts/accept_live.py --live
```

此命令会访问外部 GitHub/模型，每轮最多 8 次模型请求，结果写入独立 `data/acceptance`；不是免费的浏览器回归。

## 8. 数据、配置与改动保护

- `.env` 已有配置。只参考 `.env.example` 的键：`APP_MODE`、`OPENAI_BASE_URL`、`OPENAI_MODEL`、`OPENAI_API_KEY`、`MODEL_TIMEOUT`、`GITHUB_PROXY`、`GITHUB_TOKEN`；不要输出密钥，也不要复制进文档、浏览器或 Git。页面模型配置保存在 `data/model-settings.json` 并覆盖 `.env` 中对应字段；密钥只在本机后端保存，不回传给页面。
- 真实数据库：`data/live/sessions.sqlite3`；离线数据库：`data/offline/sessions.sqlite3`。测试临时库与真实验收目录另外隔离。
- `.env`、`data/`、`.venv/`、`node_modules/`、`frontend/dist/`、测试产物均被 Git 忽略。推送源码不等于备份本机历史。
- 改数据模型、迁移或移动项目之前先备份：

```powershell
Set-Location E:\codex\github-project-learning-assistant
.\.venv\Scripts\python.exe backend/scripts/backup_data.py
```

- 已有升级前备份 `data/backups/live-20260925T152307Z-00fa90.sqlite3`，交接时确认存在。使用新备份而非把该旧备份当作当前数据。
- 恢复时先停止服务并保留整个旧目录，避免把旧 WAL 文件与恢复的数据库混用；具体见 README。
- 先 `git status --short` / `git diff` 识别已有修改。后端新增模块、测试、脚本和 UI 尚未全部提交，均需保留。不要 `git reset --hard`、`git clean` 或用远程覆盖本地。
- 未经用户要求，不提交/推送、不部署公网、不开放监听到 `0.0.0.0`，不改个人主页、力扣工具或实验室仓库。

## 9. 用户协作方式

- 中文，表达直接，不加“重要说明”“本指引不代表……”等模板化段落。
- 用户希望理解代码，问题说明应有表现、源码依据、原因和方案。用户已授权整轮计划实施；已授权范围内继续完成，不重复请求确认。新一轮明显扩展范围再澄清。
- 需求不确定或明显扩大工作量时先问；不要自行引入复杂 Agent、认证、向量数据库或云端服务。
- 周报写真实完成、实际结果和具体技术困难，不编刷题数、性能、命中率或完成百分比。
- 周报不使用生硬的“证据：本地路径”表述，不把目录清单当成果；优先项目仓库和自然的技术描述。
- 不把旧缺陷反复写成当前未修复：长函数和跨文件检索已经补强，应先复现新的边界案例再提出问题。

## 10. 下一步

本轮计划和正常模式实际使用已完成。用户可直接双击 start.cmd 并继续本轮真实会话；后续根据实际阅读反馈调整。本地模型没有安装验收；本轮使用用户指定的远程模型 gpt-6.1-sol。

当前代码尚未提交，全部未提交及未跟踪文件继续保留。版本整理、提交、推送由用户决定。

## 11. 新对话接手文字

> 接手 `E:\codex\github-project-learning-assistant`。先阅读 `docs/HANDOFF.md`、需求、设计和最新测试记录，再核对工作区。工作台0–4批已完成；不要覆盖未提交内容、输出密钥或自动调用真实模型、提交推送。根据我的新反馈继续。
