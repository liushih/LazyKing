<p align="center">
  <img src="docs/assets/banner.svg" alt="LazyKing 偷懒王" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/license-MIT-D99A3D?style=flat-square" alt="License: MIT">
  <img src="https://img.shields.io/badge/Python-3.11%2B-7AA2F7?style=flat-square" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/skills-9-1B2745?style=flat-square" alt="9 skills">
</p>

<p align="center">
  <a href="#30-秒上手">快速开始</a> ·
  <a href="#能做什么">能做什么</a> ·
  <a href="#九个技能">九个技能</a> ·
  <a href="#文件放哪">文件放哪</a> ·
  <a href="#常见问题">常见问题</a> ·
  <a href="docs/usage.md">完整使用说明</a>
</p>

---

# LazyKing（偷懒王）

用白话驱动的 AI 开发工具箱：连库、造数、测页面、写报告、管代码托管和 Jenkins 发版。

支持 Claude Code、DSH（DeepSeek Harness）、Cursor、Codex。工具只在本机装一份，不向业务仓库写入任何文件；项目身份由当前仓库的 git remote 自动识别。项目地址：<https://github.com/liushih/LazyKing>。

> [!NOTE]
> **共享与私有分开**：团队规则、测试流程和脚本放在本仓库 `packs/<项目key>/`，可提交 git、可打 zip 分享；个人配置、账号密码与运行产物只放在本机 `.local/`（整目录已 gitignore），不进 git，也不进压缩包。

## 亮点

| 能力 | 说明 |
| --- | --- |
| **白话触发** | 在业务仓库里直接说需求，九个技能按意图自动路由，不需要记命令 |
| **接入一次，反复造数** | `adapter.yaml` 描述业务接口与步骤，AI 边跑边补，坑库持续沉淀 |
| **批量造数** | 并发执行、逐单台账、同一批次断点续跑、SQL 结果校验 |
| **五种存储查改库** | PostgreSQL / MySQL / Doris / Redis / MongoDB，默认只读，写操作显式 `--commit`，prod 禁止写 |
| **浏览器测试** | 沉淀可复跑流程，专用无头 Chrome 后台常驻，失败出诊断包；`--watch` 可看演示、调速与暂停 |
| **写报告** | 采集 git 提交与禅道任务，生成日报 / 周报 / 月报 / 述职，可渲染 Word / PPT |
| **代码托管与发版** | GitHub / GitLab / Gitee 分支、提交、MR、热修规则校验；按改动推断模块触发 Jenkins |
| **资产可分享** | `packs/<key>/` 只含团队规则、流程与脚本，zip 发给同事解压即用，不含任何凭据 |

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

## 30 秒上手

需要 Windows、Python 3.11+、Git。

### 1. 初始化并安装技能入口

```powershell
git clone https://github.com/liushih/LazyKing.git C:\project\LazyKing
cd C:\project\LazyKing
powershell -ExecutionPolicy Bypass -File .\setup.ps1
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Target all -Scope global
```

`setup.ps1` 建虚拟环境、装依赖，并把 `tools_dir` 写入 `.local\config.yaml`。`install.ps1` 把九个技能入口写到本机已安装的 AI 工具全局目录；重复执行幂等，更新工具后重跑即可刷新，`-Remove` 卸载。

Claude Code 也可以改用插件市场安装（与全局入口二选一）：

```text
/plugin marketplace add liushih/LazyKing
/plugin install data-tools@data-tools
```

### 2. 在业务仓库里直接说

打开业务仓库（如 `D:\project\hexin\hexincloud`）新开会话：

```text
查一下 dev 库最近 3 条提货单
```

第一次接入新业务：

```text
接入 B2D 提货单业务
```

> [!IMPORTANT]
> 账号密码只写本机 `.local\projects\<key>\.env`（用 `config.py set-secret` 填），不要写进共享资产包、git 或对话。

共享资产包默认就在 `packs/<key>/`；同事另发的 zip 解压到 LazyKing 根目录即可（zip 内自带 `packs/` 前缀）：

```powershell
Expand-Archive -Path D:\share\hexincloud-test-assets.zip -DestinationPath C:\project\LazyKing -Force
```

## 九个技能

| 技能 | 做什么 | 触发词 |
| --- | --- | --- |
| `adapter-bootstrap` | 接入业务，生成适配层与坑库 | 接入、新业务、第一次、打通 |
| `data-gen-core` | 批量造数、断点续跑、结果校验 | 造 N 条、批量、压测数据、补数据 |
| `db-access` | 查改数据库、Redis、MongoDB | 查一下、连 dev 库、改成 |
| `browser-test` | 浏览器页面测试与演示 | 测一下、走一遍、复现、回归、演示 |
| `report-writer` | 日报、周报、月报、述职 | 日报、周报、月报、述职 |
| `git-workflow` | 提交、推送、分支、MR、热修 | 提交、推送、建 MR、开分支、热修 |
| `jenkins-deploy` | 按模块触发 Jenkins 发版 | 发版、构建、部署、Jenkins |
| `project-setup` | 初始化个人配置与密钥 | 初始化个人配置、新同事接入 |
| `erp-migration` | 梳理旧 ERP 业务与迁移方案 | 梳理、旧 ERP、迁移、业务闭环检查 |

## 支持的 AI 工具

| 工具 | 全局入口 |
| --- | --- |
| Claude Code | `%USERPROFILE%\.claude\skills\<技能>\SKILL.md` |
| DSH | `%USERPROFILE%\.dsh\skills\<技能>\SKILL.md` |
| Cursor | `%USERPROFILE%\.cursor\skills\<技能>\SKILL.md` |
| Codex | `%USERPROFILE%\.codex\AGENTS.md` 的 `data-tools` 标记块 |

`-Target all` 只给探测到的工具写入口；也可用 `-Target claude,dsh,cursor,codex` 显式指定。入口写在用户目录，业务仓库不产生任何文件。

## 文件放哪

```text
<LazyKing>/                         # 工具仓库，本机全局一份
├── packs/<项目key>/                 # 项目共享资产：pack.yaml、adapter.yaml、pitfalls.md、
│                                    #   report.yaml、git_hosts.yaml、jenkins.yaml、scripts/、
│                                    #   templates/、browser/{browser.yaml,flows/}
└── .local/                          # 本机私有（整目录 gitignore）
    ├── config.yaml、repos.yaml
    └── projects/<项目key>/
        ├── personal.yaml、.env、.token*.json   # 个人配置与密钥
        └── workspaces/<工作副本id>/             # 台账、报告、浏览器 profile 与诊断包
```

```mermaid
flowchart LR
    A["业务仓库<br/>说一句白话"] --> B["AI 工具<br/>Claude Code / Cursor / DSH / Codex"]
    B --> C["skills/<br/>九个技能规则"]
    C --> D["runtime/ + scripts/<br/>执行引擎"]
    D --> E["packs/&lt;key&gt;<br/>共享规则、流程、脚本"]
    D --> F[".local/<br/>个人密钥与运行产物"]
```

- **共享资产**只写团队事实与 `${KEY}` 占位符，可提交进 LazyKing git，也可打包分发。
- **个人与运行数据**不进任何 git 与资产包；同项目多份 clone 共用个人配置、各自隔离运行目录。
- 仍兼容旧布局 `<业务仓库>/.data-tools/`；完整路径规则、迁移与配置项见[使用说明](docs/usage.md)。

## 分享项目资产给同事

```powershell
# 单个项目（在业务仓库目录运行；zip 内路径 packs/<key>/...）
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" pack --output D:\share\hexincloud-test-assets.zip

# 全部项目
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" pack --all --output D:\share\all-test-assets.zip
```

打包自动跳过 `personal.yaml`、`.env`、`.token*`、状态与报告、浏览器 profile/诊断包，并拒绝共享文件里的本机绝对路径。接收方 clone LazyKing 并安装后，把 zip 解压到 LazyKing 根目录，再运行 `config.py check` 补自己的个人配置即可（或对 AI 说「初始化个人配置」）。

## 常见问题

**换机器或换目录还能用吗？**
能。默认路径由工具自身位置推导（`packs/`、`.local/`），项目身份来自 git remote，不依赖本机绝对路径。

**密码会被提交或打进 zip 吗？**
不会。密码、令牌、`personal.yaml` 只在 `.local/`（已 gitignore），打包与导入都会过滤并校验。

**第一次跑浏览器测试要重新登录？**
登录态保存在 `<workspace>/browser/profiles/<env>`，首次需要登录一次，之后复用。

**DSH 沙箱写不了 `.local/` 怎么办？**
只读查库不受影响；需要写台账或报告时把 `DATA_TOOLS_HOME` 指到仓库内独立的本地目录（如 `<业务仓库>/.data-tools-local`，自行忽略），不要指向共享资产目录。

**其他 AI 工具能识别吗？**
目前只覆盖 Claude Code、DSH、Cursor、Codex 四种入口；其他工具不会自动触发。

## 文档

| 想了解 | 看 |
| --- | --- |
| 九个技能、接入流程、适配层写法 | [使用说明](docs/usage.md) §1–§3 |
| 造数、校验、数据库（含 Doris） | §4–§6 |
| 报告、代码托管、Jenkins 发版 | §10、§11、§14 |
| 浏览器测试、显示与布局检查及演示 | §13 |
| 资产包、多份 clone、迁移与配置 | §8、§12 |
| 贡献约定、版本与仓库边界 | [CONTRIBUTING.md](CONTRIBUTING.md) |
| 设计与计划 | [docs/superpowers/specs](docs/superpowers/specs/) · [plans](docs/superpowers/plans/) |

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
| `packs/` | 各项目共享资产包 |
| `hexin-*` | 旧工具，历史遗留，不作新代码参考 |

改运行行为时用 `scripts/bump_version.py` 同步升版本号并放在同一提交；提交后由维护者决定是否推送。详细边界见 [CONTRIBUTING.md](CONTRIBUTING.md)。

---

<p align="center">
  <sub>MIT Licensed · 少写命令，多说白话</sub>
</p>
