# 固定改动审阅案例

`cases.json` 包含 10 个人工构造的 Python 和 TypeScript 改动，覆盖返回结构变化、调用方遗漏、空值和正常修改。开发组和验收组在 `freeze.json` 中固定。预期结论用于核对结果。

在仓库根目录准备固定工作树和快照。

```powershell
.\.venv\Scripts\python.exe evaluation/review/run.py --strategy direct --split development
.\.venv\Scripts\python.exe evaluation/review/run.py --strategy crossfile --split acceptance
```

生成文件存入 Git 忽略的 `data/acceptance/` 下。指定 `--live` 才会使用已配置的模型接口。用 `--max-requests` 限定本次真实调用数。

`missing-user.json` 和 `pagination-end-exclusive.json` 是后端复查与模型接口回归的合成样例。
