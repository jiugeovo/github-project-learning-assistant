# 鉴微项目交接

2026-11-27，版本 0.4.3。

鉴微提供本机 Web 工作台和 VS Code 插件。在同一个开发对话里阅读固定版本的源码、提问、审阅 Git 改动并复查修复。答复引用和补读记录可以打开原快照。会话、项目记忆和审阅状态储存在本机。

- [启动、模型配置和本地验证](../README.md)
- [架构和请求流程](architecture-agent-comparison-V1.md)
- [VS Code 构建与使用](../vscode-extension/README.md)
- [可复现的合成审阅案例](../evaluation/review/README.md)

## 0.4.3

答复中的修改建议和待核对项各有独立字段。源码事实仍按原片段检查引用。引用校验会跳过 Markdown 清单编号，代码示例里的字面编号也会原样保存。再次引用旧答复时，可以回到原来的源码快照。[引用用例](../backend/tests/test_evidence.py) · [历史引用回归](../backend/tests/test_general_chat.py)
