---
name: jenkins-deploy
description: >-
  Jenkins 发版：根据当前需求的改动推断要构建的模块，经用户确认后触发对应 Jenkins 任务并回报结果；
  同一任务已有在途构建时自动判断是否包含最新代码，包含则复用，不重复排队。
  用户说「发版」「构建一下」「部署到 dev/test」「把这个需求的模块发了」「Jenkins」时使用。
  首次使用先问地址和账号并保存 token。触发前必须回显并等待确认；没有权限就提示，不绕过。
---

# Jenkins 发版

## 适用场景

- 发版当前需求涉及的模块：按分支改动推断模块，回显确认后触发构建
- 用户直接指定模块或环境（「发 order-service 到 test」）
- 首次接入 Jenkins：保存地址、账号、token，并生成「模块 → 任务」映射
- 查某次构建的状态

不适用：

- 提交、推送、建 MR → 用 `git-workflow`
- 创建、修改 Jenkins 任务本身 → 不支持，请在 Jenkins 页面操作

## 第 0 步：环境检查

1. 解析 `<TOOLS_DIR>`：安装时已替换为实际路径就直接用；仍是字面占位符时（插件市场/Codex 全局块），按 `DATA_TOOLS_DIR` 环境变量 > `<TOOLS_DIR>/.local/config.yaml` 的 `tools_dir` 解析；仍找不到就提示先运行 LazyKing 的 `setup.ps1`，不向上查找 `data-tools/`。
2. 解释器优先 `<TOOLS_DIR>/.venv/Scripts/python.exe`（Windows）或 `<TOOLS_DIR>/.venv/bin/python`（POSIX）。
3. 没有 venv 时检查 `py -3.11 --version` / `py -3 --version` / `python --version` / `python3 --version`，要求 Python 3.11+。
4. 都没有或版本过低：提示用户到 https://www.python.org/downloads/ 下载安装 Python 3.11+，勾选 Add to PATH；停止，不代装。
5. 有 Python 但没 venv：运行 `<TOOLS_DIR>/bootstrap.ps1`（不再创建项目目录）。
6. 运行 `<TOOLS_DIR>/update.ps1 -CheckOnly -Quiet`；有新版本按现有话术询问是否更新；更新只刷新全局工具，不提交任何业务仓库文件。
7. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" show --json` 取得 `key`、`assets`、`local`、`workspace`；失败按报错引导（不在 git 仓库/缺 remote 用 `--project <key>` 或补 remote）。

## 前置检查

0. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/config.py" check --capability jenkins`。有缺失时用 `project-setup` 补齐；不现场猜个人值，不修改共享 yaml；密钥只提示用户在自己的终端运行 `set-secret`。

1. 确认项目：由当前仓库 git remote 自动识别（第 0 步 `project.py show --json` 的 `key`）；无法确定就问，或用 `--project <key>` 显式指定，不猜。
2. 读共享 `<assets>/jenkins.yaml`。共享文件缺失 = 维护人任务；`JENKINS_USER` 或 `JENKINS_TOKEN` 缺失 = 用 `project-setup`，token 只让用户在自己的终端运行 `set-secret`。
3. 确认目标环境（dev、test 等，取自 `jenkins.yaml` 里模块的 `jobs` 键）。用户没说就问，不猜。

### 首次流程

1. 问 Jenkins 地址。
2. 账号：用 `git config user.name` 或 `git_hosts.yaml` 的 `user_tag` 作候选，问「账号是 xxx 吗」。
3. 请用户在自己的终端运行 `set-secret JENKINS_TOKEN`（或直接编辑 `<local>/.env`），建议使用单独生成、可随时吊销的 API token。不要把 token 贴进对话。
4. 确认 `<local>/.env` 已有 token 后运行 `setup`；`setup` 在 stdin 为空时会复用 `<local>/.env` 里的 token。不要把 token 放进命令行参数；之后的回复、总结、日志里都不回显、不复述 token。
5. `setup` 成功后运行 `discover` 列出任务和参数，与用户核对，按目录 → 模块 → 任务的对应关系写 `<assets>/jenkins.yaml` 的 `modules`（格式见 `skills/_TEMPLATE/jenkins.example.yaml`）。
6. 写完 `<assets>/jenkins.yaml` 后按 `git-workflow` 提交进业务仓库；`<local>/.env` 里的 token 只在本机、不提交进任何 git，也不要写进任何会提交的共享文件。

## 路径

`<TOOLS_DIR>` 按第 0 步解析。`<assets>`、`<local>`、`<workspace>` 由第 0 步 `project.py show --json` 得到：`<assets>` 是当前项目的共享资产目录（`project.py show --json` 的 `assets`；外部资产包或旧布局 `.data-tools/`，放 `jenkins.yaml` 等共享配置）；`<local>` 是本机私有目录 `<TOOLS_DIR>/.local/projects/<key>/`（`personal.yaml`、`.env`）；`<workspace>` 是本机工作副本运行目录。

## 执行

所有操作通过命令行入口 `jenkins.py`（默认自动识别当前仓库项目，需要覆盖时加 `--project <key>`）：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/jenkins.py" setup --base-url <地址> --user <账号>
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/jenkins.py" discover --filter <关键字>
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/jenkins.py" modules
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/jenkins.py" build --env <环境> --dry-run
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/jenkins.py" build --env <环境> --module <模块> --branch <分支>
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/jenkins.py" status --job <任务名> --number <构建号>
```

`modules` 的 `--repo` 可省略，缺省用当前仓库根；需要分析另一个仓库时再传 `--repo <业务仓库根目录>`。

PowerShell 里同样直接运行这些命令；`setup` 会从 `<local>/.env` 读取已保存的 token，不再通过命令行参数或对话传递。执行后不要在任何回复里引用 token。

`build` 的可选参数：

- `--module <模块>` 可重复；不写则按改动推断
- `--branch <分支>` 不写则取当前分支
- `--sequential`：前一个成功才触发下一个，失败即停；默认是全部进 Jenkins 队列，实际先后由 Jenkins 决定
- `--no-wait`：只触发，输出队列地址
- `--dry-run`：只回显将要复用的构建、将要取消的构建和将要触发的任务
- `--force`：不判断复用，直接取消或停止同任务同分支的在途构建后重新触发

### 已有在途构建时复用

触发前会先查同一任务在 Jenkins 队列里排队中的项和正在运行的构建，**只按分支和提交判断是否复用**，其他构建参数不参与：

- **分支**：任务配置了 `{branch}` 参数时，要求 Jenkins 记录的分支（运行中取 `lastBuiltRevision.branch`，排队中取分支参数值）与本次要构建的分支一致；分支不同直接触发新构建，不动对方的构建。任务没有分支参数时固定构建同一分支，同任务即可。
- **排队中的构建**：尚未拉代码，开始时会拉取最新远端代码；分支一致就直接复用，不再触发，输出 `[复用] ... 排队中的构建（队列 #N，开始时会拉取最新代码）` 并跟踪其结果。
- **正在运行的构建**：分支一致后读取 Jenkins Git 插件记录的提交 SHA（`lastBuiltRevision.SHA1`），用当前仓库对应远端分支的最新提交（`git ls-remote`）比对。提交一致说明已包含最新代码，直接复用并等待结果，输出 `[复用] ... 正在运行的构建 #N（已包含最新提交 <sha>）`；提交不一致、记录缺少提交或分支信息、远端分支无法访问时，不复用也不停止对方构建，另触发新构建排队，输出 `[新构建] ... 不复用已有构建（原因）`。
- 复用已有构建失败时按该构建的结果汇报，不自动重发。
- `--force`：无论是否可复用，先取消排队项或停止正在运行的构建，再触发新的，输出 `[取消] ...，重新触发`；取消失败输出 `[取消失败]` 并照常触发。
- 自己的构建被别人取消排队项或停止时，自动接管同任务、同分支的新构建继续等结果，输出 `[接管]`，最终按那个构建的结果汇报；找不到替代构建时才按取消 / ABORTED 报失败。
- `--dry-run` 用 `[将复用]`、`[将新建]`、`[将取消]`（仅 `--force`）列出计划；读取排队状态或远端分支失败只提示，不阻断触发。

### 推断模块

先运行 `modules`：

- 有「未映射文件」时列给用户，问它们属于哪个模块，不猜。
- 有「未提交的改动」时告诉用户这些改动不会被构建（Jenkins 构建远端代码，推断也不计入），问先提交推送还是继续。
- 「未推送提交」不是 0，或显示「远端无该分支」：提醒用户 Jenkins 构建的是远端代码，问先推送还是继续。推送交给 `git-workflow`。

### 写操作前必须回显并等待确认

触发构建会影响他人可见的环境。执行前先用 `build --dry-run` 得到并回显：

- Jenkins 地址、分支、环境
- 模块 → 任务名、构建参数

**只有用户明确说「确认」或「执行」，才运行不带 `--dry-run` 的 `build`。** 不得因为用户只说了「发版」就直接触发。

`modules`、`discover`、`status`、`--dry-run` 是只读命令，可以直接执行。

### 汇报

逐个模块汇报结果和链接。失败的构建附上命令输出里的控制台末尾，帮用户判断原因；不要自行重新触发。输出里有 `[复用]`、`[新构建]`、`[取消]`、`[取消失败]` 或 `[接管]` 时，一并告诉用户复用了哪个在途构建、为什么另建、取消了哪个任务的在途构建、或改跟了哪个构建。

## 失败处理

| 情况 | 动作 |
|---|---|
| 缺 `jenkins.yaml` 或缺 token | 走首次流程，缺 token 时只报键名 `JENKINS_TOKEN` |
| 401 | 报「账号或 token 无效」，引导重新提供，不重试 |
| 403 | 报「当前账号无权构建 <任务名>」，提示联系管理员，不重试、不换方式绕过 |
| 404 | 报任务不存在，建议重跑 `discover` 更新映射 |
| 预检失败（缺环境任务、参数名对不上） | 原样报缺少或多余的名字，整体一个都不触发；修正 `jenkins.yaml` 后重来 |
| 网络不通或超时 | 报错；**不自动重试触发**（可能重复构建），由用户决定是否重发 |
| 读取排队状态失败 | 提示原因后照常触发，不阻断发版 |
| 运行中的构建缺少提交/分支信息，或远端分支无法访问 | 不复用、不停止对方，另触发新构建，并在汇报里说明原因 |
| 取消重复构建失败（无权限等，`--force`） | 报原因并照常触发；本次构建可能排在对方之后 |
| 复用构建结果失败 | 按该构建结果汇报，不自动重发 |
| 排队被取消、ABORTED、UNSTABLE | 有同任务同分支的替代构建时先接管（见「已有在途构建时复用」）；没有才原样报状态和链接 |
| 等待超时 | 报超时和构建链接，构建本身不会被取消 |
