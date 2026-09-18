# 阅码 · GitHub 开源项目学习助手

输入公开 Python 仓库，从代码入口开始阅读。支持文件推荐、带源码引用的问答、连续追问、本机历史和 Markdown 导出。

## 本地运行

需要 Python 3.12 和 Node.js 22。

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

## 真实仓库和聊天模型

复制 `.env.example` 为 `.env`，在本地填写 APINebula 聊天接口的 `OPENAI_BASE_URL`、`OPENAI_MODEL`、`OPENAI_API_KEY`。使用聊天模型；模型名以服务商实际提供的名称为准。

GitHub 需要代理时填写 `GITHUB_PROXY=http://127.0.0.1:10808`。可选 `GITHUB_TOKEN` 用于提高 GitHub API 限额，系统仍只读取公开仓库。这些配置不修改系统代理。

```powershell
.\start.ps1
```

未配置模型时可以读取真实仓库和建立文件快照，配置完成并重启服务后再生成阅读建议和问答。真实模式保存至 `data/live`，离线模式保存至 `data/offline`。

## 使用顺序

1. 输入 `https://github.com/dbader/schedule`，预览目录。
2. 调整推荐文件，创建会话。
3. 生成阅读建议，提问“我应该从哪里开始读？”。
4. 继续问“这个函数如何工作？”，点击引用复查源码。
5. 刷新或重启后打开历史继续，下载 Markdown 留存。

一个会话固定一个 commit。追加文件使用相同版本，载入最新版本创建新会话。

## 开发与测试

```powershell
.\.venv\Scripts\python.exe -m pytest -c backend/pytest.ini backend/tests
cd frontend
npm run build
npx playwright test
```

浏览器测试使用本机 8000 的离线服务，需要先在另一个终端运行 `./start.ps1 -Offline`。

开发时后端用上述脚本启动，前端 `npm run dev`（127.0.0.1:5173）代理 `/api` 到后端8000端口。

## 代码阅读顺序

- `backend/app/github.py`：URL → 固定版本 → 目录 → 读取文本。
- `backend/app/retrieval.py`：带行号分块和关键词匹配。
- `backend/app/model.py`：Prompt → LangChain → 模型结果 → 引用校验。
- `backend/app/main.py`、`db.py`：任务、接口、事务、恢复、导出。
- `frontend/src`：页面状态和接口交互。

需求见 [需求说明](docs/requirements-baseline-v0.1.md)，接口和模块见 [设计说明](docs/design.md)。
