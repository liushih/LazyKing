# 项目布局与路径解析

全局安装的 LazyKing 工具、项目共享测试资产包、本机私有数据三者的目录约定，以及技能共用的「第 0 步：环境检查」细节。

**工具装在本机一份，不再复制进业务仓库；共享测试资产默认放在 LazyKing 仓库的 `packs/<key>/` 资产包（含 `pack.yaml`，可随 git 提交或用 `project.py pack` / `pack --all` 打成 zip 分享，zip 内为 `packs/<key>/...`，解压到 LazyKing 根目录即用）；也可用 `assets_dir` 指到外部目录，旧布局 `<仓库>/.data-tools/` 仍兼容。个人配置、密钥、台账、报告与浏览器运行产物只在本机 `<TOOLS_DIR>/.local/`（整目录 gitignore），不进入任何 git 或资产包。**

## 目录布局

```text
<TOOLS_DIR>/                          # LazyKing 仓库，本机全局一份，不复制进业务仓库
├── skills/                           # 规则源（含 _references、_TEMPLATE）
├── runtime/
├── scripts/                          # 含 project.py、install.py、update.py 等
├── requirements.txt
├── setup.ps1                         # 首次初始化：建 .venv、写 tools_dir
├── bootstrap.ps1                     # 全局工具目录 venv 检查/引导
├── update.ps1                        # 全局工具自更新
├── install.ps1                       # 写入各 AI 工具的用户级全局入口
└── .venv/                            # 本机生成，不提交

<TOOLS_DIR>/packs/                      # 默认测试资产根目录（可用 config.yaml 的 assets_dir 或 DATA_TOOLS_ASSETS_DIR 覆盖）
└── <key>/                            # 项目共享测试资产包，例：hexincloud / legacy-erp / overseas-wms
    ├── pack.yaml                     # 清单：version: 1、key、name、remotes（git remote 列表）
    ├── adapter.yaml                  # 业务规则，${VAR} 占位
    ├── pitfalls.md                   # 造数/接口坑库
    ├── report.yaml                   # 报告配置：团队事实 + 项目 key 列表
    ├── git_hosts.yaml                # 代码托管配置：团队事实 + ${KEY}
    ├── jenkins.yaml                  # Jenkins 模块映射：团队事实 + ${KEY}
    ├── personal.example.yaml         # 个人键清单（只写键名/说明/默认值来源）
    ├── .env.example                  # 密钥键清单（只写键名）
    ├── scripts/                      # impl 脚本、认证脚本、业务模块
    ├── templates/                    # 报告模板 *.md
    └── browser/
        ├── browser.yaml              # 环境、登录、默认参数（${VAR} 占位）
        ├── flows/*.yaml              # 可复跑浏览器流程
        ├── controls.md               # 控件操作记录（失败后累积，团队共享）
        └── pitfalls.md               # 浏览器坑库（团队共享）

<业务仓库>/.data-tools/                 # 旧布局兼容：未找到对应外部资产包时兜底使用
    ├── .gitignore                    # 保险：忽略误放的私密文件（仅旧布局）
    └── ...                           # 同上共享资产结构

<TOOLS_DIR>/.local/                        # 本机私有根，可用 DATA_TOOLS_HOME 覆盖
├── config.yaml                       # 本机配置：tools_dir、assets_dir、data_tools 更新设置
├── .update-check.json                # 更新检查缓存
├── repos.yaml                        # 本机仓库注册表：项目 key → 本机仓库根路径列表
├── backups/                          # 仅本机迁移备份（可选）
└── projects/<项目key>/                # 例：projects/hexincloud/
    ├── personal.yaml                 # 个人非敏感值（同项目所有副本共用）
    ├── .env                          # 账号密码、令牌（同项目所有副本共用）
    ├── .token.json                   # 禅道等 token 缓存
    └── workspaces/<工作副本id>/        # 按 checkout 隔离，例：hexincloud-3f9a1c/
        ├── ledger.csv                # 造数台账
        ├── state.json                # 造数/探针运行状态
        ├── reports/                  # 报告产物与采集缓存（含 .collect/、.audience、.role）
        └── browser/                  # 浏览器运行产物
            ├── profiles/<env>/       # Chrome 登录态/profile
            ├── reports/              # 运行结果 JSON
            ├── artifacts/            # 失败诊断包
            ├── probes/               # 探索快照
            ├── traces/               # trace 文件
            └── state/                # 断点续跑状态
```

## 项目身份与四个路径

项目身份由当前 git 仓库的 remote 与 `pack.yaml` 的 `remotes` 映射得到（支持短 key，如 `hexincloud`、`legacy-erp`、`overseas-wms`；没有 pack.yaml 时兼容归一化 key `github.com/owner/repo`），与磁盘位置无关。也可以直接在资产包目录内运行。工作副本 id 默认是 `<仓库目录名>-<哈希>`（无仓库时按资产包目录计算），同一目录固定，同项目不同 clone 各用各的 workspace；`DATA_TOOLS_PROJECT_KEY`、`DATA_TOOLS_WORKSPACE` 可显式覆盖。

解析优先级：`--project <key>` > `DATA_TOOLS_PROJECT_KEY`。未显式指定时，在 git 仓库内优先用 git remote 匹配 `pack.yaml` 的 `remotes`，再回退旧布局 remote 归一化 key；不在 git 仓库，或当前就在 `<assets_dir>/<key>/` 项目包内时才直接采用当前/上级目录的 `pack.yaml`。显式 key 对应 `<assets_dir>/<key>/`。共享资产优先使用 `<TOOLS_DIR>/packs/<key>/`（或自定义 `<assets_dir>/<key>/`，含 `pack.yaml`），没有对应包时兼容 `<仓库>/.data-tools/`。

`scripts/project.py show --json` 打印解析结果，技能和排障都以它为准：

```json
{
  "key": "hexincloud",
  "root": "D:/project/hexin/hexincloud",
  "assets": "D:/project/LazyKing/packs/hexincloud",
  "local": "D:/project/LazyKing/.local/projects/hexincloud",
  "workspace": "D:/project/LazyKing/.local/projects/hexincloud/workspaces/hexincloud-a4eeaad9",
  "assets_exists": true,
  "assets_source": "pack",
  "pack_manifest": "D:/project/LazyKing/packs/hexincloud/pack.yaml"
}
```

| 概念 | 占位符 | 路径 | 用途 |
|---|---|---|---|
| 仓库根 | `<root>` | 当前 git checkout 根；无仓库时是资产包目录 | 业务仓库 / 资产包 |
| 项目资产 | `<assets>` | `<TOOLS_DIR>/packs/<key>/`（或自定义 `<assets_dir>/<key>/`；旧布局 `<root>/.data-tools/`） | 共享规则、脚本、模板；`assets_source` 为 `pack` 或 `repo` |
| 项目私有 | `<local>` | `<TOOLS_DIR>/.local/projects/<项目key>/` | 个人值、密钥、token；不进任何 git |
| 工作副本 | `<workspace>` | `<local>/workspaces/<工作副本id>/` | 台账、报告、浏览器运行产物；不进任何 git |

命令默认自动识别当前仓库或资产包的项目；需要覆盖时才传 `--project <key>`。不在 git 仓库且不在资产包内时按 `project.py` 的报错处理（进业务仓库、补 remote 或显式传 `--project <key>`）。

`DATA_TOOLS_HOME` 只覆盖本机私有根 `<TOOLS_DIR>/.local`。私有根不能指向共享资产目录（旧布局 `.data-tools/` 或测试资产包）；沙箱只允许写工作区时可指向仓库外或仓库内独立的本地目录（如 `<仓库>/.data-tools-local`）。

## 共享与私有的边界

- 共享资产（`<assets>/`）：`pack.yaml`（资产包清单，旧布局可无）、`adapter.yaml`、`pitfalls.md`、`report.yaml`、`git_hosts.yaml`、`jenkins.yaml`、`personal.example.yaml`、`.env.example`、`scripts/`、`templates/`、`browser/` 下的配置、流程、`controls.md`、`pitfalls.md`。只放团队事实与 `${VAR}` 占位符，不写密码、令牌、个人账号、个人标识或本机绝对路径；由 AI 按技能写入。默认 `packs/<key>/` 可随 LazyKing git 提交，或用 `project.py pack` / `pack --all` 打包分发（自动排除个人/运行文件并拒绝本机绝对路径）；旧布局由用户通过 `git-workflow` 提交并推送。
- 个人配置（`<local>/`）：`personal.yaml`（非敏感个人值）、`.env`（密钥）、`.token.json`（token 缓存）。同项目所有 clone 共用，只在本机，不提交进任何 git 或资产包。
- 运行产物（`<workspace>/`）：`ledger.csv`、`state.json`、`reports/`（含 `.collect/`、`.audience`、`.role`）、`browser/` 下的 profile、reports、artifacts、probes、traces、state。按工作副本隔离，同项目多个 clone 并行互不干扰，不提交进任何 git 或资产包。
- 根目录 `.gitignore` 忽略 `.local/` 与 `packs/**` 下的个人/运行文件，不要用 `git add -f` 绕过；旧布局的 `<assets>/.gitignore` 继续兜底。打包时 `project.py pack` / `pack --all` 过滤个人/运行文件与绝对路径，`import-pack` 拒绝包含这些内容的压缩包。
- 复杂业务的 impl 模块（如登录客户端、链路封装）放 `<assets>/scripts/`；不要写死旧工具路径，也不假设资产目录在业务仓库内。凭据读 `<local>/.env`，token 缓存写 `<local>/.token.json`。

## 全局安装与技能入口

工具目录只在本机安装一份，技能入口写到各 AI 工具的用户目录（业务仓库之外）：

| 目标 | 全局入口 |
|---|---|
| `claude` | `~/.claude/skills/<技能>/SKILL.md`（也支持 Claude 插件市场安装） |
| `dsh` | `~/.dsh/skills/<技能>/SKILL.md` |
| `cursor` | `~/.cursor/skills/<技能>/SKILL.md` |
| `codex` | `~/.codex/AGENTS.md` 的 `data-tools` 标记块 |

```powershell
powershell -ExecutionPolicy Bypass -File <TOOLS_DIR>/install.ps1 -Target all -Scope global
```

`install.py` 渲染全局技能时把 `<TOOLS_DIR>` 替换为实际工具目录；插件市场与 Codex 全局块读到的是源 `skills/`，保留字面占位符，按下面的兜底规则解析。业务仓库不再生成 `.claude/skills/`、`.cursor/rules/`、`.dsh/skills/` 或 `AGENTS.md` 块。

## `<TOOLS_DIR>` 的解析

`<TOOLS_DIR>` 是本机全局安装的 LazyKing 工具目录，按顺序确定：

1. 安装脚本渲染的全局入口已替换为实际路径，直接使用。
2. 仍是字面占位符时（插件市场/Codex 全局块），读环境变量 `DATA_TOOLS_DIR`。
3. 仍找不到时读 `<TOOLS_DIR>/.local/config.yaml` 的 `tools_dir`（`setup.ps1` 会写入）。
4. 仍找不到就提示用户先运行 LazyKing 的 `setup.ps1` 或设置 `DATA_TOOLS_DIR`，不向上查找 `data-tools/`。

命令里保留 `<TOOLS_DIR>` 占位符，不写死本机绝对路径；换机器或 clone 到别的目录都不会失效。

## Python 检查

解释器优先用全局工具目录的虚拟环境：

- Windows：`<TOOLS_DIR>/.venv/Scripts/python.exe`
- POSIX：`<TOOLS_DIR>/.venv/bin/python`

没有 venv 时依次检查 `py -3.11 --version`、`py -3 --version`、
`python --version`、`python3 --version`，要求 **Python 3.11+**。

`py -3` 可能指向旧版本，必须解析 `--version` 输出后再判断，不能只看命令是否存在。

都没有或版本过低时：

1. 提示用户到 <https://www.python.org/downloads/> 下载安装 Python 3.11+。
2. 提醒安装时勾选 **Add python.exe to PATH**。
3. 停止当前任务，不代装、不自动下载、不修改系统 PATH。

## bootstrap.ps1

有 Python 3.11+ 但没有 `.venv` 时，运行：

```powershell
powershell -ExecutionPolicy Bypass -File <TOOLS_DIR>/bootstrap.ps1
```

脚本只面向全局工具目录：创建 `.venv`、升级 pip、安装 `requirements.txt`；不再接受 `-ProjectId`，也不再创建任何项目目录。幂等：`.venv` 已存在时只补装依赖。

`-CheckOnly` 的退出码：

| 退出码 | 含义 |
|---|---|
| 0 | `.venv` 路径已存在（不保证其中的解释器可正常使用） |
| 1 | 未检测到 Python 3.11+ |
| 2 | Python 可用，但 `.venv` 不存在 |

## update.ps1

技能第 0 步用下面这条命令顺带检查版本：

```powershell
<TOOLS_DIR>/update.ps1 -CheckOnly -Quiet
```

- `-CheckOnly`：只检查，不更新；有新版本时退出码 10。
- `-Quiet`：无新版本时不输出；有新版本仍打印提示。

有新版本时，技能询问用户「发现新版本，是否现在更新？」。用户确认后运行 `update.ps1`，只更新全局工具目录（`git pull --ff-only`、补装依赖、刷新全局技能入口），不触碰任何业务仓库，也不提交任何业务仓库文件。用户拒绝则继续，本次会话不再追问。脚本不存在、无新版本、检查失败或 `update_check` 关闭时继续。

更新设置读 `<TOOLS_DIR>/.local/config.yaml` 的 `data_tools` 段（`source`、`update_check`、`check_interval_hours`、`failure_cooldown_minutes`），缓存写 `<TOOLS_DIR>/.local/.update-check.json`。更新检查成功按 `check_interval_hours`（默认 24 小时）缓存；失败按 `failure_cooldown_minutes`（默认 15 分钟）冷却，避免离线时每次技能启动都等网络。设置 `update_check: false` 可彻底关闭检查。

## 个人配置

共享 yaml 与示例文件在 `<assets>/`；个人值在 `<local>/personal.yaml`，密钥在 `<local>/.env`。共享 yaml 只写团队事实与 `${KEY}`；`personal.example.yaml` 与 `.env.example` 是共享资产，由维护人通过 `config.py example --write` 或迁移工具维护，只写键名与说明。新增变量时按是否密钥更新对应 example；`config.py check` 会校验共享配置与 example 的覆盖关系。首次使用或提示缺个人配置时运行 `project-setup`：缺 `<local>/.env` 时从 `<assets>/.env.example` 复制，不覆盖已有 `.env`；不要让用户修改共享 yaml。

## 浏览器测试的数据边界

- 共享在 `<assets>/browser/`：`browser.yaml`、`flows/*.yaml`、`controls.md`、`pitfalls.md`，以及 `<assets>/scripts/` 下的 impl；外部资产包由维护人打包分发，旧布局提交进业务仓库 git。
- 本机运行产物在 `<workspace>/browser/`：`profiles/<env>/`、`reports/`、`artifacts/`、`probes/`、`traces/`、`state/`；不提交进任何 git 或资产包。
- profile 默认路径 `<workspace>/browser/profiles/<env>`，同项目不同 clone 各自独立；`browser.yaml` 的 `defaults.profile` 可覆盖。
- `browser.yaml` 只写团队地址和 `${VAR}`；新增键时按是否密钥更新 `<assets>/.env.example` 或 `<assets>/personal.example.yaml`。

## adapter-bootstrap 的额外约定

接入完成后，按变量是否密钥维护 `<assets>/.env.example` 或 `<assets>/personal.example.yaml`；只写键名与说明，不写值。写好的共享文件若在旧布局 `.data-tools/` 中按 `git-workflow` 提交进业务仓库；若在外部资产包中由维护人用 `project.py pack` 分发；`personal.yaml`、`.env` 只留在 `<local>`，不提交也不进包。新增或改名变量时先更新对应 example，再让用户运行 `project-setup` 或填 `<local>/.env`。
