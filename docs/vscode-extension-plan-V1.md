# 阅码 VS Code 扩展方案 V1

2026-11-21。针对本机的个人提交前审阅。本次真实试用（本机记录）

个人开发者可以编写 VS Code 扩展，也可以打出 `.vsix` 包在自己的电脑安装或发给试用者。公开分发时，用 Microsoft 账号在 Visual Studio Marketplace 登记发布者，扩展的 `package.json` 填相同的发布者 ID，再走官方发布流程。[打包和本机安装](https://code.visualstudio.com/api/working-with-extensions/publishing-extension#packaging-extensions) · [创建发布者](https://code.visualstudio.com/api/working-with-extensions/publishing-extension#create-a-publisher)

## 第一版只做一个入口

在 VS Code 命令面板加「阅码：审阅本地改动」。用户打开本地 Git 工作区，选目录和范围，插件生成阅码的预览链接。用户在已熟悉的阅码界面查看差异、发起模型审阅和复查。这样可以先验证编辑器里的入口能不能减少打开浏览器、输入路径、重新选择项目这几步。模型调用、固定源码、历史及复查仍由阅码服务处理。

| 扩展步骤 | 复用阅码的行为 |
| --- | --- |
| 选择目录与范围 | 从 VS Code 的本地工作区取目录。多目录时让用户选择。首版提供工作区和暂存区。 |
| 检查本机服务 | 调用 `GET /api/health`。在阅码服务可用时继续。服务未启动时显示可操作的提醒。 |
| 预览改动 | 调用 `POST /api/reviews/preview`，传选定的 `repo_path`、`scope` 和取证模式。此步固定快照。 |
| 打开审阅 | 取返回的快照 ID，用 `vscode.env.openExternal` 打开阅码的 `/#review/preview/<快照ID>`。用户在页面确认范围后自行发起模型审阅。 |

首版面向本机桌面上的可信工作区。扩展连接本机阅码服务，仓库路径由用户选定。代码、模型设置和历史留在现有服务中。开发时可用 `capabilities.untrustedWorkspaces` 约束不可信工作区里的命令运行。[命令 API](https://code.visualstudio.com/api/extension-guides/command#creating-new-commands) · [打开外部链接](https://code.visualstudio.com/api/references/vscode-api#env.openExternal) · [工作区信任](https://code.visualstudio.com/api/extension-guides/workspace-trust)

## 开发与试用

1. 用官方生成器创建 TypeScript 扩展骨架。在 `package.json` 声明命令，在 `activate()` 中用 `vscode.commands.registerCommand` 注册处理函数。[首个扩展教程](https://code.visualstudio.com/api/get-started/your-first-extension)
2. 按 F5 打开扩展开发窗口，用一条本地 Git 改动跑完「命令 → 选范围 → 阅码预览」。验收至少核对工作区和暂存区各选中了正确版本，服务关闭时也能说明原因。在两次真实提交前使用此入口，记录省去了哪些操作。
3. 用 `vsce package` 生成 `.vsix`，从 VS Code 的扩展面板选「Install from VSIX」安装试用。公开发布再确定发布者与身份验证。官方已公布全局 PAT 在 2026-12-01 退役，公开分发时优先按官方当前推荐的可信发布方式配置。[官方发布与认证](https://code.visualstudio.com/api/working-with-extensions/publishing-extension)

## 什么时候把意见放回编辑器

等试用记录显示来回切窗口是常见卡点，再在侧栏显示意见和复查记录。点源码时，按 `review_id`、文件路径和旧新侧从阅码取对应快照，使用 `TextDocumentContentProvider` 在编辑器打开只读文档，定位到保存的行号。这样即使用户随后改了同一个文件，历史意见仍能打开原代码。[VS Code 只读虚拟文档](https://code.visualstudio.com/api/extension-guides/virtual-documents)

当前产品优先项来自真实试用。先补用户自己发现问题后能记录并复查的入口。扩展 V1 接入现有预览流程，完成本机安装与使用观察后再考虑公开分发。
