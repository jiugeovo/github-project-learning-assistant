# DeepSeek Harness 的架构与鉴微可以借鉴的做法

2026-11-26。DSH 指 DeepSeek AI 的开源项目 `deepseek-ai/deepseek-harness`。本次沿上游提交 `4b399c39` 走读，CLI 包版本为 `0.2.3-alpha.2`。鉴微以前用于检索评测的快照是 `22ddee37`。下文的 DSH 源码链接均固定在本次核对的提交。[上游提交](https://github.com/deepseek-ai/deepseek-harness/commit/4b399c39a6d1479cd84ca591b4d7c88e24d38a96) · [CLI 清单](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/apps/cli/package.json#L4) · [鉴微的历史评测样本](../evaluation/README.md)

## 一轮任务怎么跑

DSH 用 Cordis 组装插件。模型适配器、工具注册表、会话日志，甚至负责安排下一步的循环本身，都通过插件提供服务。启动配置（profile）决定加载哪些组合包。例如，常规 Web 和 headless 配置共用 `dsh-base`，前者加上网页入口，后者提供一次性任务入口。[架构说明](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/docs/architecture.zh.md#L7) · [基础组合包](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/packages/bundle/base/package.json#L35)

在 DSH 里，一项可替换能力由**接口约定、提供方和使用方**共同完成。以鉴微的源码读取为例，接口约定要读哪个快照、哪一侧的哪些行。取证模块从固定源码取出文本，模型和界面用同一组位置核对证据。这样以后调整检索方式，旧意见仍有稳定的源码入口。[DSH 的能力接口](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/docs/architecture.zh.md#L144) · [鉴微的快照读取](../backend/app/review_source.py#L20)

```mermaid
flowchart TD
    input["用户输入"] --> step["Agent 循环领取输入，确定本步模型和可用工具"]
    step --> model["组装上下文并请求模型"]
    model --> decision{"模型是否请求工具"}
    decision -->|请求工具| tool["工具层检查并执行，返回结果"]
    tool -->|结果进入下一步| step
    decision -->|工作完成且无待处理输入| finish["结束本轮，记录结束原因"]
    step -.-> log["会话事件按发生顺序追加"]
    tool -.-> log
    finish -.-> log
    log --> view["还原界面状态和模型可见历史"]
```

一次用户任务可以有多个步骤。每步开始时，循环确定模型和本步可用的工具，然后组装请求。模型返回工具调用时，工具层按这一步确定的范围处理，在执行前检查策略，执行后处理结果。循环拿到结果后再判断是否继续。工具的准入规则、具体执行与界面展示都有明确的归属。[步骤准备](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/packages/core/agent-loop/src/agent.ts#L289) · [工具调用与续跑](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/packages/core/agent-loop/src/agent.ts#L576) · [执行前后处理](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/packages/core/tools/src/pipeline.ts#L191)

## 哪些地方值得借

| DSH 的做法 | 鉴微 0.3.7 的实际情况 | 我的建议 |
| --- | --- | --- |
| **把发生过的事按顺序记下来。** 会话给事件分配连续的序号，持久化插件分批写盘。工具调用、结果和步骤结束有记录，流式文字另有实时通知。恢复时可利用已经落盘的部分识别中断。[事件提交](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/packages/core/session/src/index.ts#L589) · [失败步骤收尾](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/packages/core/agent-loop/src/agent.ts#L370) · [持久化与中断恢复](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/docs/subsystems/persistence.zh.md#L104) | M3 已经生成动作、来源编号和行号，当前先积存在内存里。最终判定成功后，审阅服务才将整份结果写入 SQLite。[取证记录](../backend/app/review_exploration.py#L128) · [审阅保存](../backend/app/review_service.py#L86) | **优先逐步保存已完成的补读。** 给每个动作附上审阅 ID、顺序号、快照、修改前后哪一侧、文件和行段。界面沿用现有的“取证记录”。 |
| **模型提出动作，工具层决定怎样执行。** 同一批工具调用沿统一的执行通道经过检查，再把结果交回循环。[工具执行](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/packages/core/agent-loop/src/agent.ts#L580) · [工具策略](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/packages/core/tools/src/pipeline.ts#L200) | 鉴微已有搜索、按行读取、固定快照边界和发送前的敏感内容检查。最多两轮取证、四个动作。[快照工具](../backend/app/review_exploration.py#L73) · [发送前检查](../backend/app/review_exploration.py#L141) | 以后增加第三种工具时，沿用同一套参数、快照范围和返回证据约定。现在的两个只读工具可以继续由现有 Python 模块管理。 |
| **从日志派生不同视图，并按压力压缩模型上下文。** 界面可以从已提交事件还原状态。达到上下文阈值时，压缩器先尝试已配置的工具结果裁剪，再按保留策略选择可摘要的历史区间。[会话日志与视图](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/docs/architecture.zh.md#L132) · [压缩实现](https://github.com/deepseek-ai/deepseek-harness/blob/4b399c39a6d1479cd84ca591b4d7c88e24d38a96/packages/compaction/compaction-basic/src/index.ts#L355) | 鉴微已保留固定源码。M3 的最终判定需要能打开的原文证据和行号，单批最多三次模型请求。[M3 调用路径](../backend/app/review.py#L237) | 长对话出现实际上下文压力时，再量化压缩收益。可以先缩短重复说明，保留快照、证据编号与用户确认的结论，最终仍能按编号查回原文。 |

## 为什么先做补读记录

在鉴微 0.3.7 上，用临时 SQLite 和模型替身先读取 `sum.py` 第 1–2 行，得到证据 `R1`，然后让最终判定返回模拟超时。重新打开审阅时，能查到失败状态、`model_timeout` 和原始快照。数据库中的结果字段为 `null`，已生成的 `R1` 只留在那次运行的内存里。[失败状态写入](../backend/app/jobs.py#L32)

0.3.8 在每次搜索或读行通过敏感内容检查后，按「审阅 ID、动作序号」向 SQLite 追加记录。搜索记录版本侧和匹配数，成功读行记录证据编号、版本侧、文件和行段。审阅 ID 已经指向固定快照，打开证据时按这个关系取回原文。成功写入最终结果时，同一事务释放临时步骤。失败或中断的审阅保留这些步骤。旧成功记录继续从其原有结果读取。[取证检查](../backend/app/review_exploration.py#L155) · [SQLite 读写](../backend/app/review_store.py#L122)

对应的回归用例从预览和审阅接口启动，以模型替身模拟最终判定超时和服务中断，再重开同一数据库。浏览器用例在工作区文件已改写的情况下，连续刷新两次，再点 `R1` 核对高亮行和快照指纹。[后端回归](../backend/tests/test_review_source_tools.py) · [界面回归](../frontend/e2e/code-review.spec.ts)
