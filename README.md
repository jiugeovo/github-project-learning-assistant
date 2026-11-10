# 阅码 · GitHub 开源项目学习助手

输入公开代码仓库，整仓读取源码、文档和配置，再从代码入口开始阅读。支持站内源码快照、引用定位、连续问答、自定义模型、学习进度、笔记和 Markdown 导出。

## 本地运行

需要 Python 3.12 和 Node.js 22。

已经安装过的电脑，双击项目根目录的 `start.cmd` 即可启动正常版并打开浏览器。终端窗口保持运行，按 Ctrl+C 停止服务。重复启动会打开已运行的同模式服务。

首次安装可运行 `./setup.ps1`：安装锁定依赖、构建前端，并仅在 `.env` 不存在时复制配置模板。已有密钥和数据不会被覆盖。也可以手动执行下面的步骤。

```powershell
cd E:\codex\github-project-learning-assistant
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock
cd frontend
npm ci
npm run build
cd ..
.\start.ps1 -Offline
```

打开 http://127.0.0.1:8000 。离线模式使用简化的 schedule/sampleproject 样例，便于演练页面、保存和导出。

`start.ps1` 默认使用真实仓库模式；`-Offline` 使用固定样例与模拟回答，不能免费智能分析任意仓库。真实仓库搭配本地兼容模型也使用默认启动方式。

需要演示时运行 `start.cmd -Offline -Port 8002`；命令行也可使用 `start.ps1 -OpenBrowser` 自动打开页面。

## 模型配置

在问答输入框左下角点击当前模型名称，即可切换模型，草稿会保留。菜单里的“管理模型来源”，或右上角“设置”，可维护来源名称、OpenAI 兼容 Base URL、API Key、请求超时、默认模型及可选模型列表（每行一个模型 ID）。支持云端兼容服务及本机 Ollama、LM Studio 等兼容接口。无需鉴权的本地服务可将 API Key 留空。当前维护一套来源配置，切换只作用于后续生成，不修改历史答案。

配置保存在本机 `data/model-settings.json`，不进入 Git、会话或 Markdown 导出。保存时只校验配置格式，不测试连接，也不发送模型请求。离线模式下设置仅保存；只有以 live 模式运行并主动生成阅读建议或回答时才访问配置的模型服务。云端供应商可能按其规则计费；本项目不接入支付或计费系统。

首次运行也可复制 `.env.example` 为 `.env`，配置服务端环境变量。页面保存的模型设置会在应用启动时覆盖 `.env` 中对应的模型字段。

同一服务地址留空密钥可保留原密钥；切换地址时必须重新填写或明确选择“使用无密钥服务”。配置文件损坏时页面仍可打开，重新保存前会保留损坏文件。界面区分“已保存、尚未验证、最近请求成功/失败”；保存不代表连接成功。

GitHub 需要代理时填写 `GITHUB_PROXY=http://127.0.0.1:10808`。可选 `GITHUB_TOKEN` 用于提高 GitHub API 限额，系统仍只读取公开仓库。这些配置不修改系统代理。

若公开仓库载入提示 Token 拒绝访问，检查 `.env` 中的 `GITHUB_TOKEN` 是否失效；没有可用 Token 时留空即可匿名读取公开仓库。修改 `.env` 后重启服务。

```powershell
.\start.ps1
```

未配置模型时可以读取真实仓库和建立文件快照；保存模型配置后，live 模式下立即可生成阅读建议和问答。真实模式保存至 `data/live`，离线模式保存至 `data/offline`。

## 使用顺序

1. 输入 `https://github.com/dbader/schedule`，预览目录。
2. 点击“读取整个仓库”，按固定 commit 下载并保存全部支持的文本文件；已有会话会补全同一版本，问答与笔记保留。也可使用次要入口仅选读部分文件。
3. 打开“源码阅读”或已读取文件的“阅读”按钮；也可生成阅读路径。
4. 继续问“这个函数如何工作？”，点击引用在站内打开固定快照并高亮。点击行号、Shift 点击或拖选代码行，再用“用选中代码提问”加入草稿，由你发送。
5. 标记已读步骤，在“学习记录与会话管理”中改名、记录文件笔记或归档。删除对话可直接点击左侧历史记录的“删除”，确认后移除该会话的问答、源码快照和笔记。
6. 刷新或重启后恢复保存的文件与行号，下载包含笔记和进度的 Markdown。

一个会话固定一个 commit。追加文件使用相同版本，载入最新版本创建新会话。整仓读取通过 GitHub 固定版本 ZIP 快照完成，逐文件校验 Git blob SHA，不执行仓库代码；支持 Python、TypeScript、JavaScript 等源码及常用文档/配置。跳过二进制、构建产物、符号链接、子模块、非 UTF-8 与超过 4 MiB 的文件，并显示跳过清单。每会话最多 100,000 文件、256 MiB 文本。问答仍只发送检索后的至多 10 个片段、28,000 字符，不把整仓直接发给模型。

已保存的源码阅读、会话记录和导出不访问 GitHub 或模型。桌面源码与回答并排，历史可收起；手机在资料/问答间切换。阅读位置防抖保存，关闭页面前稍等片刻；切换页签会尝试保存待处理的位置。

最后一轮回答下可点击“重新生成回答”。新回答校验成功后保存为新版本，旧版及其引用仍可用“上一版 / 下一版”查看；失败保留原回答，可手动重试。查看旧版不改变后续对话：追问和 Markdown 导出始终使用最新版，导出注明版本号。真实模式重新生成会产生模型接口费用；离线样例可能生成相同内容。

更新代码并重新构建前端后需重启服务。启动时自动为旧回答补充第 1 版；原消息、会话与文件不删除。数据库位于 `data/live/sessions.sqlite3` 或 `data/offline/sessions.sqlite3`，升级前可先备份。

每版回答下可展开“检索与用量”，查看片段数量、实际上下文字符数、调用次数和服务商返回的输入/输出/缓存 Token。没有返回的计数显示“未返回”；不推算接口费用或伪造缓存命中率。明确的问题直接检索；需要消解指代的追问最多增加一次检索词改写。模型错误不自动付费重试。

更新或移动项目之前，用 `.\.venv\Scripts\python.exe backend/scripts/backup_data.py` 做一致性备份，文件保存在被 Git 忽略的 `data/backups`。离线数据加 `--mode offline`。恢复时先停止服务，把当前 `data/live` 整个目录移到其他位置保留，再将所选备份放入新建的 `data/live`，命名为 `sessions.sqlite3` 后启动；不要把旧 WAL 文件与备份混用。

## 开发与测试

```powershell
.\.venv\Scripts\python.exe -m pytest -c backend/pytest.ini backend/tests
cd frontend
npm run build
npx playwright test
```

浏览器测试可以用独立临时数据库，避免改变本机 8000 的学习记录。在另一个终端从项目根目录运行：

```powershell
.venv/Scripts/python.exe backend/scripts/serve_test.py --port 8001
```

然后在 `frontend` 目录执行 `npx playwright test`。默认测试端口为 8001，套件会拒绝真实模型服务；可通过 `YUEMA_TEST_URL` 指定另一个离线测试服务。关闭测试服务后临时数据库被清理。默认使用已安装的 Edge，否则使用 Playwright Chromium（`npx playwright install chromium`）；`YUEMA_BROWSER_PATH` 可显式指定浏览器。

真实端到端验收：`.\.venv\Scripts\python.exe backend/scripts/accept_live.py --live`。该命令显式调用已配置的 GitHub 和聊天模型，每轮最多 8 次模型请求，不自动重试；新建 `data/acceptance/<时间>-<随机编号>` 保存独立数据库及结果，正常学习历史不受影响。流程包含两仓库读取、阅读建议、连续追问、长函数、重新生成、资料缺失、重启与断网导出。答案语义仍需对照记录中的源码检查。

开发时后端用上述脚本启动，前端 `npm run dev`（127.0.0.1:5173）代理 `/api` 到后端8000端口。

## 代码阅读顺序

- `backend/app/github.py`：URL → 固定版本 → 目录 → 读取文本。
- `backend/app/retrieval.py`：带行号分块、限定符号优先、函数续片和调用目标补充。
- `backend/app/python_graph.py`：已读取 Python 文件间的一层调用定位，处理绝对/相对导入、别名、src 布局和有界重导出；不执行代码。
- `backend/app/model.py`：Prompt → LangChain → 模型结果 → 引用校验。
- `backend/app/evidence.py`：逐句引用和代码标识覆盖检查；语义正确性另外按固定问题对照源码。
- `backend/app/main.py`、`db.py`：任务执行、事务、恢复、导出；设置、学习和任务路由分别在 `settings_api.py`、`learning_api.py`、`tasks_api.py`。
- `frontend/src/components`：模型、源码、文件、消息、历史、笔记和输入框；`hooks` 管理任务轮询和会话恢复。

需求见 [需求说明](docs/requirements-baseline-v0.1.md)，接口和模块见 [设计说明](docs/design.md)。

复核方法与实际结果见 [检索及引用回归记录](docs/testing/2026-09-18-review.md)，固定问题见 [schedule 问题集](docs/testing/schedule-questions.json)。

最新正常版启动及 gpt-6.1-sol 真实问答验收见 [2026-10-22 实际使用记录](docs/testing/2026-10-22-local-use.md)。工作台回归见 [2026-10-17 测试记录](docs/testing/2026-10-17-workbench.md)，历史真实验收见 [2026-09-25 测试记录](docs/testing/2026-09-25-local-release.md)。

可选的 [FTS5/符号索引](docs/retrieval-index.md)、[只读 Agent](docs/readonly-agent.md) 以及 [compact 索引存储实验和原始报告](evaluation/compact-index/README.md) 已同步。默认仍使用现有检索问答流程；通过环境变量单独启用索引和 Agent，compact 的 contentless/compressed 模式保持为独立实验 API。
