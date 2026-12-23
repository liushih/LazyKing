---
name: data-gen-core
description: >-
  按项目业务流程批量生成合规测试数据。用户说「造 N 条/张 <业务对象>」
  「批量生成测试数据」「压测数据」「补数据」时使用。执行前必须读取本地适配层；
  没有适配层时必须转 adapter-bootstrap，不允许现场推导。
---

# 批量造数

## 适用场景

- 造数：造、生成、批量、压测数据、补数据
- 用户给出业务对象与数量，例如「造 100 张提货单」

不适用：

- 新业务首次接入 → 先用 `adapter-bootstrap`
- 只查询、不产生数据 → 用 `db-access`

## 第 0 步：环境检查

1. 解析 `<TOOLS_DIR>`：安装时已替换为实际路径就直接用；仍是字面占位符时（插件市场/Codex 全局块），按 `DATA_TOOLS_DIR` 环境变量 > `<TOOLS_DIR>/.local/config.yaml` 的 `tools_dir` 解析；仍找不到就提示先运行 LazyKing 的 `setup.ps1`，不向上查找 `data-tools/`。
2. 解释器优先 `<TOOLS_DIR>/.venv/Scripts/python.exe`（Windows）或 `<TOOLS_DIR>/.venv/bin/python`（POSIX）。
3. 没有 venv 时检查 `py -3.11 --version` / `py -3 --version` / `python --version` / `python3 --version`，要求 Python 3.11+。
4. 都没有或版本过低：提示用户到 https://www.python.org/downloads/ 下载安装 Python 3.11+，勾选 Add to PATH；停止，不代装。
5. 有 Python 但没 venv：运行 `<TOOLS_DIR>/bootstrap.ps1`（不再创建项目目录）。
6. 运行 `<TOOLS_DIR>/update.ps1 -CheckOnly -Quiet`；有新版本按现有话术询问是否更新；更新只刷新全局工具，不提交任何业务仓库文件。
7. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" show --json` 取得 `key`、`assets`、`local`、`workspace`；失败按报错引导（不在 git 仓库/缺 remote 用 `--project <key>` 或补 remote）。

## 前置检查

0. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/config.py" check --capability adapter`。有缺失时用 `project-setup` 补齐；不现场猜个人值，不修改共享 yaml；密钥只提示用户在自己的终端运行 `set-secret`。

1. 读 `<assets>/adapter.yaml`
2. `entities` 中存在对应业务对象
3. `<local>/.env` 含 `envs.dev` 引用的全部变量
4. 读 `<assets>/pitfalls.md`，记下与本业务对象相关的坑
5. 确认目标环境；用户未说明时问一次

任一项缺失就停止执行并说明缺什么。
**没有适配层时必须转 `adapter-bootstrap`，不允许现场推导。**

## 路径

`<TOOLS_DIR>` 按第 0 步解析。`<assets>`、`<local>`、`<workspace>` 由第 0 步 `project.py show --json` 得到：`<assets>` 是当前项目的共享资产目录（`project.py show --json` 的 `assets`；外部资产包 `<assets_dir>/<key>/` 或旧布局 `<仓库>/.data-tools/`），`assets_source` 为 `pack` 或 `repo`；`<local>` 是本机私有目录 `<TOOLS_DIR>/.local/projects/<key>/`（`personal.yaml`、`.env`、`.token.json`，不进任何 git）；`<workspace>` 是 `<local>/workspaces/<workspace-id>/`（台账、报告、运行状态）。

规则细节按需读取：`<TOOLS_DIR>/skills/_references/adapter-contract.md`（字段与步骤写法）、`runtime-contract.md`（占位符、重试、verify）。

## 执行

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/run.py" --entity <业务对象> --count <数量> --workers 5 [--run-id <批次号>] [--env dev]
```

- 台账：`<workspace>/ledger.csv`
- 断点续跑：同一 `--run-id` 重跑会跳过已完成
- 验证：适配层 `verify` 段由 `run.py` 自动执行，未通过计入 failed

## 失败处理

| 情况 | 动作 |
|---|---|
| 无 `adapter.yaml` | 停，转 `adapter-bootstrap` |
| 业务对象不存在 | 列出可选项并询问 |
| `<local>/.env` 缺键 | 报键名，引导录入 |
| 认证失败 | 指向 `<local>` 凭据位置，不盲目重试 |
| 业务接口报错 | **先查 `<assets>/pitfalls.md`** 有无同现象；命中就按绕法走，不重新试错 |
| 网络超时 | 写请求不自动重试；读请求重试 2 次，仍失败则停 |
| 批量部分失败 | 报告 done / failed，给续跑命令，不报成功 |
| 出现新坑 | 按四段（现象 / 原因 / 绕法 / 适用）追加到 `<assets>/pitfalls.md`，追加前按「现象」去重 |
