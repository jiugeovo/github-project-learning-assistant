# 鉴微的架构与 Agent 能力对照

2026-11-26，依据公开源码整理。对应的 VS Code 插件版本为 [0.4.3](../vscode-extension/package.json#L5)。

[DeepSeek Harness 的执行流程及对鉴微的具体借鉴](dsh-architecture-reference-V1.md)

**鉴微在正式审阅中提供了可选的只读 Agent。** 默认 M2 由程序预选跨文件证据。选择 M3 后，模型读到一个函数时还可以继续查谁调用它、谁使用它写入的数据。源码问答另有独立的实验工具循环。[问答的工具循环](../backend/app/readonly_agent.py#L191) · [正式审阅的模型调用](../backend/app/review.py#L229)

## 系统架构

```mermaid
flowchart TD
    web["浏览器工作台"] -->|本机 HTTP| api["FastAPI 应用"]
    ide["VS Code 侧栏"] -->|扩展转发| api
    api --> project["项目服务 ProjectService"]
    api --> review["审阅服务 ReviewService"]
    project <--> db[("SQLite · 源码、对话、任务、审阅与记忆")]
    review <--> db
    project --> chat["开发对话 · 当前问题、近期结论和引用"]
    chat --> compatible
    chat --> plan["ChatGPT 套餐模型"]
    project -->|阅读路径| compatible["OpenAI 兼容模型"]
    project -.-> agent["实验问答 · 只读工具循环"]
    agent --> compatible
    chat -->|需要新证据| lookup["检索本次快照"]
    lookup --> chat
    review -->|M1 或 M2| compatible
    review -->|M1 或 M2| plan
    review --> auditAgent["M3 · 搜索或读取审阅快照"]
    auditAgent -->|每次取证检查通过，按序保存位置| db
    auditAgent --> compatible
    auditAgent --> plan
```

虚线表示已经实现、配置后才进入的实验问答分支。

第一次发送消息创建对话，仓库快照可以随后绑定。查代码和整理发言使用同一套答复指令。已核对的引用随近期记录带入，服务端区分各轮来源编号并保留原位置。确实需要新证据时，再把检索到的片段交给模型。[统一提示词与历史引用](../backend/app/conversation.py) · [答复流程](../backend/app/model.py)

M3 每完成一次取证就把序号和位置写入本机 SQLite。审阅结果页据此显示进度，用户可以在等待模型时点开源码。若最终判定完成，终态记录接管完整步骤。若判定超时或服务中断，重新打开时仍可读取已保存的步骤及原快照。[取证与输入检查](../backend/app/review_exploration.py#L155) · [逐步保存与结果交接](../backend/app/review_store.py#L122)

- **入口。** Web 和 VS Code 共用 React / TypeScript 工作台，项目对话与独立的历史审阅入口复用审阅界面。浏览器直接请求本机 API，侧栏通过扩展宿主转发。插件默认启动自己的 Python 服务，也可以连接已有的 Web 后端。连接同一后端时，两端查看的是同一份对话和审阅记录。[前端入口](../frontend/src/App.tsx#L18) · [前端请求](../frontend/src/workbenchHost.ts#L71) · [插件连接逻辑](../vscode-extension/backend.js#L79)
- **代码来源。** 项目服务把公开 GitHub 仓库固定到一次提交，或读取本地 Git 当前提交中的可读文件。审阅服务另取用户选定的工作区、暂存区或分支差异。这样，即使文件后来又改过，旧意见仍能打开当时那一版源码。[GitHub 提交定位](../backend/app/github.py#L196) · [本地项目读取](../backend/app/local_repository.py#L180) · [审阅快照](../backend/app/local_repository.py#L215)
- **执行和保存。** FastAPI 装配项目、审阅、模型设置等接口。两个业务服务共用后台任务执行器。SQLite 保存源码、消息、回答版本、任务状态、审阅快照、意见和项目记忆。阅读进度与笔记也在本机保存。前端跟踪任务状态，显示结果和可点击的来源。[应用装配](../backend/app/application.py#L28) · [任务执行器](../backend/app/jobs.py#L10) · [会话存储](../backend/app/db.py#L20) · [审阅存储](../backend/app/review_store.py#L29)
- **模型和输入。** 兼容模型通过 LangChain 客户端调用，ChatGPT 套餐用已授权账号调用 Responses API。正式审阅和套餐问答在发送前检查实际材料里可识别的凭证。离线模式用模拟回答演练流程。[兼容模型客户端](../backend/app/model_client.py#L55) · [套餐客户端](../backend/app/chatgpt_responses.py#L22) · [输入检查](../backend/app/review_guard.py#L85)

## 四条实际执行路径

| 你做的事 | 鉴微实际怎么处理 |
| --- | --- |
| 问“这个函数怎么工作”，接着要组会发言 | 已定位的文件或符号可以直接给模型。已有讨论可供整理时，助手可用历史引用直接出稿，也可请求补查固定快照。两次机会使用相同的答复指令。默认本地关键词检索，可配置 SQLite FTS5。兼容模型和 ChatGPT 套餐共用这条流程。[答复与引用校验](../backend/app/model.py) · [检索配置](../backend/app/config.py#L55) |
| 用实验 Agent 查源码 | Web 后端配置 `ANSWER_STRATEGY=readonly_agent` 后，兼容模型可以逐轮选择列目录、搜索、按行读取或结束。后端执行获准的动作，把结果交回模型。最终答案只引用按行读到的源码。最多 4 次工具调用，整轮最多 120 秒。VS Code 自启服务使用默认问答策略，连接共享后端时沿用该后端的配置。[策略选择](../backend/app/application.py#L34) · [插件自启配置](../backend/serve_editor.py#L43) · [工具与循环](../backend/app/readonly_agent.py#L166) |
| 点“审阅改动” | 后端先固定 Git 改动并分批。M1 使用差异和邻近源码，M2 在预览时补充定义、调用方和测试等证据，每批调用模型一次。M3 以这些材料起步，模型最多再作两轮取证决策，连同最终判定最多 3 次请求。补读结果带版本侧、路径和行号，正式意见仍须定位到实际修改行。[预览与启动](../backend/app/review_service.py#L23) · [跨文件取证](../backend/app/review_context.py#L10) · [快照补读](../backend/app/review_exploration.py#L128) |
| 从原意见复查或记到项目 | 复查会按原 Git 范围抓取新快照，展示两次代码供核对。用户可以补人工意见、记录修复结论，或把确认过的误报和复查经验记到项目。系统按项目、文件和符号匹配，预览候选和理由。开启“参考项目记忆”后，每批最多带入 3 条，分别关联到本次证据。[复查对照](../backend/app/review_service.py#L109) · [人工发现](../backend/app/review_store.py#L179) · [记忆匹配](../backend/app/review_memory.py#L87) |

问答可为已导入的固定源码保存派生索引。审阅的临时索引在预览后释放。M2 保存变更文件及选中的关联文件；M3 另保存读取预算内捕获的目标版本源码，已存入变更文件的目标内容只保存一份。之后的补读从同一快照取值。[问答索引存储](../backend/app/db.py#L23) · [审阅快照保留范围](../backend/app/review_context.py#L11)

## 与常见的工具型 Agent 对照

这里用**单个模型能自主调用工具的 Agent**作参照。用户给出目标，模型决定先查什么。程序执行工具，把结果交还给模型，供它决定继续查还是交结果。鉴微的任务是核对代码，只开放读取源码的工具就可以形成这样的循环。[Anthropic 对工作流和 Agent 的区分](https://www.anthropic.com/research/building-effective-agents) · [OpenAI 的 Agent 运行循环](https://openai.github.io/openai-agents-python/running_agents/)

```mermaid
flowchart LR
    goal["用户给出目标"] --> choose{"模型决定下一步"}
    choose -->|需要补读| tool["程序校验并执行工具"]
    tool -->|返回证据或错误| choose
    choose -->|可以交付| done["给出结论或说明证据不足"]
    tool -->|达到运行预算| done
```

| 工具型 Agent 的参照能力 | 鉴微已有的基础 | 正式审阅的实现与后续验证 |
| --- | --- | --- |
| 按目标决定下一步 | 用户指定仓库、改动范围、批次和关注点。问答和 M3 审阅分别有取证策略。 | M3 模型按需选择搜索、读行或结束。大仓库中能否稳定找对读写端，仍需用新案例验证。 |
| 执行工具并读回结果 | 只读工具有白名单、参数检查和结果回传。 | 补读绑定本次审阅快照的路径、版本侧和绝对行号，每条新增证据分配 R 编号。结果页可点回原处。[快照工具](../backend/app/review_exploration.py#L73) |
| 停止、留证和控制成本 | 问答与审阅均能保存调用记录。 | M3 最多 4 个工具动作、3 次模型请求，总时限使用设置的模型超时。每轮检查新增材料，保存停止原因，缺少依据时显示“证据不足”。[审阅过程](../backend/app/review.py#L237) |
| 复用项目历史经验（扩展） | 记忆已能跨对话命中，并要求模型引用本次源码解释它是否适用。 | 优先验证模型能否分清“过去怎样触发”“修复靠什么保护”和“这次实际走到哪一行”。[记忆核对规则](../backend/app/review.py#L125) |
| 用实际行为验收（扩展） | 产品已有人工意见、两版源码和复查结论。学习区的预测练习展示固定案例的轨迹。浏览器复现与回归用例另有验证记录。 | “写代码前检查任务”和“从原意见重跑旧案例”是待做的产品功能。需要把期望行为、关联用例和两版实测结果连到同一条记录。[固定练习](../frontend/src/features/learning/exercises/PredictionExercise.tsx#L130) · 已有复现实例（本机记录） |

如果目标扩大到让 Agent 亲自修改项目，还要设计文件编辑、运行项目命令、确认和撤销变更的权限。这超出了目前“提交前核对改动”的产品目标。[当前产品定位](product-requirements-V1.md)

## 先补哪一块

1. **先判断漏报是不是少了一段代码。** 用现有缺陷版和修复版，标出判断所必需的行，检查它们是否已经进入 M2 输入。“查不到用户”的四组对照里，模型找到了绕过判空的报错路径，却把两版的历史修复适用标签判反。这个例子更适合先改记忆表述。另选一个确实缺少调用方证据的例子，检验主动补读。四组实测（本机记录） · [审阅对照计划](personal-code-review-plan.md)
2. **继续评估已接入的 M3。** 在“新答案消失”的限定材料上，模型补到界面读取逻辑后，准确分开了缺陷版和修复版。下一步用其他真实改动检查完整快照下的发现率、误报和费用。真实验收与同证据对照（本机记录）
3. **把一个已证实的问题接到可重跑的检查。** 在“新答案消失”这次真实试用中，Qwen 给出 0 条意见。浏览器按相同顺序操作，旧版最终只显示 1 个答案，修复版显示 2 个。第一步可以从原意见启动这条已有检查，并把实测结果存回该记录。下一次任务涉及会话刷新时，再把“旧请求晚到也应保留新答案”带入写代码前的验收条件。缺陷版与修复版结果（本机记录）

**预算口径。** 只读问答最多用 4 次模型请求规划动作，有读到源码证据时再用 1 次请求生成答案。旧实验说明仍写着单次固定 1,800 个输出 Token，目前兼容模型客户端读取可选的输出上限，默认留空。[旧实验说明](readonly-agent.md) · [当前模型设置](../backend/app/config.py#L37) · [实际调用参数](../backend/app/model_client.py#L41)

本次核对运行了仓库已有的模拟用例。模型替身依次选择列目录、搜索、按行读取和结束，最终回答引用了该提交里的源码。用例通过，验证了这条工具循环及引用校验的接线。[可复核用例](../backend/tests/test_readonly_agent.py#L65)
