# 鉴微 V2 全面重构与 VS Code 插件

2026-11-23

V2 把鉴微做成两种入口共用的一套工作台。个人开发者可以从编辑器打开仓库，在一个项目对话里读代码、提问、审阅改动和复查意见。旧历史审阅仍可查看和继续操作。

## 需求与实现

| 使用场景 | 实现 |
| --- | --- |
| 在 VS Code 里打开项目 | 编辑器页签加载本地打包的工作台。单文件夹预填 Git 目录。工作台的审阅走当前项目对话。另有快捷命令为工作区或暂存区生成独立审阅预览。 |
| 从意见回到当时的代码 | 浏览器显示保存的源码，插件还能把同一份快照在编辑器中打开并定位到行号。工作区后来的改动不会改变历史引用。 |
| 模型漏报时补充问题 | 在已完成的原审阅里选择快照和源码行，添加人工意见。改完后从该意见复查并记录结论。 |
| 找回项目对话和完成记录 | 问答、审阅和复查按各自的保存记录恢复。Markdown 导出复用同一接口。项目记忆从独立入口管理。 |
| 选择模型和数据 | 浏览器和插件使用同一模型设置页。插件默认自启独立 Python 服务，也可连接已运行的本机 V2 服务并使用它的数据。 |

## 代码边界

- `backend/app/application.py` 装配 HTTP 接口和业务服务。浏览器从 `backend/app/main.py` 启动，编辑器从 `backend/serve_editor.py` 启动。两者共用项目、审阅、任务、快照和 SQLite 代码。
- `frontend/src/workbenchHost.ts` 统一请求、导航存储、复制和确认。浏览器直接走 HTTP，编辑器通过 VS Code 消息转发到同一套 HTTP 接口。源码定位和导出接到编辑器的只读文档与保存窗口。
- `useLearningSession` 负责接受整条项目对话和局部审阅活动。接受新对话数据时作废此前的审阅活动请求，避免旧响应回来时覆盖刚保存的问答。
- `vscode-extension` 只接编辑器命令、服务启动和原生操作。模型调用、取证、复查和记忆仍由后端处理。插件不会随安装包携带配置、密钥、历史或 Python 环境。

相关接口沿用 [VS Code Webview](https://code.visualstudio.com/api/extension-guides/webview)、[只读虚拟文档](https://code.visualstudio.com/api/extension-guides/virtual-documents) 和 [VSIX](https://code.visualstudio.com/api/working-with-extensions/publishing-extension#packaging-extensions)。

## 安装与打包

安装与配置见 [插件说明](../vscode-extension/README.md)。开发环境已装前端依赖和 `vsce` 时，在仓库运行 `.\vscode-extension\package.ps1`。脚本在 `data/build` 构建并把 `jianwei-vscode-0.2.3.vsix` 写入 `data/releases`。插件后台默认使用自己的 VS Code 用户数据目录。若需共用浏览器历史，设置 `yuema.backendUrl` 指向已经运行的 V2 服务。

## 0.2.0 功能验收

| 验收 | 结果 |
| --- | --- |
| 后端定向用例 | 4 条通过，覆盖对话与导出恢复、问答与审阅关联、人工意见复查和正式审阅的记忆开关。 |
| 浏览器流程 | GitHub 样例学习、本地 Git 问答与审阅通过。延迟旧审阅响应后，新答案继续显示，刷新后两轮问答均可恢复。 |
| Windows VS Code 1.138.0 隔离安装 | 安装实际 VSIX。验证目录预填、本地问答、审阅、添加人工意见、编辑器打开只读快照、复查和 Markdown 保存。快捷预览的工作区包含 `page.py` 和 `users.py`，暂存区只有已暂存的 `users.py`。 |
| 「查不到用户」 | 修改前缺失账号触发 `TypeError`。修复后缺失账号显示“用户不存在”，账号 `ada` 仍显示 “Ada”。从原意见打开的快照继续定位旧代码 `page.py` 第 6 行，复查保存为“已确认修复”。 |
| 包与数据 | 前端生产构建及 VSIX 内容核对通过，包大小约 297 KiB。隔离 SQLite 完整性和外键检查通过。 |

验收期间修复了两处实测问题。VS Code 隐藏启动的 Python 服务调用 Git 时发生管道等待，现由 Git 子进程独立处理输入和输出。项目审阅只处理自身的关闭事件，保存或取消内层人工意见后可以留在原审阅。

本次用固定样例和模拟模型，日常入口的切换可单独进行。前端构建仍提示主脚本超过 Vite 的默认体积阈值，gzip 后约 167 kB。

截图、导出的样例 Markdown 和包含包校验值的 `release-verification.json` 保存在 `data/acceptance/vscode-V2-20261123/`。重构前源文件备份位于 `data/backups/before-vscode-V2-20261123T064251Z/source.zip`。
