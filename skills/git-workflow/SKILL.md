---
name: git-workflow
description: >-
  代码托管操作：提交、推送、拉取、合并、建 MR/PR、开分支、热修同步。用户说「提交一下」「推到 dev」
  「开个 MR」「建分支」「同步热修」时使用。提交时把工作区改动归纳成工作项让用户多选；
  push 和 merge 直接执行；合并到 test、uat 或 prod 只能建 MR。
---

# Git 托管操作

## 适用场景

- 提交、推送改动（提交信息须符合团队格式）
- 建任务 / 缺陷分支（默认基线取 `git_hosts.yaml` 的 `rules.default_branch_target`，未配置按 `origin/test`，例外见「从哪里切分支」）
- 发 MR 前把目标分支最新内容同步进当前分支（`sync`），冲突在本地解决
- 合并到 dev（以 origin/dev 为准本地合并，合并前核对将带入的内容，dev 可直接推送）
- 建 MR/PR 到 test、uat、prod、dev（支持 GitHub、Gitee、GitLab）
- 热修复同步：把 prod 的热修复同步到 test 衍生分支，再合到 test 和 dev

不适用：

- 造数、查库 → 用 `data-gen-core` 或 `db-access`
- 只看提交历史、不改仓库 → 直接用 `git log`

## 第 0 步：环境检查

1. 解析 `<TOOLS_DIR>`：安装时已替换为实际路径就直接用；仍是字面占位符时（插件市场/Codex 全局块），按 `DATA_TOOLS_DIR` 环境变量 > `<TOOLS_DIR>/.local/config.yaml` 的 `tools_dir` 解析；仍找不到就提示先运行 LazyKing 的 `setup.ps1`，不向上查找 `data-tools/`。
2. 解释器优先 `<TOOLS_DIR>/.venv/Scripts/python.exe`（Windows）或 `<TOOLS_DIR>/.venv/bin/python`（POSIX）。
3. 没有 venv 时检查 `py -3.11 --version` / `py -3 --version` / `python --version` / `python3 --version`，要求 Python 3.11+。
4. 都没有或版本过低：提示用户到 https://www.python.org/downloads/ 下载安装 Python 3.11+，勾选 Add to PATH；停止，不代装。
5. 有 Python 但没 venv：运行 `<TOOLS_DIR>/bootstrap.ps1`（不再创建项目目录）。
6. 运行 `<TOOLS_DIR>/update.ps1 -CheckOnly -Quiet`；有新版本按现有话术询问是否更新；更新只刷新全局工具，不提交任何业务仓库文件。
7. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" show --json` 取得 `key`、`assets`、`local`、`workspace`；失败按报错引导（不在 git 仓库/缺 remote 用 `--project <key>` 或补 remote）。

## 前置检查

0. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/config.py" check --capability git`。有缺失时用 `project-setup` 补齐；不现场猜个人值，不修改共享 yaml；密钥只提示用户在自己的终端运行 `set-secret`。

1. 读 `<assets>/git_hosts.yaml`
2. 若共享 `git_hosts.yaml` 的 `user_tag` 用 `${USER_TAG}` 且 `<local>/personal.yaml` 缺值：走 `project-setup` 补齐。`set-user-tag` 只写 `<local>/personal.yaml`，不再修改共享文件；共享文件的 `user_tag` 为空、缺失或仍是字面值时 `set-user-tag` 会拒绝（退出码 2），提示用户手工编辑 `git_hosts.yaml`。
3. 确认项目：由当前仓库 git remote 自动识别（第 0 步 `project.py show --json` 的 `key`）；不在 git 仓库或没有可用 remote 时用 `--project <key>` 显式指定或补 remote，不猜
4. 确认目标：dev、test、uat 还是 prod

任一项缺失就停止，说明缺什么。

## 路径

`<TOOLS_DIR>` 按第 0 步解析。`<assets>`、`<local>`、`<workspace>` 由第 0 步 `project.py show --json` 得到：`<assets>` 是当前项目的共享资产目录（`project.py show --json` 的 `assets`；外部资产包或旧布局 `.data-tools/`，放 `git_hosts.yaml` 等共享配置）；`<local>` 是本机私有目录 `<TOOLS_DIR>/.local/projects/<key>/`（`personal.yaml`、`.env`）；`<workspace>` 是本机工作副本运行目录。

`git_hosts.yaml` 的 `repo_path` 可省略，缺省或为空时用当前仓库根；运行时不再支持 `${REPO_PATH}` 占位符。

## 提交范围

- 共享资产（外部资产包 `<assets_dir>/<key>/` 或旧布局 `<assets>/`）只提交团队事实与 `${KEY}` 占位符：`pack.yaml`、`adapter.yaml`、`pitfalls.md`、`report.yaml`、`git_hosts.yaml`、`jenkins.yaml`、`scripts/`、`templates/`、`browser/` 配置与流程等；外部包用 `scripts/project.py pack` 打包分发，旧布局 `.data-tools/` 正常 git 提交。
- `<local>/` 下的 `personal.yaml`、`.env`、`.token.json` 以及 `<workspace>/` 下的台账、报告、`state.json`、浏览器 profile/诊断包不进业务仓库 git，也不会出现在工作区。
- 旧布局 `.data-tools/.gitignore` 兜底忽略误放的 `personal.yaml`、`.env`、`.token.json`、`ledger.csv`、`reports/`，不要用 `git add -f` 绕过；外部资产包用 `project.py pack` 的排除过滤，`import-pack` 会拒绝含个人/运行文件的压缩包。

## 执行

所有操作通过命令行入口 `git_host.py`（默认自动识别当前仓库项目，需要覆盖时加 `--project <key>`）：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" commit -m "feat-<任务号>: <描述>\n\n<正文>"
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" push --branch <分支>
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" sync [--from <test|dev|uat|prod>]
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" mr create --from <源分支> --to <目标> --title "<标题>"
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" branch create --name <分支名> --target <dev|test|uat|prod>"
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" merge --from <源分支> --to dev [--confirm-bring-in]
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" verify-flow --prod-branch prod --test-branch <test衍生分支> --target dev
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" hotfix sync --fix-branch <热修分支> --task <任务号>
```

### 提交：归纳工作项，让用户多选

不要一次 `add` 全部改动。用户说「提交」时：

1. 运行 `git status --porcelain -uall` 拿到全部改动：已跟踪未暂存的、已暂存的、未跟踪的都算（被 `.gitignore` 忽略的不算）
2. 阅读 diff 与未跟踪文件内容，把改动归纳成**工作项**，不是文件清单。每项给出：一句话说明、涉及的文件、类型（feat / fix）
3. 编号列给用户，例如：

   ```
   1. 新增导出命令 export.py 及测试    feat  scripts/export.py, tests/test_export.py
   2. 修正版本号解析的边界             fix   scripts/update.py
   ```

4. 等用户回复编号（如「1,3」）或「全部」，按选中项**逐项提交**：每项先 `git add` 该项的文件，再 `commit -m "<类型>-<任务号>: <描述>\n\n<这一项改了什么、为什么>"`。任务号取当前分支名里的任务号，多项共用同一个；每项都必须带正文，工具会拒绝只有标题的提交
5. 同一文件被多项改到时按文件归属，但在列表中标注「⚠ 也涉及第 N 项」，由用户决定归哪项，不得静默串味
6. 工作区只有一项改动时不列菜单，直接提交并报告用了什么信息
7. 工作区干净时直接说明没有可提交的改动

未跟踪文件与已跟踪文件同等对待。像构建产物、日志、临时脚本这类文件单独归为一项并在列表中标注，不默认勾选。`<assets>/` 下的共享资产属于正常业务改动；不要把 `<local>/` 私密文件或 `<workspace>/` 运行产物加入提交。

### 推送与合并直接执行

`push` 与 `merge` 不再预先回显等待确认，直接执行，执行后报告：平台、项目、分支、带入的提交数。

只有三处仍需等待用户确认：

- 合并到 dev 且预检发现会带入非本分支提交（`net-increment`）：先列清单，用户确认后才加 `--confirm-bring-in`
- 建 MR：确认源分支、目标分支和标题
- 热修同步：确认热修分支与目标

合并到 test、uat、prod 仍然只能建 MR，不能直接合并（`direct-merge`）。只读命令（`verify-flow`、`mr status`）直接执行。

## 硬规则

以下规则由工具强制执行。被拒绝时，**原样告诉用户规则名与原因**，不绕过、不换个方式硬做：

| 规则 | 说明 |
|---|---|
| `direct-merge` | 合到 test、uat、prod 只能建 MR：`mr create --to test`、`--to uat` 或 `--to prod` |
| `prod-derived` | prod 衍生分支不能直接合到 test、uat 或 dev，要先经过 test 衍生的同步分支 |
| `net-increment` | 合到 dev 时若带入了非本分支的内容，先列清单，用户确认后加 `--confirm-bring-in` |
| `branch-naming` | 分支名须为 `feature/<目标>/<用户标识>/<任务号>-<描述>` |
| `commit-message` | 提交首行须为 `feat-<任务号>: <描述>` 或 `fix-<任务号>: <描述>`，且必须有正文 |
| `forbidden-path` | 本地环境配置（如 `pom.xml`、`vite.config.ts`）不得提交 |
| `push-target` | 本地分支名为 test、uat、prod 时不得推送（只能走 MR）；dev 允许直接推送；其余分支只推到同名远端分支 |
| `sync-source` | `sync` 只能同步分支名「目标」对应的 origin 分支（`feature/test/...` 只同步 test），不能把 dev 并进送测分支。分支名不完整时按 `feature/<目标>/` 前缀判断；没有目标前缀时用 `--from` 指定来源 |

### 标准提交流程

1. 按「提交：归纳工作项，让用户多选」逐项 `commit`。只勾选部分工作项时，工作区还会留下已跟踪的残留改动；后续 `merge`、`sync` 要求已跟踪文件干净（未跟踪文件不影响），有残留就先说明再决定
2. **若同时要进 dev，先于第 3 步**：`merge --to dev`，再 `push --branch dev`。`merge` 会先 fetch，以 `origin/dev` 为准预检；本地 dev 落后会先快进，已分叉则停止，不强行覆盖。先合 dev 再 `sync` test，避免把送测期间新增的改动一并带入 dev
3. **若要进 test**：`sync` 把最新 `origin/test` 合进当前分支；来源默认取分支名的 `feature/<目标>/` 前缀，分支名没有目标前缀时传 `--from <dev|test|uat|prod>` 指定。无冲突才继续，有冲突按下文「冲突处理」解决后再继续
4. `push` 推到同名远端分支，再 `mr create --to test`，此时 MR 不会有冲突

### 冲突处理

`sync`、`merge` 遇冲突会**保留现场**并列出冲突文件，工具自己不会解决，也不会 abort。解决冲突时：

1. **禁止整文件取一边**：不用 `checkout --ours/--theirs`、`-X ours/theirs`
2. **两边意图都保留**：逐个冲突块判断，合并双方改动，不得删掉任一方的逻辑，不得为了消除冲突而阉割功能
3. **解完直接提交**：`git add <文件>` 后 `git commit --no-edit`，不再等用户确认；提交后在报告里用 `git show --cc` 逐处说明每个冲突块是怎么合的
4. **解决后验证**：有测试就跑，没有至少做编译或语法检查，通过后才推送
5. **拿不准就停**：两边逻辑互斥、无法同时保留时，不替用户选，列出两种写法让用户决定
6. 用户要放弃：`git merge --abort`

### 从哪里切分支

- **默认取 `git_hosts.yaml` 的 `rules.default_branch_target`**（`dev` / `test` / `uat` / `prod`，未配置时为 `test`）：新任务、缺陷修复、迭代需求以该分支最新基线为准
- 仅当用户明确要求「只进 dev、不经 test」时，从 `origin/dev` 切
- 线上热修复从 `origin/prod` 切

从配置基线切出的分支若要合入 dev，按 `net-increment` 预检：先列出将带入 `origin/dev` 的非本分支提交，用户确认后才加 `--confirm-bring-in`，不得未经确认把 test 内容带进 dev。

### 热修复流程

1. 从 `origin/prod` 切热修复分支，修复，提交
2. 热修复分支开 MR 到 prod
3. 从 `origin/test` 切同步分支，执行 `hotfix sync`（用 cherry-pick 搬热修复的提交，不合并热修复分支本身）
4. 同步分支开 MR 到 test
5. 同步分支合到 dev 前，用 `verify-flow` 核对，确认只带入热修复的改动

## 令牌

- 令牌只从 `<local>/.env` 读取，`git_hosts.yaml` 的 `token_key` 指定键名
- 令牌缺失时只报键名（如 `GITLAB_TOKEN_XXX`），由用户自己去 `<local>/.env` 里填
- 不要让用户把令牌贴进对话。如果用户已经贴进来，提醒他去吊销并换一个
- 不要在任何命令行参数、日志、报告中输出令牌

## 失败处理

| 情况 | 动作 |
|---|---|
| 缺 `git_hosts.yaml` | 报 `<assets>/git_hosts.yaml`，引导补配置，不现场猜仓库与平台 |
| 缺令牌 | 报键名，引导用户在 `<local>/.env` 中填写，不要求粘贴 |
| 令牌无效（401/403） | 报「令牌无效或权限不足」，不重试 |
| 平台返回 409 或 422（MR 已存在） | 报告已有编号和链接，**不重复创建** |
| 网络不通 | 报错并提示检查代理，不静默重试写请求 |
| `sync` / `merge` 冲突 | 现场保留，列出冲突文件；按「冲突处理」保留双方改动解决，不得取一边 |
| cherry-pick 冲突 | 工具已中止并列出冲突文件，不尝试自动解决；由用户处理后重新开始 |
| 规则拒绝 | 原样告诉用户规则名与原因，不绕过 |
| 分支名无法判断同步目标 | 改用 `--from <dev|test|uat|prod>` 指定来源；不要用普通 `git merge` 绕过 |
