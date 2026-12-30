---
name: browser-test
description: >-
  用无头 Chrome 执行可复跑的页面测试与联调（演示时 --watch 打开可见窗口）。用户说「测一下 X」「走一遍 X 流程」
  「浏览器验证」「点一遍」「复现一下」「回归」「演示给我」「演示一下」「跑给我看」时使用。
  先查已沉淀流程，没有才探索；失败生成诊断包，按诊断修流程。
---

# 浏览器测试

用本机 Chrome 打开前端页面，按流程操作并断言结果。目标是「下次不用重新想」：入口、选择器、等待信号、断言和踩过的坑都写在项目共享的 `<assets>/browser/` 下。

## 适用场景

- 改完前端或接口，在页面上确认功能正常
- 复现 Bug，按真实操作路径走一遍
- 新流程首次联调，需要把步骤沉淀下来
- 回归已有页面流程

不适用：只查数据 → `db-access`；批量造数 → `data-gen-core`；定位后端根因 → 排查类技能。

## 用户说「演示」时

演示只有一个做法：`browser.py run --watch` 跑**已通过**的流程。临时写 Playwright 脚本、手开 Chrome 或 CDP 驱动页面、截图录屏，都不算演示。

- 先在无头常驻下 `run` 到通过，再用 `--watch` 演示；中途失败退回无头修，修好再演示。
- 要展示的操作在项目里还没有流程时，先把它沉淀成 `<assets>/browser/flows/<流程名>.yaml`，再 `run --watch`。
- 工具起不来按「浏览器环境兜底」修；修不好就停下说明，不要用自写脚本绕过。

## 第 0 步：环境检查

1. 解析 `<TOOLS_DIR>`：安装时已替换为实际路径就直接用；仍是字面占位符时（插件市场/Codex 全局块），按 `DATA_TOOLS_DIR` 环境变量 > `<TOOLS_DIR>/.local/config.yaml` 的 `tools_dir` 解析；仍找不到就提示先运行 LazyKing 的 `setup.ps1`，不向上查找 `data-tools/`。
2. 解释器优先 `<TOOLS_DIR>/.venv/Scripts/python.exe`（Windows）或 `<TOOLS_DIR>/.venv/bin/python`（POSIX）。
3. 没有 venv 时检查 `py -3.11 --version` / `py -3 --version` / `python --version` / `python3 --version`，要求 Python 3.11+。
4. 都没有或版本过低：提示用户到 https://www.python.org/downloads/ 下载安装 Python 3.11+，勾选 Add to PATH；停止，不代装。
5. 有 Python 但没 venv：运行 `<TOOLS_DIR>/bootstrap.ps1`（不再创建项目目录）。
6. 运行 `<TOOLS_DIR>/update.ps1 -CheckOnly -Quiet`；有新版本按现有话术询问是否更新；更新只刷新全局工具，不提交任何业务仓库文件。
7. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" show --json` 取得 `key`、`assets`、`local`、`workspace`；失败按报错引导（不在 git 仓库/缺 remote 用 `--project <key>` 或补 remote）。

## 前置检查

0. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/config.py" check --capability browser`。有缺失时用 `project-setup` 补齐；不现场猜个人值，不修改共享 yaml；密钥只提示用户在自己的终端运行 `set-secret`。

1. 读 `<assets>/browser/browser.yaml`。
2. 没有就按 `<TOOLS_DIR>/skills/_TEMPLATE/browser.example.yaml` 建档到 `<assets>/browser/browser.yaml`，确认前端根地址和登录方式；凭据只写 `${VAR}`。
3. 读 `<assets>/browser/controls.md`。命中本次要操作的控件时，沿用记录里的页面和失败现象，不重新扫描页面猜操作。
4. 读 `<assets>/browser/pitfalls.md`，先看已有坑。
5. 确认目标环境；用户未说明时问一次。

## 路径

`<TOOLS_DIR>` 按第 0 步解析。`<assets>`、`<local>`、`<workspace>` 由第 0 步 `project.py show --json` 得到：

- 共享资产在 `<assets>/browser/`：`browser.yaml`、`flows/*.yaml`、`controls.md`、`pitfalls.md`，以及 `<assets>/scripts/` 下的 impl；`<assets>` 是 `project.py show --json` 的 `assets`（外部资产包由维护人打包分发，旧布局 `.data-tools/` 提交进业务仓库 git）。
- 个人值与密钥在 `<local>/personal.yaml`、`<local>/.env`，不进任何 git。
- profile 与运行产物在 `<workspace>/browser/`：`profiles/<env>/`、`reports/`、`artifacts/`、`probes/`、`traces/`、`evidence/`、`state/`；同项目不同 clone 各自独立（workspace 按工作副本隔离），不进任何 git。
- `browser.yaml` 的 `defaults.profile` 可覆盖默认 profile 路径；未写时用 `<workspace>/browser/profiles/<env>`。

## 执行

先看已有流程：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" list
```

命中就直接跑：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" run --flow <流程名> --env dev --var 名称=值
```

没有对应流程时，先探索：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" probe --url <页面地址>
```

按 `<TOOLS_DIR>/skills/_references/browser-flow-contract.md` 把入口、步骤、等待信号、断言写成 `<assets>/browser/flows/<流程名>.yaml`，再 `run` 到通过。关键详情页/列表页在数据稳定后加 `expect_display`，核对必须显示的字段并扫描截断；设计上允许省略的字段用 `allow_truncate` 放行。关键操作区/表单/弹窗加 `expect_layout`，检查控件重叠、超出容器和间距不足；设计上允许的浮层用 `ignore` 放行。

**关键结果截图与自动贴图**：在关键结果步骤里用 `shot` 动作（或在该步的 `impl` 里调用 `ctx.evidence(...)`）截带标题、说明和编号高亮框的图；`shot` 步骤上的断言先执行、通过后再截图，流程通过时还会自动补一张末态截图（`kind: final`）。截图落在 `<workspace>/browser/evidence/flows/<流程>-<时间>/`，路径和标题记在报告 JSON 与 `run --json` 的 `screenshots` 字段里，不带 `--json` 时命令行也会打印 `[截图] 标题：路径`。**每次无头 `run` 结束后（无论通过还是失败），自动把截图发到对话里并附说明，不用等用户要**：有 `key` 图就发这些，没有就发 `final` 图；失败时再补发诊断包的 `failure.png`（存在时）。当前环境能往对话发图就直接发（Claude 桌面端用 `SendUserFile`，`display: render`，`caption` 写截图标题和结论），没有发图工具时在回复里列出图片路径。`--watch` 演示不主动贴图。写法见 `browser-flow-contract.md` 第 9 节。

常用选项（完整表见 `browser-flow-contract.md` 第 11 节）：`--watch` 观看模式（显示窗口并慢放，动作前把目标元素框出来，页面右上角有暂停/调速控制条（可拖到任意位置），演示结束后保持打开直到点「关闭浏览器」）；`--headed` 只显示窗口、不快慢放；`--profile <路径>` 换浏览器 profile，用于绕开被占用的 profile 或强制重新登录；`--trace` 录制 trace；`--resume` 从上次失败的步骤继续（流程、输入或环境变了会自动从头开始）；`--json` 机器可读输出。常驻和无头的视口固定 1280x720，`--headed` / `--watch` 是最大化，两者页面尺寸不同，对比失败时用同一种模式。需要显式覆盖项目时命令可加 `--project <key>`，默认自动识别当前仓库。

**演示顺序铁律**：`--watch` 只用来向用户展示「刚在无头下跑通过的流程」。演示前必须先在无头常驻下 `run` 到通过；演示中途失败时退回无头修流程，修好后再演示，绝不在可见窗口里反复试错。`probe` 一律无头，不加 `--headed`。可见窗口每次启动都要先杀常驻浏览器、再起窗、跑完关窗，反复开关就是没按这条规则做。

**浏览器默认在后台常驻**：测试连的是工具自己开的专用无头 Chrome，不弹窗，不碰用户日常的 Chrome。第一次 `run` 自动拉起，之后每次只连接、跑完断开，不要在每次测试前后手动开关浏览器。用户要看页面才加 `--headed`；想看完整操作过程时加 `--watch`，每个步骤前停顿，动作前框出目标元素（点击/输入/选择/勾选/悬停都会标出来），页面右上角可暂停/继续、调快慢（控制条可拖到任意位置，长文案完整换行显示、自动多停一会儿，控制条与高亮层不干扰页面定位）；演示结束后浏览器保持打开，等用户看完点「关闭浏览器」或直接关窗口才结束。`--watch` 和 `--headed` 都是一次性启动，会先关掉常驻浏览器，跑完关窗；不用时 `browser.py stop` 关掉常驻浏览器（`--all` 关本机全部）。

**运行产物会自动清理**：报告保留最近 20 份，诊断包和探索快照各保留 10 份且最多 7 天，自动生成的关键结果截图（`evidence/flows/`）保留最近 20 份且最多 14 天，`--trace` 录制的 trace 只在失败时随诊断包保留。每次 `run` / `probe` 开始时会清理旧产物；流程通过时会立即删掉该流程之前的失败诊断包。测试任务收尾、不再需要诊断时，运行 `clean` 清空全部诊断包、探索快照、自动截图和 trace：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" clean
```

`clean` 会同时删除该 profile 里 Chrome 可重建的缓存（`Cache`、`Code Cache` 等，可能占几百 MB），Cookies 和 Local Storage 保留，登录态不受影响；`clean --all` 清理本机所有 profile。临时截图、页面 HTML 一律写到 `<workspace>/browser/probes/` 或系统临时目录，由上面的规则统一清掉，不要写进业务仓库或 `<assets>/`。

环境不完整时先跑：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" doctor
```

## 失败处理

| 情况 | 动作 |
|---|---|
| 退出码 2 | 配置错误：按提示补 `browser.yaml`、流程文件或变量，不启动浏览器 |
| 退出码 3 | 流程不存在：`list` 看可选项，或先 `probe` 建流程 |
| 退出码 4 | 环境错误：按提示检查 Chrome、Playwright、profile 占用或登录。提示「测试浏览器被关闭」是浏览器在运行中被手动关了，结果无效，直接重跑，不要去改流程 |
| 退出码 1 | 流程失败：读诊断包 `diagnosis.md`，改流程后重跑 |
| 改完想接着跑 | 加 `--resume` 从失败步骤之后继续，不必整条重跑；流程文件、输入或环境变了会自动从头开始 |
| 诊断含「显示问题」 | 按清单判断是字段漏渲染、值为空还是列宽不足；确属设计性省略时用 `allow_truncate` 或 `scan: false`，不要放宽断言本身 |
| 出现新坑 | 按四段（现象 / 原因 / 绕法 / 适用）追加到 `<assets>/browser/pitfalls.md`，按「现象」去重 |

原来能通过、突然稳定失败时，先查被测前端有没有刚发布（`curl -I <前端地址>` 看 `Last-Modified`），再手工点一次对应功能，确认功能本身变了再改流程；不要先改选择器或加等待。

自愈顺序：读诊断 → 判断是选择器、等待信号、接口还是前置条件 → 改 YAML（复杂交互抽到 `<assets>/scripts/` 的 `impl`，观看模式会自动高亮并按档速停顿 `ctx.page` 的常见动作，需要讲解时用 `ctx.watch.pace/highlight`）→ 重跑。只以退出码 0 报通过；未通过时明确说失败步骤。

### 浏览器环境兜底

工具本身起不来时先按这里修，不要改用自写脚本或手驱浏览器：

| 现象 | 处理 |
|---|---|
| 常驻 Chrome 启动失败 / profile 被占用 | `browser.py stop` 后重试；仍失败换 `--profile <名字>` |
| Chrome 要监听调试端口，沙箱里起不来 | 该命令用非沙箱方式执行（Claude Code 桌面端给 Bash 调用加 `dangerouslyDisableSandbox`） |
| `EPERM ... mkdtemp ...playwright-artifacts` | 把 `TEMP`/`TMP` 指到工作区可写目录后重跑；仍报 node 建目录 EPERM 时设 `PLAYWRIGHT_NODEJS_PATH` 指向系统 node |
| 刚开窗就「测试浏览器已被关闭」 | 同一 profile 不能并行：先 `stop`，确认没有残留窗口再开；不要同时开两个 `--watch` |
| 登录态过期被踢回登录页 | 换独立 `--profile` 强制重新登录，不要改流程 |
| 都试过仍失败 | 停下说明卡在哪一步，不要用自写脚本或手开浏览器代替 `--watch` |

诊断包细节见 `<TOOLS_DIR>/skills/_references/browser-diagnosis.md`。

## 铁律

- 先查流程、`<assets>/browser/controls.md` 和坑库，不重复探索。
- 不写固定 sleep；等接口、URL、元素或文本。
- 选择器必须唯一，优先 `data-testid`，其次角色/精确文本；多命中要收窄范围。
- 关键页面用 `expect_display` 覆盖字段缺失与截断；「能看见」不等于「显示全」，宽度不足被裁切也算失败。关键操作区用 `expect_layout` 覆盖控件重叠、超出容器和间距不足。
- 跑完 `run` 自动把关键结果截图贴到对话里并附说明，不要只报文字结果（见「关键结果截图与自动贴图」）。
- 一条流程一次连接，不在步骤间重开浏览器；也不要在两次测试之间关浏览器，它是常驻的。
- 无头试错、可见演示：先无头 `run` 到通过，`--watch` 只做最后一次演示；失败退回无头修，`probe` 不加 `--headed`。
- 用户说「演示」只认 `--watch`；临时脚本、手开 Chrome/CDP、截图录屏都不算演示。
- 业务逻辑只进 `<assets>/scripts/`，不进 `runtime/`。

## 记忆规则

- 共享文件（`<assets>/browser/browser.yaml`、`<assets>/browser/flows/*.yaml`、`<assets>/browser/controls.md`、`<assets>/browser/pitfalls.md` 与 `<assets>/scripts/`）写完后：外部资产包（`assets_source: pack`）由维护人用 `scripts/project.py pack` 打包分发；旧布局 `.data-tools/` 按 `git-workflow` 提交进业务仓库，不要用 `git add -f` 绕过 `.gitignore`。运行产物不进业务仓库，也不进资产包。
- profile 与运行产物在 `<workspace>/browser/`，只在本机、不进业务仓库、不进任何 git；同项目不同 clone 各自独立。
- 凭据只放 `<local>/.env`；个人非敏感值放 `<local>/personal.yaml`；新增键时按是否密钥更新 `<assets>/.env.example` 或 `<assets>/personal.example.yaml`。
- 稳定后再删旧脚本或旧技能，避免知识丢失。
