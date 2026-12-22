# 项目身份、工作副本与全局安装设计

**日期**：2026-12-22
**状态**：待审阅
**关联**：`runtime/config.py`、`runtime/personal.py`、`runtime/adapter.py`、`runtime/browser/`、`runtime/report_config.py`、`runtime/jenkins/config.py`、`runtime/git_host/config.py`、`runtime/zentao.py`、`scripts/`、`skills/`、`scripts/install.py`、`scripts/sync_project.py`、`bootstrap.ps1`、`setup.ps1`、`update.ps1`、`CONTRIBUTING.md`、`README.md`、`docs/usage.md`

## 1. 背景与目标

现在使用这套工具，有三个痛点：

1. **每个业务项目都要接入一次**：跑 `sync_project.py` 把 `data-tools/` 和技能入口复制进业务仓库、写 `.gitignore`、建 `.data-tools/projects/<项目ID>/`。Cursor/Codex 还只能写项目级入口。
2. **脚本只在本机**：适配层、坑库、测试脚本、浏览器流程都在 `.data-tools/` 本机副本里，同事拿不到；想共享只能走内网盘人工分发。
3. **绑定设备与磁盘路径**：项目身份是手填的 `project_id`，数据放在仓库 checkout 内的 `.data-tools/`，`personal.yaml` 里有 `REPO_PATH`、`REPORT_REPOS` 这类绝对路径，`~/.data-tools/config.yaml` 记录本机 `tools_dir`。换目录、换机器、同一个仓库拉两份就打架。

目标：

- **零接入**：业务仓库 clone 下来就能用；工具在本机全局装一次，AI 在任何仓库里都能按描述发现这套能力。
- **项目身份跟 git 走**：用归一化后的 git remote（如 `github.com/owner/repo`）识别项目，和磁盘位置无关。
- **脚本与项目知识进业务仓库 git**：一个项目一套适配层、脚本、浏览器流程，同事 pull 就能直接用。
- **私有数据不进任何 git**：账号密码、个人值、台账、报告产物、登录态只在本机，且不随 clone 目录绑定。
- **同项目多个 clone 并行开发互不干扰**：`hexincloud` 和 `hexincloud-dev` 这类两份 clone 共用凭据和个人配置，运行数据、浏览器登录态各用各的。
- 旧布局有一条明确的迁移路径，不丢配置、台账和历史数据。

成功标准：

- 新同事机器上 clone 一次工具、跑一次全局安装，再 clone 业务仓库，在仓库里说「造 100 张提货单」即可开工。
- 小王补了一个浏览器流程提交并推送，小李 pull 后直接说「测一下 XX」就能复跑。
- `git status` 在任何业务仓库里都不会出现 `.env`、`personal.yaml`、台账、报告、浏览器产物。
- 本机同一个业务仓库两份 clone 同时跑浏览器测试，不抢同一个 Chrome profile；两个不同业务仓库的数据目录互不交叉。

## 2. 现状

- `scripts/sync_project.py` 把工具包复制到业务仓库 `data-tools/`，生成项目级技能入口，初始化 `.data-tools/projects/<项目ID>/`，写 `.gitignore` 忽略整个 `/.data-tools/`。
- `runtime/config.py` 的 `data_home()` 解析顺序是 `DATA_TOOLS_HOME` > 从当前目录向上找 `.data-tools/` > `~/.data-tools`；`project_dir(id)` = `<data_home>/projects/<id>`。共享文件和私有文件混在同一个目录里。
- 项目身份靠手填 `project_id`：`resolve_project()` 读 `data_home()/config.yaml` 的 `default_project`，或命令行 `--project`。技能命令里到处是 `--project <项目ID>`。
- 个人配置里 `REPO_PATH`、`REPORT_REPOS` 是本机绝对路径；`git_hosts.yaml` 的 `repo_path` 指向本机仓库；报告靠路径匹配项目（`match_project`）。
- 脚本（`scripts/` 下的 impl）、浏览器流程、模板都在 `.data-tools/`，只在本机。
- 浏览器运行产物（`runtime/browser/report.py` 的 `reports_dir`、`artifacts_dir` 等）目前只按 `data_home()/browser/` 分目录，**没有带项目名**，多项目混放。
- `scripts/install.py` 只有 claude / dsh 支持全局；cursor 只能写项目 `.cursor/rules/`，codex 只能写项目 `AGENTS.md`。
- `update.ps1` / `scripts/update.py` 面向业务仓库内嵌的 `data-tools/` 副本更新；更新设置和缓存也放在项目 `.data-tools/` 里。
- `CONTRIBUTING.md` 规定 `data-tools/`、`.data-tools/` 和业务脚本一律不进业务仓库 git（合规/供应链原因）。

## 3. 决策摘要

| 决策 | 选择 | 理由 |
| --- | --- | --- |
| 项目身份 | 归一化 git remote 得到项目 key | 不依赖磁盘路径；同仓库不同目录/机器一致；不同远程同名仓库不撞 |
| 共享资产放哪 | 业务仓库根目录 `.data-tools/`，提交进业务仓库 git | 一个项目一套脚本/配置，随仓库共享；不再复制工具包 |
| 私有数据放哪 | `~/.data-tools/projects/<项目key>/` | 不进任何 git；按项目身份而非目录定位 |
| 运行数据放哪 | `~/.data-tools/projects/<项目key>/workspaces/<工作副本id>/` | 同项目多份 clone 并行时隔离台账、报告、浏览器 profile 与状态 |
| 能力发现 | 方案 A：各 AI 工具写用户级全局技能入口 | 改动最小；现有 `install.py` 与三个插件清单可复用；MCP 留作后续兜底 |
| 工具包本体 | 本机全局装一份，不再复制进业务仓库 | 一处更新全项目生效；业务仓库只留项目知识 |
| 全球安装目标 | claude、dsh、cursor、codex 都支持全局 | 不再生成项目级技能入口 |
| 旧布局 | 新布局是唯一运行形态；提供一次性迁移工具 | 避免双套解析长期并存 |
| 版本 | 不兼容改动，升大版本至 3.0.0 | 数据布局和命令语义都变了 |

### 3.1 考虑过但没选的方案

- **项目身份用磁盘路径或手填 ID（现状）**：换目录/换机器就失效；同名不同项目容易混。不选。
- **共享资产放独立的团队资产 git 仓库**：多一个仓库要同步、权限另管、和业务分支容易漂移。团队共享直接随业务仓库走更自然。不选。
- **共享和私有混放在 `.data-tools/` 里靠 `.gitignore` 排除密钥**：文件挨着 git，一个 `git add -f` 或规则写错就泄密；私有数据还绑在 checkout 路径上。不选。
- **通用 MCP server 做发现入口**：跨工具统一，但现有技能是长段操作说明，需要重写成 MCP 工具/资源，改动大；且各工具调用习惯不一。本期不做，按方案 A 铺全局技能入口。
- **同项目所有 clone 共用全部本机数据**：两份 clone 并行跑浏览器测试会抢同一个 profile，台账/报告也混。不选；拆成「项目级凭据 + 工作副本级运行数据」。

## 4. 范围

**做**

- 新增项目身份解析：git remote 归一化、工作副本 id、本机仓库注册表。
- 拆分共享资产目录、项目级私有目录、工作副本运行目录，并改造所有 `runtime/`、`scripts/` 的路径来源。
- 全局安装：`install.py` 支持四种 AI 工具的用户级入口；更新流程改为全局工具自更新。
- 技能、模板、参考文档、README、CONTRIBUTING、usage 的路径与流程更新。
- 一次性迁移工具：旧 `.data-tools/projects/<id>/` 布局 → 新布局，含两份 clone 的兼容处理。
- 测试补充与更新。

**不做**

- MCP server。
- 删除或改造旧 `hexin-db-tools/`、`hexin-data-gen/`、`hexin-e2e/`。
- 自动提交/推送共享资产（交给 `git-workflow` 技能和用户）。
- 密钥托管、加密同步、跨机器同步登录态。
- 同一工作副本内并发运行浏览器测试的锁机制（沿用现有单 profile 约束）。
- 多语言 bootstrap、CI 托管。
- 为旧布局长期保留双套读写路径（只做迁移）。

## 5. 目录与文件归属

### 5.1 业务仓库（进业务仓库 git，团队共享）

```text
<业务仓库>/
└── .data-tools/                       # 团队共享项目资产，提交进业务仓库 git
    ├── .gitignore                     # 保险：忽略误放的私密文件
    ├── adapter.yaml                   # 业务规则，${VAR} 占位
    ├── pitfalls.md                    # 造数/接口坑库
    ├── report.yaml                    # 报告配置：团队事实 + 项目 key 列表
    ├── git_hosts.yaml                 # 代码托管配置：团队事实 + ${KEY}
    ├── jenkins.yaml                   # Jenkins 模块映射：团队事实 + ${KEY}
    ├── personal.example.yaml          # 个人键清单（只写键名/说明/默认值来源）
    ├── .env.example                   # 密钥键清单（只写键名）
    ├── scripts/                       # impl 脚本、认证脚本、业务模块（含 __init__ 等）
    ├── templates/                     # 报告模板 *.md
    └── browser/
        ├── browser.yaml               # 环境、登录、默认参数（${VAR} 占位）
        ├── flows/*.yaml               # 可复跑浏览器流程
        ├── controls.md                # 控件操作记录（失败后累积，团队共享）
        └── pitfalls.md                # 浏览器坑库（团队共享）
```

`.data-tools/.gitignore` 由模板/迁移工具生成，作为防误提交保险：

```gitignore
# 个人与运行数据只在本机 ~/.data-tools/projects/<项目key>/，不要放在这里
personal.yaml
.env
.token.json
ledger.csv
reports/
```

约定：

- 共享目录里只允许团队事实和 `${VAR}` 占位符，不得出现密码、令牌、个人账号、本机绝对路径。
- 文档、模板、检查里一律称它为「项目资产目录」；不再有 `projects/<项目ID>/` 这一层。
- AI 运行中更新共享文件（补适配层、记坑、存流程、记控件）直接写这个目录，由用户通过 git 提交共享。
- 脚本里的 `impl` 路径相对 `.data-tools/` 解析，例如适配层 `impl: scripts/chain.py:custom_step`，浏览器流程 `impl: scripts/login.py:login`。

### 5.2 本机私有数据（不进任何 git）

```text
~/.data-tools/                          # 本机私有根，可用 DATA_TOOLS_HOME 覆盖
├── config.yaml                         # 本机配置：tools_dir、data_tools 更新设置
├── .update-check.json                  # 更新检查缓存（替代项目内缓存）
├── repos.yaml                          # 本机仓库注册表：项目 key → 本机仓库根路径列表
└── projects/<项目key>/                  # 例：projects/git.example.com/team/hexincloud/
    ├── personal.yaml                   # 个人非敏感值（同项目所有副本共用）
    ├── .env                            # 账号密码、令牌（同项目所有副本共用）
    ├── .token.json                     # 禅道等 token 缓存（同项目所有副本共用）
    └── workspaces/<工作副本id>/          # 按 checkout 隔离，例：hexincloud-3f9a1c/
        ├── ledger.csv                  # 造数台账
        ├── state.json                  # 造数/探针运行状态
        ├── reports/                    # 报告产物与采集缓存（含 .collect/、.audience、.role）
        └── browser/                    # 浏览器运行产物
            ├── profiles/<env>/         # Chrome 登录态/profile
            ├── reports/                # 运行结果 JSON
            ├── artifacts/              # 失败诊断包
            ├── probes/                 # 探索快照
            ├── traces/                 # trace 文件
            └── state/                  # 断点续跑状态
```

`config.yaml` 示例：

```yaml
tools_dir: D:/project/claudeTool
data_tools:
  update_check: true
  check_interval_hours: 24
  failure_cooldown_minutes: 15
```

`repos.yaml` 示例（由运行时自动维护，不要求手改）：

```yaml
repos:
  "git.example.com/team/hexincloud":
    - D:/project/hexincloud
    - D:/project/hexincloud-dev
  "git.example.com/team/other":
    - D:/project/other
```

说明：

- `config.yaml` 里不再有 `default_project`；项目靠当前目录自动识别。
- `repos.yaml` 只保存本机见过的仓库根路径，供报告采集等跨仓库场景把项目 key 解析回本机路径；路径失效时跳过并提示。
- 项目私有根不能落在当前仓库的共享资产目录里：若 `DATA_TOOLS_HOME` 解析后等于或位于当前项目的 `<root>/.data-tools/` 内，解析器直接报错，提示改到仓库外或仓库内独立的本地目录（如 `<仓库>/.data-tools-local`）。
- DSH 等沙箱只允许写工作区时，仍可用 `DATA_TOOLS_HOME` 把私有根指到工作区内（如 `<仓库>/.data-tools-local`），目录结构不变，项目 key 仍由 git remote 决定；该目录为个人本地目录，不进 git（用户自行忽略）。

### 5.3 文件归属对照

| 文件/数据 | 旧位置 | 新位置 | 类别 |
| --- | --- | --- | --- |
| `adapter.yaml`、`pitfalls.md` | `.data-tools/projects/<id>/` | `<仓库>/.data-tools/` | 共享 |
| `report.yaml`、`git_hosts.yaml`、`jenkins.yaml` | 同上 | `<仓库>/.data-tools/` | 共享 |
| `scripts/`（impl、认证等） | 同上 | `<仓库>/.data-tools/scripts/` | 共享 |
| `browser/browser.yaml`、`browser/flows/*.yaml` | 同上 | `<仓库>/.data-tools/browser/` | 共享 |
| `browser/controls.md`、`browser/pitfalls.md` | 同上 | `<仓库>/.data-tools/browser/` | 共享 |
| `templates/<id>/*.md` | `.data-tools/templates/<id>/` | `<仓库>/.data-tools/templates/` | 共享 |
| `personal.example.yaml`、`.env.example` | `.data-tools/projects/<id>/` | `<仓库>/.data-tools/` | 共享 |
| `personal.yaml`、`.env` | 同上 | `~/.data-tools/projects/<key>/` | 个人（项目级） |
| `.token.json` | 同上 | `~/.data-tools/projects/<key>/` | 个人（项目级） |
| `ledger.csv`、`state.json`、`scripts/state.json` | 同上 | `~/.data-tools/projects/<key>/workspaces/<ws>/` | 运行（工作副本级） |
| `reports/**`（报告、`.collect/`、`.audience`、`.role`） | `.data-tools/reports/<id>/` | `~/.data-tools/projects/<key>/workspaces/<ws>/reports/` | 运行（工作副本级） |
| 浏览器 `profiles/reports/artifacts/probes/traces/state` | `.data-tools/browser/` | `~/.data-tools/projects/<key>/workspaces/<ws>/browser/` | 运行（工作副本级） |
| `data-tools/` 工具副本、生成的技能入口、`.gitignore` 的 data-tools 块 | 业务仓库内 | 删除 | 废弃 |
| `.update-check.json`、更新设置 | `.data-tools/` | `~/.data-tools/` | 本机 |

## 6. 项目身份、工作副本与路径解析

### 6.1 项目 key

来源：`git -C <仓库根> remote get-url origin`。没有 `origin` 时，若只有唯一一个 remote 用它的 URL；多个 remote 且无 `origin` 时报错，让用户指定。

支持并归一化的 remote 写法：

- `https://host/owner/repo.git`、`http://host/owner/repo`
- `ssh://git@host/owner/repo.git`、带端口
- `git@host:owner/repo.git`（scp 风格）
- `git://host/owner/repo.git`

归一化规则：

1. 去掉协议（`https://`、`http://`、`ssh://`、`git://`）和 userinfo（`user[:pass]@`）。
2. 去掉端口。
3. host 部分转小写。
4. path 去掉首尾 `/` 和末尾 `.git`，整体转小写（GitHub/GitLab 路径实际不区分大小写）。
5. 结果拼成 `host/path`，如 `github.com/owner/repo`、`git.example.com/team/hexincloud`；GitLab 子组保留层级 `host/group/sub/repo`。

示例：

| remote | 项目 key |
| --- | --- |
| `https://github.com/Foo/Bar.git` | `github.com/foo/bar` |
| `git@github.com:Foo/Bar.git` | `github.com/foo/bar` |
| `ssh://git@git.example.com:2222/team/hexincloud.git` | `git.example.com/team/hexincloud` |

校验与回退：

- 项目 key 的每一段作为目录名必须合法：非空、不是 `.`/`..`、不含 `: \ * ? " < > |`、不是 Windows 保留名（CON、PRN、AUX、NUL、COM1-9、LPT1-9）；不合法直接报错，不猜、不改写。
- remote 是本地路径 / `file://` 或没有 remote：**不拿目录名兜底**（同名会撞），报错并提示：加一个网络 remote，或临时用 `--project <key>` / `DATA_TOOLS_PROJECT_KEY` 显式指定。
- 显式覆盖优先级：`--project <key>` > `DATA_TOOLS_PROJECT_KEY` > git 自动识别。显式值可以是完整 key，也可以是单段测试用 key（如 `demo`）；此时资产目录仍取当前仓库根的 `.data-tools/`，本地目录为 `~/.data-tools/projects/<显式值>/`。

### 6.2 工作副本 id

- 默认为 `<仓库目录名>-<哈希>`：目录名取仓库根 basename（非法字符替换为 `_`，去首尾空白）；哈希取「规范化后的仓库根绝对路径」的 SHA-1 前 8 位十六进制。规范化路径：`Path(root).resolve()`，Windows 下用 `os.path.normcase` 折叠大小写，统一用 `/` 分隔。
- 同一目录固定同一个 id；仓库移动目录或换机器会得到新的工作副本目录（运行数据本来就是本机产物，可接受），但项目 key 不变。
- 环境变量 `DATA_TOOLS_WORKSPACE` 可显式覆盖工作副本 id（校验为合法单段目录名），用于测试或用户想固定命名。
- 运行时每次解析项目时把 `(项目 key, 仓库根路径)` 登记到 `~/.data-tools/repos.yaml`（去重、原子写、失败不影响主流程）。

### 6.3 解析流程与路径 API

所有命令在业务仓库根或其任意子目录运行：

1. 用 `git rev-parse --show-toplevel` 找当前仓库根（不是简单向上找 `.data-tools/`，因为仓库可能还没有 `.data-tools/`）。
2. 计算项目 key（6.1）与工作副本 id（6.2）。
3. 得到四个路径：

| 概念 | 路径 | 用途 |
| --- | --- | --- |
| 仓库根 `root` | `<git toplevel>` | 当前 checkout |
| 项目资产 `assets` | `<root>/.data-tools/` | 共享规则、脚本、模板 |
| 项目私有 `local` | `~/.data-tools/projects/<key>/` | 个人值、密钥、token |
| 工作副本 `workspace` | `<local>/workspaces/<workspace-id>/` | 台账、报告、浏览器运行产物 |

`runtime/config.py` 新增（或拆出 `runtime/project.py`，由实现决定，但所有模块必须走同一套 API）：

- `normalize_remote(url) -> str`
- `detect_project(cwd=None) -> Project`（含 `key`、`root`、`assets`、`local`、`workspace`）
- `resolve_project(explicit=None, cwd=None) -> Project`（处理覆盖与报错）
- `data_home()` 保留，含义变为本机私有根 `~/.data-tools`（仍支持 `DATA_TOOLS_HOME` 覆盖）；不再向上找 `.data-tools/`。
- 旧的 `project_dir(id)` 拆成语义明确的函数/属性：`assets`、`local`、`workspace`。

新增 `scripts/project.py show [--json] [--project <key>]`，打印当前解析结果，供技能和排障使用：

```json
{
  "key": "git.example.com/team/hexincloud",
  "root": "D:/project/hexincloud",
  "assets": "D:/project/hexincloud/.data-tools",
  "local": "C:/Users/liush/.data-tools/projects/git.example.com/team/hexincloud",
  "workspace": "C:/Users/liush/.data-tools/projects/git.example.com/team/hexincloud/workspaces/hexincloud-3f9a1c"
}
```

资产目录不存在（新仓库还没接入）时，`show` 仍能打印路径并标记 `assets_exists: false`，由技能引导走 `adapter-bootstrap` 创建骨架。

### 6.4 CLI 参数

- 所有带 `--project` 的命令改为可选；省略时自动识别当前仓库。
- 兼容旧习惯：`--project` 仍可传，作为显式覆盖；`--project <key>` 支持带 `/` 的项目 key。
- 报错信息明确：不在 git 仓库内、没有可用网络 remote、remote 不合法时，分别说明原因和解决办法（加 remote / 传 `--project`）。

## 7. 全局安装与能力发现（方案 A）

### 7.1 工具运行时（本机一份）

- 仍按现有方式：`git clone <LazyKing>` 到本机任意目录，跑 `setup.ps1` 建 `.venv`、装依赖、把工具目录写入 `~/.data-tools/config.yaml` 的 `tools_dir`。
- 工具目录不再复制进业务仓库；`scripts/sync_project.py` 的同步职责废弃。
- `bootstrap.ps1` 保留，定位为全局工具目录的环境检查/引导：`-CheckOnly` 退出码含义不变（0 有可用 venv、1 没 Python 3.11+、2 有 Python 但没 venv）；移除 `-ProjectId` 及创建项目目录的逻辑。

### 7.2 能力发现（用户级全局入口）

`scripts/install.py` 只做全局安装（`--scope project` 与 `--portable` 废弃）。技能正文仍是 `skills/` 一份源，按工具渲染到各工具的用户目录，写在业务仓库之外：

| 目标 | 全局入口 | 说明 |
| --- | --- | --- |
| `claude` | `~/.claude/skills/<技能>/SKILL.md` | 与现有全局安装一致；也继续支持用 `.claude-plugin/plugin.json` 走插件市场安装，二者选一 |
| `dsh` | `~/.dsh/skills/<技能>/SKILL.md` | 与现有全局安装一致 |
| `cursor` | `~/.cursor/skills/<技能>/SKILL.md` | 新增；如本机 Cursor 版本只认插件，则通过仓库自带 `.cursor-plugin/plugin.json` 全局安装并在安装输出里说明 |
| `codex` | `~/.codex/AGENTS.md` 的 `data-tools` 标记块 | 新增全局块（列出技能名与描述）；不再写业务仓库的 `AGENTS.md` |

安装细节：

- 入口集合集中在 `scripts/install.py` 的一张目标表里；新增 AI 工具只加一项，不散落各处。路径无法确认时以实现时所装工具版本为准，但必须是用户级、全局生效、不往业务仓库写文件。
- 全局技能渲染时把 `<TOOLS_DIR>` 替换为当前工具目录（与现有 `--scope global` 行为一致）；提供 `--tools-dir` 便于测试与自定义。技能里不再需要运行时再猜工具目录。
- `install.ps1 -Target all -Scope global`：`all` 表示探测本机已配置的 AI 工具（检查对应用户目录是否存在），只安装探测到的；一个都没探测到时打印可选项，退出码 0，不报错。显式 `-Target claude,dsh` 照常安装。
- 提供卸载：`--remove`，按同样目标表删除生成文件/codex 块。
- 重复安装幂等；更新工具后重新运行安装即可刷新全局入口。
- Claude 插件市场与 Codex 全局块读到的是仓库源 `skills/`（不经 `install.py` 替换路径），技能正文保留 `<TOOLS_DIR>` 占位符时按 7.4 第 1 步的兜底顺序解析。

### 7.3 更新

- `update.ps1`（工具目录下）与 `scripts/update.py` 改为面向全局工具，不再依赖业务仓库：
  - 设置与缓存：读 `~/.data-tools/config.yaml` 的 `data_tools` 段（字段同现在：`source`、`update_check`、`check_interval_hours`、`failure_cooldown_minutes`），缓存写 `~/.data-tools/.update-check.json`。
  - 本地版本读工具目录 `.claude-plugin/plugin.json` 的 `version`（不再需要项目内 `data-tools/VERSION`）。
  - 检查逻辑、退出码（有新版本 10）、静默模式、失败冷却沿用。
  - 更新动作：在工具目录 `git pull --ff-only`，重跑依赖安装（`requirements.txt`），再执行全局技能安装刷新各工具入口。不是 git clone 的工具目录直接报错，提示手动 `git pull` 或重新 clone。
  - 不触碰任何业务仓库。
- 技能第 0 步的版本检查命令不变（`<TOOLS_DIR>/update.ps1 -CheckOnly -Quiet`），语义改为检查工具目录自身版本。

### 7.4 技能「第 0 步」改写

所有技能（`adapter-bootstrap`、`browser-test`、`data-gen-core`、`db-access`、`erp-migration`、`git-workflow`、`jenkins-deploy`、`project-setup`、`report-writer`）共用同一段环境检查，改为：

1. 解析 `<TOOLS_DIR>`：由 `install.py` 渲染的入口在安装时已把 `<TOOLS_DIR>` 替换成实际路径，直接使用；未经渲染的渠道（Claude 插件市场、Codex 全局 `AGENTS.md` 指向的源 `skills/` 文件）保留字面量占位符，此时按 `DATA_TOOLS_DIR` 环境变量 > `~/.data-tools/config.yaml` 的 `tools_dir` 解析，仍找不到就提示先运行 LazyKing 的 `setup.ps1` 或设置 `DATA_TOOLS_DIR`，不向上查找 `data-tools/`。
2. 检查解释器：`<TOOLS_DIR>/.venv/Scripts/python.exe`（Windows）或 `.venv/bin/python`（POSIX）；没有时按现有流程检查 Python 3.11+ 并用提示运行 `<TOOLS_DIR>/bootstrap.ps1` 补齐；没有 Python 时仍停下给下载指引。
3. 运行 `<TOOLS_DIR>/update.ps1 -CheckOnly -Quiet`，有新版本按现有话术询问是否更新。
4. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" show --json` 获取当前项目 `key`、`assets`、`local`、`workspace`；失败时按脚本报错引导（不在 git 仓库/没有 remote）。
5. 引用路径统一改成：
   - 项目共享规则/脚本/模板：`<assets>/adapter.yaml`、`<assets>/pitfalls.md`、`<assets>/scripts/`、`<assets>/browser/...`、`<assets>/templates/`。
   - 个人配置：`<local>/personal.yaml`、`<local>/.env`。
   - 运行产物：`<workspace>/ledger.csv`、`<workspace>/reports/`、`<workspace>/browser/...`。
   - 命令示例去掉 `--project <项目ID>`，默认自动识别；需要覆盖时才写 `--project <key>`。
6. 不再出现「`<DATA_HOME>` 向上查找 `.data-tools/`」「`data-tools/` 工具目录向上查找」「`projects/<项目ID>/`」等描述。

模板与参考文档同步更新：

- `skills/_TEMPLATE/adapter.example.yaml`：说明改为复制到 `<仓库>/.data-tools/adapter.yaml`；`project` 改为可选展示标签。
- `skills/_TEMPLATE/browser.example.yaml`、`browser-flow.example.yaml`：路径与 `project` 字段约定同上。
- `skills/_TEMPLATE/project-readme.md`：不再生成 `data-tools/README.md`，删除该模板及引用。
- `skills/_TEMPLATE/env.example`、`pitfalls.example.md` 等标注共享/私有归属。
- `skills/_references/project-layout.md`、`runtime-contract.md`、`adapter-contract.md`、`browser-flow-contract.md`、`browser-diagnosis.md`、`pitfalls.md`：按第 5、8 节重写路径与契约。

## 8. 运行时与技能行为改造

### 8.1 数据归属原则

- **读共享配置/脚本** → `assets`。
- **读个人值/密钥** → `local`（`load_values(local)` 仍合并 `personal.yaml` 后 `.env` 覆盖）。
- **写运行产物** → `workspace`。
- **写个人配置** → `local`（`config.py set` / `set-secret`）。
- **写共享知识** → `assets`（AI 通过技能写入，用户提交 git）。

### 8.2 模块改造清单

| 模块/入口 | 改动 |
| --- | --- |
| `runtime/config.py`（或新 `runtime/project.py`） | 新增 remote 归一化、项目/工作副本解析、注册表读写、`Project` 路径对象；`data_home()` 改为纯本机私有根；替换 `project_dir()` |
| `runtime/adapter.py` | `adapter.yaml` 从 `assets` 读；`load_values` 从 `local` 读；impl 与 auth 脚本根目录为 `assets` |
| `runtime/runner.py`、`scripts/run.py` | `impl_root=assets`；`ledger.csv` 写 `workspace`；verify 用 `local/.env`；`--project` 可选 |
| `scripts/query.py`、`scripts/mongo.py`、`scripts/redis.py` | 从 `assets` 读 adapter；从 `local/.env` 读凭据；`--project` 可选 |
| `scripts/config.py`、`runtime/personal.py` | 共享配置文件扫描与 example 读写走 `assets`；`personal.yaml`/`.env` 读写走 `local`；`--project` 可选；`build_example`/`write_example` 写 `assets`；`set_value`/`set_secret` 写 `local`（自动建目录） |
| `runtime/report_config.py` | `report.yaml` 从 `assets` 读；`match_project` 改为基于当前项目 key，不再靠路径反查；`repos` 解析见 8.4 |
| `scripts/collect.py` | 采集缓存与默认输出写 `workspace/reports/.collect/`；禅道 token 缓存用 `local/.token.json` |
| `runtime/git_host/config.py`、`scripts/git_host.py` | `git_hosts.yaml` 从 `assets` 读；`.env` 从 `local` 读；`repo_path` 可选，缺省用当前仓库根；`save_user_tag` 写 `local/personal.yaml` 或 `assets/git_hosts.yaml`（沿用现有规则） |
| `runtime/jenkins/config.py`、`scripts/jenkins.py` | `jenkins.yaml` 从 `assets` 读；`.env` 从 `local` 读；`modules --repo` 缺省当前仓库根 |
| `runtime/zentao.py` | 默认 token 缓存由 `~/.zentao-token.json` 改为调用方传入的 `local/.token.json` |
| `runtime/browser/config.py` | `browser.yaml`、`flows/` 从 `assets` 读；`load_values` 从 `local` 读；`profile_path` 默认 `workspace/browser/profiles/<env>`（`browser.yaml` 的 `defaults.profile` 覆盖仍保留） |
| `runtime/browser/memory.py` | `controls.md` 读写 `assets/browser/controls.md`（共享） |
| `runtime/browser/report.py` | 报告/诊断包/探索快照/trace/断点全部落到 `workspace/browser/`，修复现在按公共目录混放、不同项目互相清理的问题 |
| `runtime/browser/resume.py` | 断点路径改为 `workspace/browser/state/<env>-<flow>.json` |
| `runtime/browser/flow.py` | `impl` 根目录为 `assets`；`ctx` 提供 `project_dir`（= `assets`，兼容旧名）、`assets_dir`、`local_dir`、`workspace_dir`、`data_home`（= `local`）；契约文档同步 |
| `scripts/browser.py` | 项目解析、产物目录、`stop/clean --all` 的 profile 枚举都按新布局；`--project` 可选；`doctor` 检查路径同步 |
| `scripts/render.py`、`scripts/collect.py`、`report-writer` 相关路径 | 模板从 `assets/templates/` 读；报告与 `.audience`/`.role` 写 `workspace/reports/` |
| `scripts/install.py`、`install.ps1` | 全局目标表（claude/dsh/cursor/codex）、`all` 探测、移除 project/portable 模式 |
| `scripts/update.py`、`update.ps1` | 面向全局工具目录的检查与更新；设置/缓存在 `~/.data-tools/` |
| `bootstrap.ps1` | 只做全局工具目录的 venv 检查/安装；移除 `-ProjectId` |
| `scripts/sync_project.py` | 废弃；替换为 `scripts/migrate_project.py`（见第 9 节） |

### 8.3 个人配置检查（`personal.check`）

- 扫描共享文件（`SHARED_FILES`）在 `assets` 下：`git_hosts.yaml`、`jenkins.yaml`、`report.yaml`、`adapter.yaml`、`browser/browser.yaml`。
- 声明清单 `personal.example.yaml`、`.env.example` 在 `assets` 下；个人值从 `local/personal.yaml`、`local/.env` 读取。
- 缺失项提示、漂移检查（共享文件里的个人字面值、绝对路径、未声明变量、重复声明）保持不变；仍要求共享文件只写占位符与团队事实。
- `project-setup` 写入 `personal.yaml`（`local`）和 `.env`（`local`）；缺 `.env` 时把 `assets/.env.example` 复制为 `local/.env`，不覆盖已有 `.env`。
- `KEY_DEFAULTS` 删除 `REPO_PATH`、`REPORT_REPOS`（不再需要本机路径）；`default_from: repo_root` 不再使用。`personal.example.yaml` 由 `config.py example --write` 或迁移工具重建时不再生成这两个键。

### 8.4 路径解耦：报告多仓库与 `repo_path`

- `report.yaml` 的 `git.repos` 改为填写项目 key（或等价 remote URL，运行时归一化）：
```yaml
git:
  repos:
    - git.example.com/team/hexincloud
    - git.example.com/team/admin-web
  authors: ${GIT_AUTHORS}
```

- 运行时通过 `~/.data-tools/repos.yaml` 把 key 解析为本机存在的仓库路径：若 key 等于当前项目则优先当前仓库根；否则取注册表里第一个仍存在的路径。
- 解析不到的仓库：采集结果给出明确警告（哪个 key、本机没有找到对应仓库），不静默跳过；提示用户先 clone 并在那个仓库里运行一次任意命令（自动登记）后重试。
- 旧配置里的 `REPORT_REPOS` 绝对路径只通过迁移工具转成 key，运行时不再接受共享配置里的绝对路径（`personal.check` 仍报漂移）。
- `git_hosts.yaml` 的 `repo_path` 变为可选：缺省或为空时用当前仓库根；新模板不再写这一项。运行时不支持 `${REPO_PATH}` 占位符（按未声明变量报错），由迁移工具从旧 `git_hosts.yaml` 删除 `repo_path` 行（无论值是 `${REPO_PATH}` 还是绝对路径，均在输出里说明），并清理个人配置里的 `REPO_PATH` 键。`scripts/git_host.py` 没有可用的仓库路径时明确报错。
- `jenkins.py modules` 的 `--repo` 缺省当前仓库根。

### 8.5 YAML 的项目字段

- 共享 yaml 不写死项目 key（remote 改名或 fork 后 key 会变，共享文件应跟着仓库走而不跟着名字走）。
- `adapter.yaml` 的 `project` 与 `browser.yaml` 的 `project` 改为可选展示标签：不校验其与项目 key 相等；`BrowserConfig.project` 由解析器传入的项目 key 决定；未填或填了旧名字都不报错。模板里去掉必填含义，改为可选注释。
- 浏览器流程 yaml 本身不含项目字段，不变。

## 9. 迁移

### 9.1 迁移工具

新增 `scripts/migrate_project.py`（替代 `scripts/sync_project.py`）：

```powershell
.venv/Scripts/python.exe scripts/migrate_project.py --project-dir D:\project\hexincloud [--project-key <key>] [--workspace <id>] [--dry-run]
```

- 在旧业务仓库里运行（也可以从任意目录指定 `--project-dir`）。需要仓库 git remote 来算 key；没有可用 remote 时必须 `--project-key` 显式指定，否则报错退出（退出码 2）。
- 识别旧的业务仓库内嵌布局与本机全局模式旧布局，两处同时存在时都参与迁移，按下面的冲突规则合并，并在输出里标明每个文件来自哪一处：
  1. 业务仓库内嵌布局（团队/项目内嵌模式）：`.data-tools/projects/<旧项目ID>/`、`.data-tools/browser/` 运行产物、`.data-tools/reports/<旧ID>/`（旧布局里报告也可能直接在 `.data-tools/reports/`）、`.data-tools/templates/<旧ID>/`、`.data-tools/config.yaml`。
  2. 本机全局模式（`~/.data-tools` 曾作为 `data_home`）：`~/.data-tools/projects/<旧项目ID>/`、`~/.data-tools/reports/<旧项目ID>/`、`~/.data-tools/templates/<旧项目ID>/`；浏览器运行产物中按项目分目录的部分迁移（`profiles/<旧项目ID>/`、`state/<旧项目ID>/` 等），**不按项目分目录的公共旧目录**（如 `~/.data-tools/browser/reports|artifacts|probes|traces` 下没有项目归属的文件）不猜归属、不搬不删，只提示它们仍留在原位，由用户自行决定取舍。
- 多个 `<旧项目ID>` 目录时要求用 `--legacy-project-id` 指定，不猜。
- 旧 `.data-tools/config.yaml` 里的 `default_project` 丢弃；其中的 `data_tools` 更新设置若 `~/.data-tools/config.yaml` 还没有同名键则并入，已有值不覆盖；迁移完成后从业务仓库 `.data-tools/` 删除旧 `config.yaml`，不把它当共享资产搬进 git。
- 按 5.3 对照表搬运：

```text
共享 → <仓库>/.data-tools/            （adapter.yaml、pitfalls.md、report.yaml、git_hosts.yaml、
                                       jenkins.yaml、personal.example.yaml、.env.example、
                                       scripts/**、templates/**、browser/browser.yaml、
                                       browser/flows/**、browser/controls.md、browser/pitfalls.md）
个人 → ~/.data-tools/projects/<key>/  （personal.yaml、.env、.token.json）
运行 → ~/.data-tools/projects/<key>/workspaces/<ws>/
                                       （ledger.csv、state.json、reports/**、browser 运行产物）
```

- **绝不覆盖已有目标文件**：
  - 目标不存在 → 移动。
  - 目标存在且内容一致 → 删除旧文件。
  - 目标存在且内容不同 → 保留目标；个人文件（`personal.yaml`、`.env`）按「补缺失键、已有键以目标为准」合并，并列出差异键；无法合并的文件把旧文件另存到 `workspaces/<ws>/.migrated/` 并提示人工确认。
- **同一项目第二份 clone 的迁移**（如 `hexincloud-dev`）：项目级 `personal.yaml`、`.env` 已存在时按上面规则合并/沿用，不覆盖；它自己的台账、报告、浏览器运行产物搬到它自己的工作副本目录（见 6.2 的 `<目录名>-<hash>`）。
- 共享文件迁移后，若旧 `report.yaml` 仍引用 `${REPORT_REPOS}` 或 `git.repos` 里直接写了本机绝对路径：
  - 从旧个人值/字面路径里取路径列表，对每个路径读其 git remote 转成项目 key 写回 `report.yaml`；
  - 无法转换的路径保留原值并在输出中警告，交给用户手工处理；
  - 同时从 `personal.example.yaml`/`personal.yaml` 清理 `REPORT_REPOS`、`REPO_PATH` 键（`REPO_PATH` 的提示可在输出里说明已不需要）。
- `git_hosts.yaml` 里的 `repo_path` 行（`${REPO_PATH}` 或绝对路径）由迁移工具删除并在输出里说明，避免共享文件里留下本机路径或未声明变量。
- 迁移共享文件后补 `<仓库>/.data-tools/.gitignore` 保险文件，并重建 `personal.example.yaml`（如缺失或仍含废弃键）。
- **提交前安全检查**：对即将落入共享目录的文件跑一遍 `personal.check` 的漂移规则（共享文件里的个人字面值、绝对路径、未声明变量）以及敏感信息模式扫描（复用 `scripts/check_secrets.py` 的检测规则）。发现风险项时仍完成搬运，但逐条打印文件与字段、**不给出提交指引**，退出码 3，提示处理干净后再提交；只有没有风险项时才打印「可提交 `.data-tools/`」的下一步。
- 清理旧物：
  - 删除 `<仓库>/data-tools/` 工具副本；
  - 删除生成的技能入口：`.claude/skills/<data-tools 技能>/`、`.cursor/rules/<技能>.mdc`、`.dsh/skills/<技能>/`、`AGENTS.md` 中的 `data-tools` 块（文件只剩该块则删文件）；
  - 移除 `<仓库>/.gitignore` 的 `# data-tools:begin ... end` 块（尤其 `/.data-tools/`，否则新共享资产进不了 git）；不碰用户自己的其他忽略项；
  - 删除搬空的旧 `.data-tools/projects/<旧ID>/` 等空目录与旧 `.update-check.json`；
  - 如发现旧 `data-tools/` 或生成入口曾被 git 跟踪，提示用 `git rm -r --cached` 移出并提交。
- 不自动 `git add`/`commit`/`push`；结束时打印下一步：检查 `git status`，把 `.data-tools/` 的共享资产提交并推送（删掉业务仓库里旧的 `data-tools/` 和入口若曾被跟踪）。
- 幂等：已迁移的仓库再跑只报告无需处理；`--dry-run` 只打印计划。
- 迁移同时把当前仓库登记进 `repos.yaml`。

### 9.2 废弃项

- 删除 `scripts/sync_project.py` 及对应测试；`README.md`、`CONTRIBUTING.md`、`docs/usage.md` 中团队接入/同步/项目内副本的说明改成新流程与迁移指引。
- `install.py` 的 `--scope project`、`--portable` 删除；`--scope global` 成为唯一模式（参数可保留兼容但不接受 project）。
- `scripts/update.py` 不再写业务仓库或读取项目 `.data-tools/`。

### 9.3 文档与合规规则更新

- `CONTRIBUTING.md` 的仓库边界与硬规则改为：
  - 进业务仓库 git：`.data-tools/` 下非密共享资产（适配层、坑库、脚本、流程、模板、示例文件、团队事实配置）。
  - 不进任何 git：`personal.yaml`、`.env`、`.token.json`、`ledger.csv`、`state.json`、报告产物、浏览器 profile/诊断包、旧 `data-tools/` 工具副本与生成入口。
  - `.data-tools/.gitignore` 作为防误提交保险；禁止把密钥或个人值写进共享文件，`check_secrets.py` 与 `personal.check` 继续把关。
- LazyKing 仓库自身边界不变：仍只放通用工具代码与规则，不放任何具体业务数据。
- `README.md` 快速开始改为：clone 工具 → `setup.ps1` → `install.ps1 -Target all -Scope global` → clone 业务仓库 → 直接使用；新增「同项目并行多份 clone」「从旧布局迁移」小节。
- `docs/usage.md` 同步更新路径、环境变量表（新增 `DATA_TOOLS_PROJECT_KEY`、`DATA_TOOLS_WORKSPACE`；`DATA_TOOLS_HOME` 含义变化）、安装方式和常见问题。

## 10. 安全边界

- 密钥、个人值、台账、报告、浏览器登录态只写 `local` / `workspace`（本机用户目录），物理上不在业务仓库工作区里；共享资产目录只放团队事实与占位符。
- `.data-tools/.gitignore` 兜底忽略 `personal.yaml`、`.env`、`.token.json`、`ledger.csv`、`reports/`。
- `personal.check` 继续检查共享文件里的个人字面值、绝对路径、未声明变量；`scripts/check_secrets.py` 继续扫描 LazyKing 仓库。
- 密钥仍只由用户在终端输入（`config.py set-secret`），不在对话、日志、报告中回显。
- 迁移工具不覆盖已有个人文件，冲突备份放在 `workspaces/<ws>/.migrated/`（本机）；迁移输出不打印文件内容。
- `update.py` 保持现有安全约束：更新源不接收带凭据 URL、克隆失败不泄露 stderr 中的地址。

## 11. 测试

- **项目身份**：remote 归一化各种写法、大小写、端口、`.git`、子组；非法 key 拒绝；无 remote/本地 remote 报错；`--project` 与环境变量覆盖；`DATA_TOOLS_HOME` 指向当前仓库 `.data-tools/` 时拒绝。
- **工作副本**：同一目录 id 稳定；同项目两份不同目录得到不同 workspace id、同一项目 key；`DATA_TOOLS_WORKSPACE` 覆盖。
- **路径解析**：`project.py show`；子目录运行能定位仓库根；无资产目录时的标记；`repos.yaml` 登记与解析。
- **运行行为**：
  - 适配层/impl/脚本从 `assets` 读，个人值从 `local` 读；台账、报告写 `workspace`。
  - 浏览器：配置/流程/controls 从 `assets` 读，profile/状态/报告/诊断包在 `workspace`；两个不同项目/工作副本互不清理对方产物；`stop/clean --all` 能枚举全部工作副本的 profile。
  - 个人配置检查：共享与私有分离、example 生成位置、`set`/`set-secret` 写入位置、漂移检查。
  - 报告多仓库：key 经注册表解析；缺失仓库给出警告；`git_hosts` 无 `repo_path` 时用仓库根；`${REPO_PATH}` 按未声明变量报错。
- **全局安装**：四个目标的全局入口位置、`all` 探测、幂等、卸载；不向业务仓库写任何文件；全局技能里 `<TOOLS_DIR>` 已替换；未渲染的技能文本在缺省占位符时能按 `DATA_TOOLS_DIR`/`config.yaml` 解析。
- **更新**：settings/缓存在 `~/.data-tools/`；版本比较与退出码不变；更新动作在工具目录执行并刷新入口。
- **迁移**：旧内嵌布局与旧全局布局端到端（共享/个人/运行三类都到位）；旧 `config.yaml` 丢弃/并入更新设置；公共浏览器旧目录不猜归属只提示；`report.yaml` 的 `${REPORT_REPOS}` 与字面绝对路径都转 key；`git_hosts.yaml` 的 `repo_path` 删除；冲突不覆盖与合并；第二份 clone 共用个人配置、分开工作副本数据；提交前安全检查有风险项时退出码 3 且不给提交指引；清理 `data-tools/`、生成入口、`.gitignore` 块；dry-run；幂等。
- **技能文档**：`tests/test_skills.py` 加断言：不再出现 `sync_project`、`data-tools/` 工具副本查找、`projects/<项目ID>`、`DATA_HOME` 向上查找等已废弃描述；命令块不含续行。
- 版本清单一致性（`test_version_sync.py`）与敏感信息扫描（`check_secrets.py`）照常通过；全量测试 `.venv/Scripts/python.exe -m pytest tests -q`。

## 12. 兼容与回退

- 环境变量：
  - `DATA_TOOLS_DIR`：保留（工具目录覆盖，主要给测试）。
  - `DATA_TOOLS_HOME`：保留，语义为「本机私有根覆盖」，不再用于查找仓库内 `.data-tools/`。
  - 新增 `DATA_TOOLS_PROJECT_KEY`、`DATA_TOOLS_WORKSPACE`。
- 旧的 `default_project` 配置不再读取；项目一律自动识别或显式指定。
- 远程地址改名或 fork 会产生新的项目 key，本机 `local`/`workspace` 目录不会自动跟着改名（旧数据不会自动删除，`repos.yaml` 里失效路径会在解析时忽略）。需要带走旧数据时手工把 `~/.data-tools/projects/<旧key>/` 目录移动到 `<新key>/`；本期不做 key 别名或自动重命名工具。
- 旧数据不做运行时自动回退：未迁移的仓库在新版本里查不到 `.data-tools/adapter.yaml`，技能提示运行迁移工具（或在仓库内从零接入）。迁移工具幂等、支持 dry-run，出问题时可保留原目录副本（迁移默认移动；建议先 `--dry-run`）。
- 若用户曾把 `DATA_TOOLS_HOME` 设成业务仓库的 `.data-tools/`（旧 DSH 沙箱绕法），新解析器会拒绝并在报错里提示改指独立目录；迁移输出和 README/usage 同步提醒这一点。
- LazyKing 版本按不兼容改动升大版本到 `3.0.0`（`scripts/bump_version.py 3.0.0`），与功能同一个提交。

## 13. 留给实现者的决定

- 项目解析代码放在 `runtime/config.py` 还是独立 `runtime/project.py`；内部函数签名与 dataclass 命名。
- `repos.yaml` 的写入原子性细节与并发更新策略。
- 迁移冲突备份的具体文件名/目录结构，以及输出文案。
- Cursor 当前版本若无法使用 `~/.cursor/skills/`，改用插件清单全局安装的具体步骤与提示文案；不得退回到写项目文件。
- 现有实现里引用「项目目录」的零散位置（打印、错误文案、测试夹具）统一改名的细节。
