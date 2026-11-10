# Compact index 附件归档

2026-11-10 将用户提供的源码和实验报告同步到项目。源码基于本仓库 `1251a7a`，新增 FTS5 索引、TypeScript 符号解析、派生索引缓存与有界只读 Agent；compact 存储实验在这些前置改动之上比较三种存储格式。

## 源码和开关

- 项目默认仍为 `RETRIEVAL_BACKEND=legacy`、`ANSWER_STRATEGY=retrieval`。
- `RETRIEVAL_BACKEND=sqlite_fts5` 启用持久索引，应用集成仍使用 baseline/schema 3。
- `SnapshotIndex(path, storage_mode='contentless')` 和 `storage_mode='compressed'` 是独立实验 API，使用 schema 4，不自动迁移现有缓存。
- 只读 Agent 由 `ANSWER_STRATEGY=readonly_agent` 单独启用，真实模式可能增加模型请求；本次同步验证使用模拟模型。
- 依赖、细节见 [索引说明](../../docs/retrieval-index.md)、[compact 实验说明](../../docs/compact-index-experiment.md) 和 [只读 Agent](../../docs/readonly-agent.md)。

## 报告与复现

- [附件原始报告](benchmark-run/REPORT.md)：Linux 环境下的全语料存储比较和限制。
- [原始复现说明](benchmark-run/REPRODUCE.md)：所需语料包、目录结构和命令。
- `benchmark-run/results/`、`summary.json`、`cold-probes.jsonl` 保存附件原始测量；`baseline/backend/` 保存原始基线代码，未按当前实现重写。
- `benchmark-run/corpus/corpus-manifest.json` 保存固定版本的文件清单和 Git blob 校验值，不包含完整源码快照或生成的数据库。
- `input-manifest.json` 保存本次两个输入附件的 SHA-256，便于核对来源。

报告数据是附件提供的历史实验结果，不是本机重新跑出的性能数字。`harness.py` 和 `cold_probe.py` 使用 Linux 的 `resource`、`/proc`，复现请使用 Linux/WSL；独立全量复现还需要原说明中的 `full-corpus-evaluation.zip`，该文件不在本次两个附件中。

按原始复现结构运行时，将报告目录作为工作根目录，准备 `compact_source/` 指向本项目源码，按 `REPRODUCE.md` 恢复语料。Linux 下可使用符号链接，或对 `harness.py` 显式传入 `--repo`。`corpus/build_snapshot.py` 中的 `/workspace/...` 是原实验路径，按本机固定版本仓库路径调整后再使用；原脚本留档不作静默替换。

质量结论仅限这批复用问题的检索范围与顺序对比；未测量真实回答语义、拒答正确性或端到端模型耗时。索引体积减少也不等于同等比例的内存节省。
