---
name: adapter-bootstrap
description: >-
  接入新的业务流程，边跑边记生成或更新本地适配层。用户说「接入」「新业务」
  「第一次造 X」「打通这个流程」时使用。产出 adapter.yaml 与 pitfalls.md。
---

# 适配层接入

## 适用场景

- 新业务首次造数
- 现有业务新增步骤，或修正已知失败原因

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

1. 确认第 0 步 `project.py show --json` 给出的 `key`、`<assets>`、`<local>`、`<workspace>`
2. 收集：接口地址、认证方式、目标状态
3. 逐项确认：字段映射、枚举取值、异步时序
4. 读 `<TOOLS_DIR>/skills/_references/adapter-contract.md` 与 `<assets>/pitfalls.md`

## 路径

`<TOOLS_DIR>` 按第 0 步解析。其余路径由第 0 步 `project.py show --json` 得到：

- `<assets>`：当前项目的共享资产目录（`project.py show --json` 的 `assets`；推荐外部资产包 `<assets_dir>/<key>/`，也兼容旧布局 `<仓库>/.data-tools/`），放 `adapter.yaml`、`pitfalls.md`、`scripts/`、模板与示例。
- `<local>`：本机私有目录 `<TOOLS_DIR>/.local/projects/<key>/`，放 `personal.yaml`、`.env`、`.token.json`，不进任何 git。
- `<workspace>`：本机工作副本目录 `<local>/workspaces/<workspace-id>/`，放台账、报告与浏览器运行产物。

## 执行

1. 从 `<TOOLS_DIR>/skills/_TEMPLATE/adapter.example.yaml` 起草 `<assets>/adapter.yaml`
2. 先跑 1 条：`"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/run.py" --entity <业务对象> --count 1`
3. 失败就查接口或问用户，不猜字段
4. 跑通后补 `verify` 段，格式见 `<TOOLS_DIR>/skills/_TEMPLATE/adapter.example.yaml`
5. 每条坑按四段（现象 / 原因 / 绕法 / 适用）追加到 `<assets>/pitfalls.md`；追加前先读现有条目，按「现象」去重
6. 用同一批次号重跑，确认幂等
7. 接入完成后按变量是否密钥更新 `<assets>/.env.example` 或 `<assets>/personal.example.yaml`，只写键名与说明，不写值
8. 共享文件（`<assets>/adapter.yaml`、`<assets>/pitfalls.md`、`<assets>/scripts/` 等）写完后：外部资产包（`assets_source: pack`）由维护人用 `scripts/project.py pack` 打包分发；旧布局 `.data-tools/` 按 `git-workflow` 提交进业务仓库。`<local>/personal.yaml` 与 `<local>/.env` 只在本机，不提交进任何 git 或资产包。`personal.example.yaml`、`.env.example` 属于共享资产，只写键名与说明。

## 失败处理

| 情况 | 动作 |
|---|---|
| 接口返回结构未知 | 打印响应前 500 字符，不猜字段 |
| 枚举取值不明 | 走匹配接口或询问，不硬编码 |
| 连续失败 3 次 | 停下，列出已确认与未确认项 |
| 用户无法提供凭据 | 保留适配层，标记 `<local>/.env` 待填 |
