# LazyKing（偷懒王）

LazyKing（偷懒王）是一套 AI 开发工具箱：用白话让 AI 帮你连库、造数、测页面、写报告、管代码托管和 Jenkins 发版。支持 Claude Code、Cursor、Codex、DeepSeek Harness。

GitHub：<https://github.com/liushih/LazyKing>

## 边界先说清楚

- **进 LazyKing 仓库**：通用运行时代码、技能规则、模板、测试，以及各业务的项目共享测试资产包（放在 `packs/<key>/`，如 `packs/hexincloud/`）；判断标准是「换一个项目还能直接用」。
- **项目共享资产包**：非密共享资产（`adapter.yaml`、`pitfalls.md`、`report.yaml`、`git_hosts.yaml`、`jenkins.yaml`、`personal.example.yaml`、`.env.example`、`scripts/`、`templates/`、`browser/` 下的配置与流程）默认放在 LazyKing 仓库的 `packs/<key>/`，含 `pack.yaml`，可通过 git 或 zip 分发。用 `scripts/project.py pack`（单个项目）或 `pack --all`（全部项目）打包，解压到 LazyKing 根目录即可使用；工具也兼容旧布局 `<业务仓库>/.data-tools/`。
- **不进任何 git，也不进共享资产包**：个人配置与密钥（`personal.yaml`、`.env`、`.token.json`）、台账、报告产物、浏览器登录态与诊断包，默认放本机 `<TOOLS_DIR>/.local/`（整个目录已被 `.gitignore` 忽略）。旧的 `~/.data-tools/` 不再作为默认位置。

## 能做什么

| 你说 | 它做 |
| --- | --- |
| 查一下 dev 库最近 3 条提货单 | 连库执行 SQL，返回结果 |
| 把这个 SQL 文件跑一下 | 读取文件执行，支持多语句 |
| 在 dev 造 100 张提货单，跑到 UPLOADED | 并发造数，逐单记台账 |
| 同一批次重跑，把失败的补上 | 跳过已完成，只补失败 |
| 测一下 B2D 待发货 | 打开 Chrome 复跑已沉淀流程，失败出诊断包 |
| 写这周的周报，顺便出 Word | 采集提交与禅道任务，生成并渲染 |
| 把这个改动提交并推到 dev | 检查提交规范，回显后推送 |
| 发版我这个需求的模块到 dev | 按改动推断模块，确认后触发 Jenkins 构建 |
| 接入 XX 新业务 | 陪你跑通，生成该业务的规则和坑库 |

## 快速开始

需要 Windows、Python 3.11+、Git。

### 1. 初始化工具目录

```powershell
git clone https://github.com/liushih/LazyKing.git C:\project\LazyKing
cd C:\project\LazyKing
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

建虚拟环境、装依赖，并把工具目录写入 `<TOOLS_DIR>/.local/config.yaml`；默认本机私有数据与共享资产包分别在 LazyKing 的 `.local/` 与 `packs/`。

### 2. 全局安装技能入口

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Target all -Scope global
```

`-Scope` 只支持 `global`；`-Target all` 会自动探测本机已安装的 AI 工具（检查对应用户目录），只给探测到的写入口；一个都没探测到时打印可选项，不报错。也可以用 `-Target claude,dsh,cursor,codex` 显式指定。重复安装幂等，更新工具后重跑即可刷新入口；卸载用 `-Remove`（如 `install.ps1 -Target all -Remove`）。

各工具的全局入口位置见[全局安装支持的四种 AI 工具](#全局安装支持的四种-ai-工具)。Claude Code 也可以改用插件市场安装（二选一）：

```text
/plugin marketplace add liushih/LazyKing
/plugin install data-tools@data-tools
```

### 3. clone 业务仓库，直接使用

用 git clone 拿到业务仓库（或打开已有仓库）。共享资产包默认就在 LazyKing 仓库的 `packs/<key>/`；如果同事另外发来 zip，解压到 LazyKing 根目录即可（zip 内以 `packs/` 开头）：

```powershell
Expand-Archive -Path D:\share\hexincloud-test-assets.zip -DestinationPath <TOOLS_DIR> -Force
```

然后在仓库目录里新开会话，直接说：

```text
接入 B2D 提货单业务
```

按提示给接口地址、账号即可；账号密码只写本机 `<TOOLS_DIR>/.local/projects/<key>/.env`（用 `config.py set-secret`），不要写进共享资产包、git 或对话。接入完成后就能直接说「造 100 张提货单」。项目身份由当前仓库的 git remote 自动识别，不需要手填项目 ID；资产包的 `pack.yaml` 用 `remotes` 把仓库映射到短 key（例如 `hexincloud`、`legacy-erp`、`overseas-wms`），同一项目的多份 clone 共用资产包与个人配置、运行目录各自隔离。

> 工具只在本机全局装一份，不再复制进业务仓库。技能入口和插件只分发规则，不带 Python 依赖，所以工具仓库必须 clone 到本机并跑过 `setup.ps1`。

## 全局安装支持的四种 AI 工具

| 工具 | 全局入口 | 说明 |
| --- | --- | --- |
| Claude Code | `%USERPROFILE%\.claude\skills\<技能>\SKILL.md` | 与插件市场二选一；插件方式读到源 `skills/`，`<TOOLS_DIR>` 按 `DATA_TOOLS_DIR` > `config.yaml` 的 `tools_dir` 解析 |
| DSH（DeepSeek Harness） | `%USERPROFILE%\.dsh\skills\<技能>\SKILL.md` | 新开会话即生效，可输入 `/db-access` 或按描述自动触发 |
| Cursor | `%USERPROFILE%\.cursor\skills\<技能>\SKILL.md` | 若本机 Cursor 只认插件，用仓库自带的 `.cursor-plugin/plugin.json` 安装 |
| Codex | `%USERPROFILE%\.codex\AGENTS.md` 的 `data-tools` 标记块 | 块内列出技能名与描述；卸载会移除该块 |

安装脚本渲染入口时会把 `<TOOLS_DIR>` 替换成实际工具目录。所有入口都写在用户目录，不在业务仓库生成任何文件。

## 项目资产包与本机私有数据

**项目共享测试资产**默认放在 LazyKing 仓库的 `packs/<key>/` 下，一个项目一个目录（例如 `packs/hexincloud`、`packs/legacy-erp`、`packs/overseas-wms`）。包内只有非密共享文件，可直接提交进 LazyKing git，也方便整目录打 zip 发给同事：

```text
packs/<项目key>/                        # 默认的测试资产包根目录（= <TOOLS_DIR>/packs）
├── pack.yaml                           # 清单：version/key/name/remotes（仓库 remote → 短 key）
├── adapter.yaml                        # 业务规则，${VAR} 占位
├── pitfalls.md                         # 造数/接口坑库
├── report.yaml / git_hosts.yaml / jenkins.yaml   # 团队事实 + ${KEY}
├── personal.example.yaml               # 个人键清单
├── .env.example                        # 密钥键清单
├── scripts/                            # impl 脚本、认证脚本、业务模块
├── templates/                          # 报告模板
└── browser/                            # browser.yaml、flows/、controls.md、pitfalls.md
```

旧的 `<业务仓库>/.data-tools/` 仍作为对应 key 没有资产包时的兜底兼容；`set-assets-dir` 或 `DATA_TOOLS_ASSETS_DIR` 可把资产根指到别处。共享文件只写团队事实与 `${KEY}` 占位符，不写密码、令牌、个人账号、个人标识或本机绝对路径。`pack.yaml` 的 `remotes` 声明这个包对应哪些 git remote；项目 key 可以是短 key，不再强求等于归一化 remote。

用项目资产包命令管理：

```powershell
# 查看所有项目包
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" list
# 在业务仓库目录里，把当前项目共享资产打包成 zip（zip 内路径为 packs/<key>/...）
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" pack --output D:\share\hexincloud-test-assets.zip
# 把 packs/ 下所有项目包打进一个 zip
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" pack --all --output D:\share\all-test-assets.zip
# 同事收到 zip 后解压到 LazyKing 根目录即可直接使用（zip 内自带 packs/ 前缀）
Expand-Archive -Path D:\share\all-test-assets.zip -DestinationPath <TOOLS_DIR> -Force
# 也可以只导入单个项目包到资产目录（覆盖时加 --replace）
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" import-pack D:\share\hexincloud-test-assets.zip
```

个人与运行数据默认放 `<TOOLS_DIR>/.local/`（整个目录在 `.gitignore` 中，可用 `DATA_TOOLS_HOME` 覆盖）：

```text
<TOOLS_DIR>/.local/
├── config.yaml                        # tools_dir、assets_dir 与 data_tools 更新设置
├── repos.yaml                         # 本机仓库注册表：项目 key → 本机仓库根路径
├── backups/                           # 仅本机迁移备份（可选）
└── projects/<项目key>/                 # 例：projects/hexincloud/ 或 projects/github.com/owner/repo/
    ├── personal.yaml                  # 个人非敏感值（同项目所有 clone 共用）
    ├── .env                           # 密码、令牌（同项目所有 clone 共用）
    ├── .token.json                    # 禅道等 token 缓存
    └── workspaces/<工作副本id>/        # 例：hexincloud-3f9a1c/
        ├── ledger.csv                 # 造数台账
        ├── state.json                 # 运行状态
        ├── reports/                   # 报告产物与采集缓存
        └── browser/                   # profile、运行结果、诊断包、探索快照、trace、断点
```

- **共享资产包只写团队事实与 `${KEY}` 占位符**；AI 按技能维护 `<assets>/`。默认放 `packs/<key>/` 可随 LazyKing git 提交或打包；旧布局则由你通过 `git-workflow` 提交进业务仓库。
- **个人配置与密钥只写 `<local>`**：`project-setup` 会生成 `<TOOLS_DIR>/.local/projects/<项目key>/personal.yaml` 与 `.env`，并把团队示例里的键清单带过来；密码用 `config.py set-secret` 填，不要贴进对话。
- **打包/导入自带排除与校验**：`project.py pack` / `pack --all` 跳过个人/运行文件，并拒绝共享文件里的本机绝对路径；`import-pack` 拒绝包含 `.env`、`personal.yaml`、`.token*`、状态/报告等文件或本机绝对路径的压缩包，并校验 `pack.yaml`。旧布局的 `.data-tools/.gitignore` 仅作为防误提交兜底。
- 用 `scripts/project.py show --json` 可查看当前解析出的 `key`、`assets`、`assets_source`、`local`、`workspace`；`list --json` 可查看所有项目包及本机配置是否就绪。步骤与同事接入流程见 [使用说明 §12](docs/usage.md#十二项目资产本机私有数据与迁移)。

## 同项目多份 clone

比如同时有 `hexincloud` 和 `hexincloud-dev` 两份 clone：项目 key 相同，所以共用同一份个人配置与密钥；工作副本 id 默认是 `<仓库目录名>-<哈希>`，台账、报告、浏览器 profile 与断点各用各的，互不覆盖、互不清理。需要固定名字时设置 `DATA_TOOLS_WORKSPACE`。`repos.yaml` 会自动登记本机见过的仓库路径，供报告采集等跨仓库场景把项目 key 解析回本机路径。

## 从旧布局迁移

3.1.0 起推荐外部资产包，旧的仓库 `.data-tools/` 仍兼容。3.0.0 之前的布局（仓库内 `data-tools/` 工具副本、`.data-tools/projects/<旧项目ID>/`、生成的技能入口、`.gitignore` 的 data-tools 块）用迁移工具一次性处理：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/migrate_project.py" --project-dir C:\project\<业务仓库> --dry-run
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/migrate_project.py" --project-dir C:\project\<业务仓库>
```

迁移工具会按新布局搬运共享/个人/运行三类文件，保留已有目标不覆盖，清理旧 `data-tools/` 副本、技能入口和 `.gitignore` 块；发现共享文件里仍有风险项时退出码 3 并提示先处理干净。需要时用 `--project-key <key>`、`--legacy-project-id <旧ID>`、`--workspace <id>` 指定。详见 [使用说明 §12](docs/usage.md#十二项目资产本机私有数据与迁移)。

## 九个技能

| 技能 | 触发词 |
| --- | --- |
| `adapter-bootstrap` 接入业务 | 接入、新业务、第一次、打通 |
| `data-gen-core` 批量造数 | 造 N 条、批量、压测数据、补数据 |
| `db-access` 查改库 | 查一下、连 dev 库、改成、看 redis / mongo |
| `browser-test` 浏览器测试 | 测一下、走一遍、浏览器验证、复现、回归 |
| `report-writer` 写报告 | 日报、周报、月报、述职 |
| `git-workflow` 代码托管 | 提交、推送、建 MR、开分支、同步热修 |
| `jenkins-deploy` Jenkins 发版 | 发版、构建、部署、Jenkins |
| `project-setup` 个人配置 | 初始化个人配置、新同事接入、配置我的账号 |
| `erp-migration` 旧 ERP 迁移 | 梳理、旧 ERP、迁移、搬到重构、业务闭环检查 |

## 配置

通常不用改。需要时用环境变量覆盖：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATA_TOOLS_DIR` | `<TOOLS_DIR>/.local/config.yaml` 的 `tools_dir` | 工具目录；技能定位执行入口，插件市场/Codex 源技能在未渲染时按它查找工具目录 |
| `DATA_TOOLS_HOME` | `<TOOLS_DIR>/.local` | 本机私有根：`config.yaml`、`repos.yaml`、`projects/<项目key>/`；不用于查找共享资产 |
| `DATA_TOOLS_ASSETS_DIR` | `<TOOLS_DIR>/.local/config.yaml` 的 `assets_dir`，未设置时为 `<TOOLS_DIR>/packs` | 项目共享测试资产包根目录；每个项目位于 `<assets_dir>/<项目key>/`，优先于配置文件 |
| `DATA_TOOLS_PROJECT_KEY` | 从当前仓库 git remote 匹配 `pack.yaml` 的 remotes（或兼容旧 remote 归一化） | 显式覆盖项目 key（等价于命令的 `--project <key>`）；也支持在项目包目录内直接运行 |
| `DATA_TOOLS_WORKSPACE` | `<仓库目录名>-<哈希>` | 显式覆盖工作副本 id，用作运行数据目录名，必须是合法的单段目录名 |

项目身份来自当前仓库的 git remote 与 `pack.yaml` 的 `remotes` 映射（支持短 key，如 `hexincloud`、`legacy-erp`、`overseas-wms`，与磁盘位置无关）；没有 pack.yaml 时兼容旧的归一化 key（`host/owner/repo`）。命令默认在业务仓库根或其子目录自动识别项目，也可以直接在资产包目录内运行或传 `--project <key>`。四个路径：仓库根 `<root>`、项目共享资产 `<assets>`（默认 `<TOOLS_DIR>/packs/<key>/`，或旧布局 `<root>/.data-tools/`）、项目私有 `<TOOLS_DIR>/.local/projects/<项目key>/`、工作副本运行目录 `<local>/workspaces/<工作副本id>/`。

`DATA_TOOLS_HOME` 解析后不能等于或位于当前项目的共享资产目录（`.data-tools/` 或测试资产包）内，否则解析器直接报错。

**DSH 沙箱说明**：DSH 的 `workspace-write` 沙箱只允许写工作区和临时目录，而默认的 `<TOOLS_DIR>/.local` 可能在业务工作区外。需要写台账、报告或浏览器运行产物时，把 `DATA_TOOLS_HOME` 指到仓库内独立的本地目录（例如 `<仓库>/.data-tools-local`，由你自行忽略、不进 git），或让该会话使用完全访问权限。**不能指向共享资产目录（旧布局 `<仓库>/.data-tools/` 或测试资产包 `<assets_dir>/<key>/`）**，解析器会拒绝。只读查库不受影响。

## 文档地图

| 想了解 | 看 |
| --- | --- |
| 安装、触发词、快速上手 | 本页 + [使用说明](docs/usage.md) |
| 接入业务、适配层写法 | [使用说明 §2-3](docs/usage.md#二第一次接入业务) |
| 造数、校验、数据库 | [§4](docs/usage.md#四批量造数) · [§5](docs/usage.md#五结果校验) · [§6](docs/usage.md#六数据库访问) |
| 写报告 | [§10](docs/usage.md#十写报告) |
| 代码托管 | [§11](docs/usage.md#十一代码托管) |
| 项目资产、多份 clone 与迁移 | [§12](docs/usage.md#十二项目资产本机私有数据与迁移) |
| 浏览器测试 | [§13](docs/usage.md#十三浏览器测试) |
| Jenkins 发版 | [§14](docs/usage.md#十四jenkins-发版) |
| 贡献、版本与边界 | [CONTRIBUTING.md](CONTRIBUTING.md) |
| 设计与计划 | [specs](docs/superpowers/specs/) · [plans](docs/superpowers/plans/) |

## 开发

```powershell
.venv/Scripts/python.exe -m pytest tests -q
.venv/Scripts/python.exe scripts/check_secrets.py
```

| 目录 | 用途 |
| --- | --- |
| `skills/` | 技能规则、契约文档、模板 |
| `runtime/` | 执行引擎 |
| `scripts/` | 命令行入口 |
| `hexin-*` | 旧工具，用法见各自目录 |

提交前先读 [CONTRIBUTING.md](CONTRIBUTING.md)：只有通用能力进 LazyKing 仓库；项目共享资产放进可配置的测试资产包（兼容旧仓库 `.data-tools/`），个人与运行数据不进任何 git 或共享资产包。

## License

MIT，见 [LICENSE](LICENSE)。
