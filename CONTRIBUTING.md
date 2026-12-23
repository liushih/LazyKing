# 贡献约定

本仓库服务于多个项目，代码部分必须与具体项目无关。业务项目的共享测试资产包默认放在本仓库的 `packs/<项目key>/`（含 `pack.yaml`，可直接提交 git 或打包分享），兼容旧的业务仓库 `.data-tools/` 布局与外部 `assets_dir`；个人配置、密钥与运行数据只放本机 `<TOOLS_DIR>/.local/`（已在 `.gitignore` 中）。

## 一、仓库边界

| 内容 | 进 LazyKing git | 进业务仓库 git | 说明 |
| --- | --- | --- | --- |
| `runtime/`、`scripts/` 通用代码 | 是 | — | 换项目还能直接用 |
| `skills/` 规则与模板 | 是 | — | 用 `<项目key>`、`<业务对象>` 等占位符 |
| `tests/`、`docs/superpowers/` | 是 | — | 测试、设计与计划 |
| 插件与市场清单 | 是 | — | `.claude-plugin/`、`.cursor-plugin/`、`.codex-plugin/` |
| 项目共享测试资产包 `packs/<项目key>/`（含 `pack.yaml`） | 是 | 否 | `adapter.yaml`、`pitfalls.md`、`report.yaml`、`git_hosts.yaml`、`jenkins.yaml`、`personal.example.yaml`、`.env.example`、`scripts/`、`templates/`、`browser/` 下的配置与流程等非运行文件；不得含密钥与本机绝对路径 |
| 业务仓库 `.data-tools/`（旧布局兼容） | 否 | 可选 | 对应 key 没有资产包时的兜底共享目录；规则同样适用于其中所有文件 |
| 个人与运行数据 | 否 | 否 | `personal.yaml`、`.env`、`.token.json`、`ledger.csv`、`state.json`、`reports/`、浏览器运行产物、`<TOOLS_DIR>/.local/`；不得进入 git，也不得进入共享资产包 |
| `data-tools/` 工具副本、生成的技能入口 | 否 | 否 | 已废弃：工具全局装在本机一份，迁移工具会清理历史残留 |

判断标准：

- **LazyKing 通用代码**：换一个项目，这份代码还能用，不需要改。
- **项目资产**：共享测试资产默认放 `packs/<项目key>/`（`project.py set-assets-dir` 可指到外部目录），团队成员用 `project.py pack` / `pack --all` / `import-pack` 或直接 zip 分发；旧布局 `.data-tools/` 继续兼容。个人配置、密钥与运行数据放 `<TOOLS_DIR>/.local/`（或 `DATA_TOOLS_HOME` 指向的独立目录），不进任何 git，也不进资产包。

## 二、业务仓库集成的硬规则

1. **共享资产只放团队事实与 `${KEY}` 占位符**：不得把密码、令牌、个人账号、个人标识或个人本机绝对路径写进资产包或旧 `.data-tools/` 下的共享文件。`pack.yaml` 的 `remotes` 只写仓库地址，不能带账号密码；`report.yaml` 的 `git.repos` 写项目 key（如 `git.example.com/team/hexincloud`），不写本机路径；`git_hosts.yaml` 不再写 `repo_path`，缺省用当前仓库根或项目注册表。
2. **打包与防误提交**：对外分享用 `scripts/project.py pack`（或 `pack --all`），zip 内路径为 `packs/<key>/...`，解压到 LazyKing 根目录即可使用；它会跳过 `personal.yaml`、`.env`、`.token*.json`、`ledger.csv`、`state.json`、`*_state*.json`、`reports/`、`browser/{profiles,reports,artifacts,probes,state,traces,evidence}/`、`__pycache__`、`*.pyc`、`*.log`，并拒绝含本机绝对路径的共享文件（占位符可在该行加 `noqa: abs-path`）；`import-pack` 会拒绝含这些个人/运行文件或本机绝对路径的压缩包并校验 `pack.yaml`。旧布局的 `.data-tools/.gitignore` 与根目录的 `packs/**` 忽略规则作为防误提交保险，不得用 `git add -f` 绕过。
3. **个人与运行数据不进任何 git，也不进资产包**：`personal.yaml`、`.env`、`.token.json` 放在 `<TOOLS_DIR>/.local/projects/<项目key>/`（或 `DATA_TOOLS_HOME` 指向的独立本地目录）；台账、报告、浏览器 profile 与诊断包放在该项目的 `workspaces/<工作副本id>/` 下。
4. **不把工具副本或技能入口放进业务仓库**：工具在本机全局安装一份（`setup.ps1` + `install.ps1 -Target all -Scope global`），技能入口写到各 AI 工具的用户目录。业务仓库不再有 `data-tools/`、`.claude/skills/`、`.cursor/rules/`、`.dsh/skills/` 或 `AGENTS.md` 的 data-tools 块。
5. **共享文件由 AI 按技能写入；旧布局由用户通过 `git-workflow` 提交并推送，外部资产包由维护人用 `project.py pack` 打包分发**；工具不自动 `git add`/`commit`/`push`。

历史遗留提示：如果旧布局曾把 `data-tools/` 工具副本、生成的技能入口或旧的 `/.data-tools/` 忽略规则提交进业务仓库，迁移工具 `scripts/migrate_project.py` 会识别并提示；用 `git rm -r --cached -- <路径>` 移出版本库后提交，本地文件保留。不要用 `git add -f` 绕过。

`scripts/check_secrets.py` 扫描 LazyKing 仓库，`config.py check`（迁移工具也会调用同套漂移检查）把关共享文件里的个人字面值、绝对路径与未声明变量。

## 三、团队文件怎么放

**共享文件放项目资产包**（默认 `packs/<项目key>/`）或旧布局业务仓库 `.data-tools/`：

```text
packs/<项目key>/                     # 默认根目录（= <TOOLS_DIR>/packs；也可用 assets_dir 或 DATA_TOOLS_ASSETS_DIR 指到别处）
├── pack.yaml                         # 清单：version: 1、key、name、remotes
├── adapter.yaml、pitfalls.md、report.yaml、git_hosts.yaml、jenkins.yaml
├── personal.example.yaml、.env.example
├── scripts/、templates/
└── browser/                          # browser.yaml、flows/、controls.md、pitfalls.md
```

`pack.yaml` 的 `key` 可以是短 key（如 `hexincloud`、`legacy-erp`、`overseas-wms`），`remotes` 写对应的 git remote；同一 remote 只能在一个包中声明。`project.py show --json` 的 `assets_source` 为 `pack`（外部包）或 `repo`（旧布局兜底）。

| 文件 | 说明 |
| --- | --- |
| `adapter.yaml` | 业务规则，`${VAR}` 占位。 |
| `pitfalls.md` | 造数/接口坑库。 |
| `report.yaml`、`git_hosts.yaml`、`jenkins.yaml` | 报告、代码托管与发版配置；只写团队事实与 `${KEY}` 占位符，不写个人值。 |
| `personal.example.yaml` | 个人键清单（键名、说明、默认值来源），不写值。 |
| `.env.example` | 密钥键名清单，不写值。 |
| `scripts/` | `impl` 步骤代码，包括 `chain.py`、`hexin_client.py` 等复杂业务模块与认证脚本。 |
| `templates/` | 报告模板 `*.md`。 |
| `browser/` | `browser.yaml`、`flows/*.yaml`、`controls.md`、`pitfalls.md` 等共享配置与流程。 |

**个人值与密钥放本机私有目录**：`<TOOLS_DIR>/.local/projects/<项目key>/`（项目 key 来自 `pack.yaml` 的短 key，旧布局由 git remote 归一化得到；可用 `DATA_TOOLS_HOME` 指向独立本地目录，但不能指向或落在共享资产目录 `.data-tools/` 或资产包里）。同项目的所有 clone 共用这里的 `personal.yaml`、`.env`、`.token.json`。

划分规则：身份（`USER_TAG`）、个人账号（`JENKINS_USER`、`ZENTAO_ACCOUNT`）、作者列表（`GIT_AUTHORS`、`ZENTAO_AUTHORS`）、浏览器登录账号进 `<local>/personal.yaml`；服务器地址、项目/产品 ID、模块映射、分支规则、流程步骤、浏览器地址与流程留共享资产包/旧 `.data-tools/`；密码与令牌进 `<local>/.env`。不再有 `REPO_PATH`、`REPORT_REPOS` 这类本机路径键。

**同项目多份 clone 的隔离**：运行数据放在 `<TOOLS_DIR>/.local/projects/<项目key>/workspaces/<工作副本id>/`（默认 `<仓库目录名>-<哈希>`）。同项目的两份 clone 共用个人配置与密钥，台账、报告、浏览器登录态和运行产物各自独立，互不清理。可用 `DATA_TOOLS_WORKSPACE` 显式指定工作副本 id。

业务脚本不要依赖旧工具（如 `hexin-data-gen`、`hexin-db-tools`）；需要的模块放到共享资产的 `scripts/`，凭据读 `<local>/.env`，token 缓存写 `<local>/.token.json`。脚本定位资产目录应使用 `project.py show --json` 给出的 `<assets>`，不要假设位于业务仓库下。

**一律不进任何 git**

- `<local>/personal.yaml`：个人值，每人一份。
- `<local>/.env`：密钥，每人一份。
- `<local>/.token.json`：登录 token 缓存。
- `<workspace>/ledger.csv`：运行台账。
- `<workspace>/state.json`：造数/探针运行状态。
- `<workspace>/reports/`：报告产物与采集缓存（含 `.collect/`、`.audience`、`.role`）。
- `<workspace>/browser/`：浏览器 profile、运行结果、诊断包、探索快照、trace、断点。
- `<TOOLS_DIR>/.local/` 下的配置、更新缓存、仓库注册表与项目私有目录。
- `scripts/__pycache__/`：Python 缓存。
- `*.log` 等日志。
- 迁移产生的 `.migrated/` 备份也在本机 `workspaces/<工作副本id>/` 下，不提交。

共享配置里只写变量名或 token 键名，值一律放各人的 `<local>/.env` 或 `<local>/personal.yaml`；旧布局的 `.data-tools/.gitignore` 只是兜底保险，不能替代码审阅；外部资产包以 `project.py pack` 的过滤与 `check_secrets.py`/`config.py check` 审阅为准。

## 四、版本与发布

版本号以 `.claude-plugin/plugin.json` 为唯一来源（同事的更新检查和插件市场都读它），`marketplace.json` 里不写 `version`。不要手改，用脚本一次同步 Claude、Codex、Cursor 三个清单，测试 `test_version_sync.py` 会拦住不一致：

```powershell
.venv/Scripts/python.exe scripts/bump_version.py <新版本>
```

通过插件市场安装的用户只在版本号变化时才会收到更新，所以改了行为就要升版本，再提交（推送前询问使用者）。

### 升版本是提交的一部分

这条对人和所有 AI 编码助手（Claude Code、Codex、Cursor 等）一视同仁：**升版本由提交者自己完成，不等别人提醒。**

- 改了运行行为（`runtime/`、`scripts/`、`skills/` 里的规则与模板、配置默认值、插件清单）：提交前必须升版本，和功能放在**同一个提交**里。
- 新增功能升小版本（`1.7.0` → `1.8.0`）；修复升补丁版本（`1.8.0` → `1.8.1`）；不兼容的改动升大版本。
- 只改文档、测试、设计与计划文档：不升版本。
- 步骤：`scripts/bump_version.py <新版本>` → `tests/test_version_sync.py` → `scripts/check_secrets.py` → 提交，提交信息写「……并升版本至 X.Y.Z」。
- 是否推送由使用者决定：使用者没有要求时，提交后询问，不自行推送。

## 五、提交前检查

1. `git status` 确认只有通用文件。
2. `.venv/Scripts/python.exe scripts/check_secrets.py` 无输出（未发现敏感信息）。
3. 新增的脚本，先问自己：换项目还能用吗？不能就不要 `add`。
4. 改动运行行为时已升版本并跑过 `.venv/Scripts/python.exe -m pytest tests -q`。

## 六、历史遗留

`hexin-db-tools/`、`hexin-data-gen/`、`hexin-e2e/` 是早期的 hexincloud 专用工具，目前仍在仓库中，是待整理的历史遗留，**不作为新代码的参考**。新增的业务相关内容应放到项目资产包（共享，推荐）或旧布局业务仓库 `.data-tools/`，个人内容放 `~/.data-tools/projects/<项目key>/`（不提交）中。
