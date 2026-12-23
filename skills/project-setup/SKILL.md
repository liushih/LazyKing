---
name: project-setup
description: >-
  初始化个人配置：检查共享配置还缺哪些个人值，问清楚后写入 personal.yaml 与 .env。
  用户说「初始化个人配置」「新同事接入」「配置我的账号」「配一下环境」「个人配置」时使用。
  不现场猜个人值，不修改共享 yaml，密钥只让用户在自己的终端输入。
---

# 个人配置初始化

## 适用场景

- 新同事第一次使用工具包
- 换了机器或重新 clone 了业务仓库
- 某个能力提示缺少个人配置
- 团队共享流程新增了变量，需要补自己的值

不适用：

- 团队共享配置缺失（如没有 `jenkins.yaml`、`adapter.yaml`）→ 交维护人，或用对应技能的首次接入流程
- 造数、查库、Git、报告、浏览器测试的日常操作 → 用对应技能

## 第 0 步：环境检查

1. 解析 `<TOOLS_DIR>`：安装时已替换为实际路径就直接用；仍是字面占位符时（插件市场/Codex 全局块），按 `DATA_TOOLS_DIR` 环境变量 > `<TOOLS_DIR>/.local/config.yaml` 的 `tools_dir` 解析；仍找不到就提示先运行 LazyKing 的 `setup.ps1`，不向上查找 `data-tools/`。
2. 解释器优先 `<TOOLS_DIR>/.venv/Scripts/python.exe`（Windows）或 `<TOOLS_DIR>/.venv/bin/python`（POSIX）。
3. 没有 venv 时检查 `py -3.11 --version` / `py -3 --version` / `python --version` / `python3 --version`，要求 Python 3.11+。
4. 都没有或版本过低：提示用户到 https://www.python.org/downloads/ 下载安装 Python 3.11+，勾选 Add to PATH；停止，不代装。
5. 有 Python 但没 venv：运行 `<TOOLS_DIR>/bootstrap.ps1`（不再创建项目目录）。
6. 运行 `<TOOLS_DIR>/update.ps1 -CheckOnly -Quiet`；有新版本按现有话术询问是否更新；更新只刷新全局工具，不提交任何业务仓库文件。
7. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" show --json` 取得 `key`、`assets`、`local`、`workspace`；失败按报错引导（不在 git 仓库/缺 remote 用 `--project <key>` 或补 remote）。

## 前置检查

1. 确认项目：由当前仓库 git remote 自动识别（第 0 步 `project.py show --json` 的 `key`）；不在 git 仓库或没有可用 remote 时用 `--project <key>` 或补 remote，不猜。
2. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/config.py" check --json`，按能力分组得到缺失与漂移。
3. 询问用户需要哪些能力：造数、查库、Git、Jenkins、报告、浏览器测试。只配置选中的能力。

## 路径

`<TOOLS_DIR>` 按第 0 步解析。`<assets>`、`<local>`、`<workspace>` 由第 0 步 `project.py show --json` 得到：

- `<assets>`：当前项目的共享资产目录（`project.py show --json` 的 `assets`；推荐外部资产包 `<assets_dir>/<key>/`，也兼容旧布局 `<仓库>/.data-tools/`），放 `adapter.yaml`、`pitfalls.md`、`report.yaml`、`git_hosts.yaml`、`jenkins.yaml`、`personal.example.yaml`、`.env.example`、`scripts/`、`templates/`、`browser/`。
- `<local>`：本机私有目录 `<TOOLS_DIR>/.local/projects/<key>/`，个人值写 `<local>/personal.yaml`，密钥写 `<local>/.env`，不进任何 git。
- `<workspace>`：本机工作副本目录 `<local>/workspaces/<workspace-id>/`，运行产物不进任何 git。

`personal.example.yaml` 与 `.env.example` 属于共享资产，由维护人通过 `config.py example --write` 或迁移工具维护；新同事只在自己的 `<local>` 里填值，不改共享示例文件。

## 执行

1. 对每个选中的能力，只处理它的 `missing` 项；不要给未选中的能力填值。
2. 非敏感值按 `description` 和 `default_from` 给默认值并请用户确认：
   - `git_user_name`：`git config user.name`
   - `user_tag`：已配置的 `USER_TAG`
   - `none`：直接问
3. 用 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/config.py" set KEY=值` 写入 `<local>/personal.yaml`；一次可写多个键。
4. 写密钥前确认 `<local>/.env` 存在：没有就把 `<assets>/.env.example` 复制为 `<local>/.env`，已有的 `<local>/.env` 绝不覆盖。团队共用的值通常已写在 `<assets>/.env.example` 里，用户只需补自己的账号密码。密钥不在对话中索要。打印一条让用户在自己的终端运行的命令：`"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/config.py" set-secret <KEY>`。用户运行后只检查键是否存在，不读取值、不回显值。
5. 重新运行 `check --capability <能力>`，直到选中能力为 `ok` 或用户明确跳过。
6. 可选只读验证：`jenkins.py modules`、`browser.py doctor`、`git_host.py verify-flow`。默认不做，询问用户后再跑；失败只报告，不自动修。
7. 汇总写入的文件、仍缺的键、后续命令。说明 `<local>/personal.yaml` 与 `<local>/.env` 只在本机、不提交进任何 git；`<assets>/` 下的共享 yaml 未被修改。`personal.example.yaml` 属于共享资产，由维护人通过 `config.py example --write` 或迁移工具维护。

## 失败处理

| 情况 | 动作 |
|---|---|
| 共享配置缺失（如没有 `<assets>/jenkins.yaml`） | 说明这是团队维护人任务，不在 setup 中现场创建；需要时走对应技能的首次接入流程 |
| 共享配置含未声明变量 | 报文件与键名，停下，请维护人补 `<assets>/personal.example.yaml` 或 `<assets>/.env.example`；不猜 |
| 用户不知道某个值 | 保留缺失，说明该能力暂不可用；不填占位值 |
| 用户拒绝提供密钥 | 说明对应能力不可用，继续配置其他能力 |
| `check` 仍报漂移 | 列出文件与建议，交给维护人处理 |
| 令牌已贴进对话 | 提醒用户去吊销并换一个；后续只让用户在终端输入 |
