# Compact index 附件同步验证

日期：2026-11-10（Asia/Shanghai）。用户要求将源码和基准报告附件同步到现有项目及 GitHub。

## 范围与来源

- 同步起点为 `1251a7a1e581c4a8e2b9ab9666bf7b223a16531e`，远端 main 核对一致，工作区原先干净。
- 源码附件带入72个新增/变化文件，包含 FTS5 索引、TypeScript 符号解析、派生缓存、只读 Agent、三种索引存储模式及评测材料。与附件一致的既有文件不覆盖。
- 报告原文、原始 JSON、清单、原基线源码和脚本归档于 `evaluation/compact-index/`。原始基线索引文件与源码包的 `retrieval_index_baseline.py` 字节一致，两个输入附件的 SHA-256 已记录。
- 默认仍使用 legacy 检索及 retrieval 回答策略；启用 FTS5 时，应用集成仍使用 baseline/schema 3。contentless/compressed 为独立实验模式，未迁移真实库或切换本地配置。

## 本地验证

- 安装附件要求的固定依赖：tree-sitter 0.25.2、tree-sitter-typescript 0.23.2。Python 3.12、SQLite 3.45.3，FTS5 可用。
- 受影响的索引/TypeScript/compact/缓存/Agent/API/Store测试250项通过。
- 评测指标最初出现一项 Windows 默认 GBK 读取 UTF-8 中文 JSON 失败；只为 `evaluation/benchmark.py` 的 JSON 读写补上显式 UTF-8，随后10项评测指标检查全部通过。未重复执行前述后端检查，未运行无改动前端的全量测试。
- 运行小语料评测 CLI 一次，10题输入校验、legacy/index 两种路径及 UTF-8 结果导出成功；该次运行只验证入口，不当作全量性能对比。
- 将真实历史数据库用 SQLite backup API 复制到隔离目录，仅在副本初始化新 Store。1个会话、18,840个文件、2条消息、2个答案版本、1条学习状态和13个任务的数量保持一致；默认未创建检索索引。原库仅以只读方式打开。
- 输入和待发布文件的凭证扫描无命中；目录清单中6处字符串匹配来自标识符中间的 `sk-` 子串，核对均为公开源码路径。`.env`、模型配置、数据库及导入暂存均保持 Git 忽略。
- 没有真实模型调用，没有重新运行完整大语料性能实验，也未重启或发布本机服务。

本地原始验证结果位于 Git 忽略的 `data/imports/2026-11-10-compact-index/validation/`。附件解包内容保存在同级的 `source/` 和 `report/`；原下载文件不变。

## 报告使用边界

附件中的421项全后端通过记录、550.15/410.16/239.70 MiB等性能数字来自原 Linux 环境，不是本次 Windows 验证。报告复用10个开发问题和8个历史冻结问题，只证明这些问题的检索结果对比，不证明真实回答语义或模型延迟。

全量性能复现还需要原报告提到的 `full-corpus-evaluation.zip`，本次两个附件未包含完整语料。原复现脚本使用 Linux `resource` 和 `/proc`，并保留原工作区路径；已在归档说明中明确，不为同步任务扩展跨平台测速或下载缺失语料。
