---
name: report-writer
description: >-
  写日报、周报、月报、述职报告。用户说「写今天的日报」「出本周周报」
  「生成 Q3 述职」「整理成汇报材料」时使用。生成前必须确认受众；
  项目无法确定时必须询问，不猜。
---

# 报告撰写

## 适用场景

- 日报、周报、月报、季度/年度述职
- 把 git 提交与禅道任务整理成汇报材料
- 把已有内容转成 Word 或 PPT

不适用：

- 新业务首次接入 → 先用 `adapter-bootstrap`
- 造数、查库 → 用 `data-gen-core` 或 `db-access`

## 第 0 步：环境检查

1. 解析 `<TOOLS_DIR>`：安装时已替换为实际路径就直接用；仍是字面占位符时（插件市场/Codex 全局块），按 `DATA_TOOLS_DIR` 环境变量 > `<TOOLS_DIR>/.local/config.yaml` 的 `tools_dir` 解析；仍找不到就提示先运行 LazyKing 的 `setup.ps1`，不向上查找 `data-tools/`。
2. 解释器优先 `<TOOLS_DIR>/.venv/Scripts/python.exe`（Windows）或 `<TOOLS_DIR>/.venv/bin/python`（POSIX）。
3. 没有 venv 时检查 `py -3.11 --version` / `py -3 --version` / `python --version` / `python3 --version`，要求 Python 3.11+。
4. 都没有或版本过低：提示用户到 https://www.python.org/downloads/ 下载安装 Python 3.11+，勾选 Add to PATH；停止，不代装。
5. 有 Python 但没 venv：运行 `<TOOLS_DIR>/bootstrap.ps1`（不再创建项目目录）。
6. 运行 `<TOOLS_DIR>/update.ps1 -CheckOnly -Quiet`；有新版本按现有话术询问是否更新；更新只刷新全局工具，不提交任何业务仓库文件。
7. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" show --json` 取得 `key`、`assets`、`local`、`workspace`；失败按报错引导（不在 git 仓库/缺 remote 用 `--project <key>` 或补 remote）。

## 前置检查

0. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/config.py" check --capability report`。有缺失时用 `project-setup` 补齐；不现场猜个人值，不修改共享 yaml；密钥只提示用户在自己的终端运行 `set-secret`。

1. 读 `<assets>/report.yaml`。共享文件缺失 = 维护人任务；个人账号、作者、仓库列表缺失 = 用 `project-setup` 补齐。
2. 项目由当前 git 仓库自动识别（第 0 步 `project.py show --json` 的 `key`）；用户明确指定了其他项目或需要覆盖时才用 `--project <key>`。无法确定就问用户，不猜
3. 确认报告类型与时间区间
4. 询问受众（给谁看），再决定语气
5. 述职报告额外询问角色（开发 / 测试 / 产品 / 其他），决定重点与措辞

报告配置缺失时，引导用户补 `<assets>/report.yaml`，不要现场编造仓库或禅道 ID。

## 路径

`<TOOLS_DIR>` 按第 0 步解析。`<assets>`、`<local>`、`<workspace>` 由第 0 步 `project.py show --json` 得到：

- `<assets>`：当前项目的共享资产目录（`project.py show --json` 的 `assets`；外部资产包或旧布局 `.data-tools/`），放 `report.yaml`、报告模板 `<assets>/templates/<类型>.md`。
- `<local>`：本机私有目录 `<TOOLS_DIR>/.local/projects/<key>/`，放 `personal.yaml`、`.env`、`.token.json`。
- `<workspace>`：本机工作副本目录 `<local>/workspaces/<workspace-id>/`；报告产物、采集缓存 `.collect/` 以及 `.audience`、`.role` 都写 `<workspace>/reports/`。

`report.yaml` 多仓库：`git.repos` 写项目 key（即其他仓库 `project.py show --json` 的 `key`，或等价 remote URL，如 `git.example.com/team/hexincloud`、`git.example.com/team/admin-web`），不写本机绝对路径。运行时通过 `<TOOLS_DIR>/.local/repos.yaml` 把 key 解析到本机仓库路径；当前项目优先用当前仓库根，其他仓库取本机登记的第一个仍存在的路径。解析不到时采集结果会告警是哪个 key；先 clone 对应仓库并在其中运行一次任意命令完成登记后重试。

## 执行

1. **确定项目**：默认取第 0 步 `project.py show --json` 的 `key`；用户明确指定了其他项目时用 `--project <key>`；不确定就问
2. **确定类型与区间**：日报=当天，周报=本周（周一起），月报=当月，述职按用户给的区间
3. **询问受众**：直属领导（默认）/ 更高层 / 自己留痕 / 团队共享。默认取
   `<workspace>/reports/.audience`，确认后写回该文件
4. **询问角色**（述职必问，其它类型可跳过）：开发 / 测试 / 产品 / 其他。默认取
   `<workspace>/reports/.role`，确认后写回。用户当次指定优先于记忆值，
   不改配置文件
5. **采集**：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/collect.py" --type <daily|weekly|monthly|review> [--start <日期> --end <日期>]
```

6. **摆事实**：先报告采集结果（几个提交、几个任务、几个 Bug、哪些源失败），
   再问「有什么没体现在提交和工单里的」。用户补充优先级最高
7. **读模板**：`<assets>/templates/<类型>.md`；没有就用默认结构
8. **撰写**，遵循三条规则：
   - 写结果，不写动作。不要出现「提交了 N 次代码」
   - 合并去重：同一件事既有提交又有任务时合并成一条，以任务标题为主线
   - 数字只作佐证。日报 200–400 字，周报 400–800，月报 800–1500
9. **保存**：`<workspace>/reports/<label>.md`（标签由 collect.py 生成，
   如 `2026-10-26-daily`、`2026-W44-weekly`、`2026-Q3-review`）
10. **渲染**（用户要 Word/PPT 时）：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/render.py" --input <md 路径> --format docx,pptx --out-dir <同目录> --title <标题>
```

11. **数据缺失**：报告开头显式说明缺了哪个源，例如「禅道数据缺失，本次仅基于代码提交」

默认章节：

| 类型 | 结构 |
|---|---|
| 日报 | 今日完成 / 明日计划 / 风险与需要支持 |
| 周报 | 本周完成 / 关键数据 / 问题与风险 / 下周计划 |
| 月报 | 目标达成 / 关键成果 / 问题与改进 / 下月重点 |
| 述职 | 成果 / 问题与反思 / 规划（有模板则按模板） |

受众与语气：

| 受众 | 语气 |
|---|---|
| 直属领导 | 简洁、结果导向、少形容词 |
| 更高层 | 聚焦业务价值与风险，细节下沉 |
| 自己留痕 | 可以写过程、待办和踩坑 |
| 团队共享 | 强调协作接口与依赖关系 |

角色与重点（述职必用，其它报告可选）：

| 角色 | 重点 | 指标 | 措辞 |
|---|---|---|---|
| 开发 | 交付、质量、技术债 | 提交、修复 Bug、线上问题 | 实现、重构、优化 |
| 测试 | 覆盖、缺陷拦截、质量门禁 | 发现 Bug、用例覆盖、漏测 | 验证、拦截、回归 |
| 产品 | 需求价值、上线节奏、用户指标 | 需求交付数、验收通过率 | 规划、推动、对齐 |
| 其他 | 按用户描述的工作内容归纳 | 以实际数据为准 | 中性 |

角色只影响**怎么写**，不改变采集范围。测试角色的「我发现的 Bug」当前采集不到，
写作时如需这部分素材，向用户索取或明确写「本次未统计发现类缺陷」。

## 失败处理

| 情况 | 动作 |
|---|---|
| 缺 `report.yaml` | 共享文件缺失：报 `<assets>/report.yaml`，交维护人；个人值缺失：用 `project-setup`。不现场猜仓库与禅道 ID |
| 项目无法确定 | 停下来问，列出候选 |
| 禅道连不上或未授权 | 只用 git 数据，报告开头写明缺失 |
| 某个仓库在本机找不到 | 告警该 key 并跳过，其余照常；提示先 clone 并在该仓库运行一次命令登记后重试 |
| 完全无数据 | 不编造，输出骨架并注明「本周期无提交与任务记录」 |
| 时间区间非法 | 报错，不生成 |
| 渲染缺依赖 | Markdown 照常产出，提示安装 python-docx / python-pptx |
| 受众未确认 | 默认直属领导，并在开头注明所用语气 |
| 角色未确认 | 述职默认开发视角，并在开头注明 |
