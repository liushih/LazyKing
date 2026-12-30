# 浏览器流程契约

`browser-test` 读取两个共享文件：`<assets>/browser/browser.yaml` 和 `<assets>/browser/flows/<名称>.yaml`（`<assets>` 是 `project.py show --json` 的 `assets`；外部资产包或旧布局 `.data-tools/`）。本文件是两者的完整写法。

## 1. browser.yaml

```yaml
version: 1
# project: 可选展示标签，不参与项目身份识别；项目 key 由当前 git remote 自动识别

envs:
  dev:
    base_url: ${WEB_BASE_URL}
  test:
    base_url: ${TEST_WEB_BASE_URL}

defaults:
  env: dev
  timeout_ms: 15000
  headless: true    # 默认 true；仅 resident: false 时生效，常驻浏览器固定无头；--headed / --watch 才显示窗口
  # resident: 可选；默认 true，后台常驻无头 Chrome 不弹窗；false 回到每次启动、跑完关闭
  # profile: 可选；默认 <workspace>/browser/profiles/<env>，同项目不同 clone 各自独立
  # api_watch: 可选；接口异常快速失败，见第 5.1 节

login:
  url: ${BASE_URL}/login
  username: ${WEB_USERNAME}
  password: ${WEB_PASSWORD}
  steps:
    - click: {role: button, name: 使用账号密码登录}
      optional: true
    - fill: {placeholder: 手机号}
      value: ${username}
    - fill: {placeholder: 密码}
      value: ${password}
    - click: {role: button, name: 登 录}
  success:
    url_path: /index
    localStorage:
      Admin-Token: ".+"
```

规则：

- `project` 是可选的展示标签，不参与项目身份识别；不校验它是否等于项目 key，未填也可以。
- `envs.<env>.base_url` 指**前端页面根地址**，不是接口网关。
- 所有值先与系统环境变量、`<local>/.env` 合并（`.env` 覆盖同名系统变量），再替换 `${VAR}`。
- `login` 可省略，表示无需登录。
- `login.steps` 与 `login.impl` 二选一；`login.success` 至少提供 `url_path` 或 `localStorage`。
- 配置了 `localStorage` 时以 token 为准；只有未配置 `localStorage` 时才比较 `url_path` 的 pathname。
- `login.url` 可以写 `${BASE_URL}/login`，运行时按环境解析。
- `login.steps` 里的 `${username}`、`${password}` 来自 `login.username` / `login.password`。
- `defaults.profile` 可写固定路径；否则默认 `<workspace>/browser/profiles/<env>`，按工作副本 + 环境隔离。

## 2. 流程文件

```yaml
version: 1
flow: b2d-send
description: B2D 待发货列表与行内操作
env: dev
vars:
  order_no: {required: true, description: 出库单号}
steps:
  - name: 打开 B2D 出库
    goto: ${BASE_URL}/wms/outbound/outboundB2d
    wait_url: {path: /wms/outbound/outboundB2d}

  - name: 定位目标行
    use_row: {text: "${order_no}", checkbox: "input.standard-checkbox"}
    as: row
    wait_visible: true

  - name: 打开更多菜单
    click: {in: row, role: button, name: 更多}
    wait_visible: {text: 修改物流方式, exact: true}

  - name: 打开修改物流方式
    click: {text: 修改物流方式, exact: true, last: true}
    wait_response: /b2dLogistics/context
    wait_visible: {testid: b2d-update-logistics-dialog}
    expect_text: {locator: {testid: b2d-update-logistics-dialog}, contains: 物流方式}

  - name: 打开行日志
    click: {in: row, role: button, name: 日志}
    wait_response: /log/operlog/treeByBizKey
    expect_visible: {css: ".el-drawer:visible"}
```

- `flow` 必须与文件名一致。
- `env` 可省略，取 `defaults.env`。
- `vars` 声明参数：`required`、`default`、`description`。
- 每个步骤必须有唯一 `name`，最多一个动作。
- **只断言、不操作的步骤是允许的**：零个动作 + 至少一个 `wait_*` 或 `expect_*`。
- `wait_response` 必须配合动作使用。
- 可选步骤字段：`timeout`（毫秒，覆盖默认超时）、`optional`、`as`、`allow_api_error`（见 5.1）。

## 3. 动作

| 动作 | 写法 | 说明 |
|---|---|---|
| `goto` | `goto: ${BASE_URL}/path` | 打开 URL |
| `click` | `click: {role: button, name: 搜索}` | 点击 |
| `fill` | `fill: {placeholder: 密码}` + `value: ...` | 填输入框 |
| `press` | `press: Enter` | 当前焦点按键 |
| `select` | `select: {label: 状态}` + `value: ...` | 下拉选择 |
| `check` | `check: {testid: agree}` | 勾选 |
| `hover` | `hover: {text: 更多}` | 悬停 |
| `use_row` | `use_row: {text: "${order_no}", checkbox: "input.standard-checkbox"}` | 按文本定位表格行 |
| `impl` | `impl: scripts/xxx.py:func` | 调用 `<assets>/` 内的 Python |
| `shot` | `shot: {title: 结果, desc: 说明, highlight: [...]}` | 截取带标题、说明和编号高亮框的关键结果图，见第 9 节 |

`use_row` 可选 `row_css`（默认 `table tbody tr`）和 `checkbox`；`as` 把定位结果存为别名，后续用 `{in: 别名, ...}` 限定范围。

## 4. 定位器

| 写法 | 解析 |
|---|---|
| `{testid: b2d-update-logistics-dialog}` | `[data-testid="..."]` |
| `{role: button, name: 搜索, exact: true}` | `get_by_role` |
| `{text: 修改物流方式, exact: true}` | `get_by_text` |
| `{placeholder: 手机号}` | `get_by_placeholder` |
| `{css: "table tbody tr"}` | CSS |
| `{in: row, role: button, name: 更多}` | 在别名范围内查找 |
| `{..., last: true}` | 取最后一个 |

默认严格匹配：多个命中直接失败，并在诊断包记录命中数量与候选文本。`expect_count` 例外，它统计全部命中。

## 5. 等待

| 写法 | 语义 |
|---|---|
| `wait_response: /api/list` | 与动作并发等待 URL 包含该串；响应一到即判定，状态非 2xx 或业务码异常立刻失败（接口监听关闭时仍等 2xx） |
| `wait_response: {url_contains: /api/list, status: 200}` | 指定状态码；写了 `status` 就只按该状态匹配，不做业务码检查 |
| `wait_url: {path: /index}` | pathname 精确相等 |
| `wait_url: {contains: /wms/outbound}` | URL 包含 |
| `wait_visible: {testid: ...}` | 等待可见 |
| `wait_hidden: {css: ...}` | 等待消失 |
| `wait_text: {locator: {css: ...}, contains: 保存成功}` | 等待文本 |

不提供固定 sleep。需要停顿时说明等待信号没找对。所有等待都是条件一满足立即继续，`timeout_ms` 只是失败时的上限。

### 5.1 接口异常快速失败

步骤的等待/断言期间，页面发出的接口请求出错时，不必等到超时才报错。判定标准（通用约定）：

| 类别 | 判为异常 |
|---|---|
| HTTP | `xhr` / `fetch` 与主页面请求状态码 ≥ 400；图片、脚本等静态资源 404 不算 |
| 业务 | HTTP 200 但 JSON 响应体顶层 `success: false`，或 `code` 不在成功码内（默认 `0`、`200`、`"ok"`、`"success"`，忽略大小写） |
| 网络 | 请求失败（`ERR_ABORTED` 即页面跳转或前端主动取消的除外） |

- **宽限期**：接口报错后，若等待条件在 `grace_ms`（默认 1500）内仍未满足才判失败；页面自己重试成功的不会误判。
- 失败信息含 URL、状态/业务码、响应片段，写入报告和诊断包的 `diagnosis.md`「接口异常」一节。
- 只看当前步骤期间出现的接口；步骤没有任何等待/断言时不会中途判失败。

`browser.yaml` 可调：

```yaml
defaults:
  api_watch:
    enabled: true            # 默认开启
    ignore: [/api/heartbeat] # URL 子串；这些接口出错一律不算
    success_codes: [0, 200]  # 覆盖默认成功码
    grace_ms: 1500
```

步骤上可局部放行（例如专门验证报错提示的反向用例）：

```yaml
- name: 提交空表单
  click: {testid: submit}
  allow_api_error: true            # 整步不监听
  # allow_api_error: [/api/save]   # 或只放行这些 URL
  expect_text: {locator: {css: .el-message}, contains: 不能为空}
```

## 6. 断言

| 写法 | 语义 |
|---|---|
| `expect_visible: {testid: ...}` | 必须可见 |
| `expect_hidden: {css: ...}` | 必须不可见 |
| `expect_text: {locator: {css: ...}, contains: 物流方式已修改}` | 文本包含 |
| `expect_text: {locator: {css: ...}, equals: 成功}` | 文本完全相等 |
| `expect_url: {path: /wms/outbound/outboundB2d}` | pathname 相等 |
| `expect_count: {locator: {css: "table tbody tr"}, eq: 2}` | 数量，支持 `eq` / `min` / `max` |
| `expect_display: {locator: ..., fields: [...], scan: true, allow_truncate: [...]}` | 容器内字段齐全且内容未被裁切，见 6.1 |
| `expect_layout: {locator: ..., overlap: true, overflow: true, min_gap: 8, ignore: [...]}` | 控件不重叠、不超出容器、间距满足要求，见 6.2 |

### 6.1 显示检查

```yaml
- name: 核对订单详情字段
  expect_display:
    locator: {testid: order-detail-dialog}     # 必填：检查容器
    fields:                                     # 与 scan 至少给一项
      - 委托单号                                 # 纯文字：容器内可见、未被裁切
      - {label: 客户名称, value: "${customer_name}"}  # 标签可见，值也出现且非空
      - {label: 收货地址}
    scan: true                                  # 可选，默认 true：容器内截断扫描
    allow_truncate: [备注, {css: ".tag"}]        # 可选：允许截断的文字片段或 CSS
```

- `fields` 每项是纯文字，或 `{label, value}`；`value` 支持 `${变量}`，解析后为空时只核对标签。
- `scan` 默认 `true`：在容器内扫描被裁切的文本（省略号、`overflow:hidden`、`line-clamp`、祖先裁剪）。
- `allow_truncate` 支持文字片段（按元素文本包含匹配）和 `{css: ...}`，命中即放行。
- 隐藏元素里的文字不算显示；可滚动容器（`overflow: auto/scroll`）不算截断。
- 检查会轮询等待异步渲染；超时后汇总全部问题让步骤失败，诊断包有「显示问题」清单。

### 6.2 布局检查

```yaml
- name: 检查操作区布局
  expect_layout:
    locator: {testid: order-detail-dialog}     # 必填：检查容器
    overlap: true                               # 可选，默认 true：控件两两不重叠
    overflow: true                              # 可选，默认 true：控件/文本不超出容器
    min_gap: 8                                  # 可选，默认 0（不检查）：同行/同列最小间距 px
    ignore: [".el-dropdown-menu", ".tooltip"]   # 可选：忽略的 CSS 选择器
```

- 控件指 `button`、`a[href]`、`input`（非 hidden）、`select`、`textarea` 及 `role` 为 button/link/checkbox/radio/switch/tab/menuitem/option 的可见元素；自身或祖先透明度为 0 也视为不可见。
- 重叠：两个控件重叠区域宽高都超过 1px 才算；后代控件、隐藏元素和 `ignore` 命中的元素跳过。重叠宽高都不超过 1px 视为容差，不报重叠也不报负间距。
- 超出容器：控件或带直接文本的元素边界超出 `locator` 容器；祖先有 `overflow: auto/scroll` 的滚动内容跳过。
- `min_gap`：只比较同一行（垂直投影重叠）或同一列（水平投影重叠）且另一方向完全不重叠的控件；间距小于设定值（容差 0.5px）算失败。
- `ignore` 只在检查容器内部匹配（元素自身或其祖先，不含容器本身和容器外层元素），避免误命中外层遮罩导致整个检查被跳过。
- `overlap: false`、`overflow: false`、`min_gap: 0` 全关时配置非法；至少保留一项检查。
- 容器可见但内部没有可检查的控件或文本时不算通过，等待到超时后报 `empty_container`；容器始终不可见报 `missing_container`，若 JS 评估持续异常会在原因和 `error` 中带上最后异常。
- 问题最多 50 条；因 50 条上限、控件数超过 300 或文本元素超过 2000 被截断时 `scan_limited` 为 `true`。
- 失败时 detail 为 `{"layout_problems": [...], "scan_limited": bool}`，诊断包有「布局问题」清单。
- 只检查几何布局，不检查颜色、字号等视觉样式或像素级截图差异。

## 7. 变量

`${NAME}` 按以下顺序解析，先命中者生效：

1. `--var` 传入值
2. 流程 `vars.<name>.default`
3. 当前环境配置（`envs.<env>.*`，`BASE_URL` 为前端根地址）
4. 系统环境变量

必填变量缺失会在启动浏览器前报配置错误。非必填且无默认值的变量为空串。

## 8. impl

```yaml
- name: 复杂步骤
  impl: scripts/browser_step.py:run
```

- 函数签名 `func(ctx) -> dict | None`。
- `ctx` 提供 `page`、`vars`、`project_dir`（= `<assets>`，兼容旧名）、`assets_dir`（`<assets>`）、`local_dir`（`<local>`）、`workspace_dir`（`<workspace>`）、`data_home`（= `<local>`）、`logger`、`step`、`watch`、`evidence`（见第 9 节）。
- 观看模式下 `impl` 内的页面动作会自动继承高亮和档速停顿：直接调用 `ctx.page.locator(...).click()`、`ctx.page.click(...)` 等原生 Playwright 动作即可；`ctx.watch` 仍可用，适合手动 `pace` / `highlight` 或需要显式控制时：

```python
def run(ctx):
    ctx.watch.click(ctx.page.locator("#submit"))  # 显式写也行，不会和自动拦截重复停顿
    ctx.watch.fill(ctx.page.locator("#name"), "张三")
    ctx.watch.select(ctx.page.locator("#type"), "A")
    ctx.watch.check(ctx.page.locator("#agree"))
    ctx.watch.hover(ctx.page.locator("#more"))
    ctx.watch.pace("等列表加载")                 # 停顿一拍并更新控制条文案
    ctx.watch.highlight(locator, "按键")          # 自定义动作前只画框
```

- `target` 可以传选择器字符串或 Playwright Locator；其余参数原样传给 Playwright。
- 自动拦截范围：Locator 的 click / dblclick / fill / clear / press / press_sequentially / type / select_option / check / uncheck / hover / tap / set_input_files / drag_to，以及 Page 同名的选择器动作（click / dblclick / fill / press / type / select_option / check / uncheck / hover / tap / set_input_files / drag_and_drop）；每个动作前按档速停顿、高亮目标并带动作文字。
- `page.keyboard.*`、`page.mouse.*`、`evaluate` 等底层操作不拦截；需要演示时用 `ctx.watch.pace` / `ctx.watch.highlight` 手动补停顿。
- 非观看模式（无头回归）下自动拦截和 `ctx.watch` 都直接放行，只是不暂停、不高亮，项目脚本不用写分支。
- 返回 dict 合并进后续变量。
- 抛异常即本步失败，诊断包照常生成。
- `impl` 路径相对 `<assets>/` 解析，例如 `impl: scripts/browser_step.py:run`。

## 9. 关键结果截图

在关键结果处留下带说明的截图，无头模式同样生效（`--watch` 演示时不截）：

```yaml
- name: 截图：核单结果
  shot:
    title: 核单后进入待发货                                  # 必填：图内标题
    desc: 出库单 ${order_no} 已通过核单，状态变为待发货       # 可选：图内说明
    name: 核单结果                                           # 可选：文件名前缀，默认用 title
    highlight:                                               # 可选：编号高亮框与图例
      - {locator: {css: "table tbody tr", last: true}, label: 出库单号, desc: WOS2612…}
      - {locator: {role: tab, name: 待发货}, label: 当前页签}
```

- 截图底部叠加标题条和说明，`highlight` 的元素画编号框并在说明条里列图例；每个高亮项必须给 `label`，`desc` 可选。
- `shot` 步骤上的 `wait_*` / `expect_*` 先执行，断言通过后才截图；不能与 `wait_response` 同用。
- 截图前会等字体加载、有限动画结束和两帧渲染稳定后再测量高亮位置，保证编号框和元素对齐。
- 高亮目标不存在、不可见或不在视野内（被底部说明条遮挡也算）时该步骤失败，先把目标滚到可见区域再截图。
- `impl` 里也可以调用 `ctx.evidence("标题", "说明", name="可选名", highlights=[...])`，高亮项写成 `(定位器, "标签"[, "补充说明"])` 或 `{locator, label, desc}`，定位器可以是 Playwright Locator 或定位器写法；返回截图路径字符串，`--watch` 时返回 `None`。
- 流程通过时会自动补一张末态截图（`kind: final`，标题 `<流程名> · 流程通过`，说明取流程 `description`）；显式的 `shot` / `ctx.evidence` 图记为 `kind: key`。
- 截图落在 `<workspace>/browser/evidence/flows/<流程>-<时间>/NN-<名称>.png`，每次运行按顺序编号；路径和标题记入报告 JSON 与 `run --json` 的 `screenshots` 字段（`[{"path", "title", "kind"}]`），命令行不带 `--json` 时也会打印 `[截图] 标题：路径`。
- 自动截图只清理 `evidence/flows/` 下的运行目录（保留最近 20 个、最多 14 天），`browser.py clean` 也只清空这里；`evidence/` 下脚本自己产出的证据不动。
- `--resume` 续跑时，失败前已拍的 key 截图会随断点带回，和续跑阶段新拍的图一起出现在最终结果的 `screenshots` 里。
- 登录阶段不截图：`login.steps` 不允许 `shot`，`login.impl` 的 `ctx.evidence` 会报错；需要截图放在流程步骤里。

## 10. 登录

登录流程：

1. 打开 `login.url`。
2. 已满足 `success` 则跳过。
3. 否则执行 `login.steps` 或 `login.impl`。
4. 再校验 `success`；不通过报环境错误。

`success.url_path` 只在未配置 `localStorage` 时使用；配置了 token 时以 token 为准，避免页面停在登录页但实际已登录的误判。

## 11. 命令与退出码

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" doctor
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" list
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" run --flow <名称> --env dev --var order_no=WO001
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" probe --url ${BASE_URL}/index
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" diagnose
```

命令默认从当前仓库自动识别项目；需要覆盖时加 `--project <key>`。运行产物落在 `<workspace>/browser/`（profile、reports、artifacts、probes、traces、evidence、state）。

### 选项

| 选项 | 适用 | 说明 |
|---|---|---|
| `--var 名称=值` | run | 流程参数，可重复；必填变量缺失在启动浏览器前报错 |
| `--env 名称` | run / probe | 指定环境；默认取流程的 `env`，再取 `defaults.env` |
| `--headless` | run / probe | 默认已经是无头；仅在配置显式写了 `headless: false` 的一次性启动中用于覆盖为无头，常驻模式无影响 |
| `--headed` | run / probe | 本次显示窗口（最大化）；一次性启动，会先关掉该 profile 的常驻浏览器 |
| `--watch` | run | 观看模式：显示窗口并慢放，动作前框出目标元素，页面右上角有暂停/继续、调速和当前步骤，控制条可拖到任意位置；一次性启动，会先关掉常驻浏览器 |
| `--profile 路径` | run / probe | 换浏览器 profile，用于绕开被占用的 profile 或强制重新登录 |
| `--trace` | run | 录制 Playwright trace；只在失败时随诊断包保留，通过后自动删除 |
| `--json` | list / run | 机器可读输出（run 的 `screenshots` 列出关键结果截图路径、标题和类型） |
| `--resume` | run | 从上次失败的步骤之后继续；流程文件、输入或环境变化时自动从头开始，流程通过后断点自动删除；已拍的关键截图随断点保留 |
| `--label 名称` | probe | 探索快照名称 |
| `--all` | stop / clean | stop：关闭本机所有项目的常驻浏览器；clean：清空运行产物并清理本机所有 profile 缓存 |

### 常驻浏览器

默认（`defaults.resident: true`）：`run` / `probe` 连接一个后台常驻的专用无头 Chrome，跑完只关自己开的页面并断开，浏览器留着给下一次用。

- 状态文件：`<profile>.resident.json`（pid、调试端口），与 profile 目录同级；调试端口只监听 `127.0.0.1`，每次随机。
- 不存在或已被关闭时，下一次 `run` 自动拉起；`stop` 关闭它。
- 同一 profile 同时只能被一个 Chrome 占用：`--headed` 和 `resident: false` 的一次性启动会先关掉该 profile 的常驻浏览器。
- 运行中浏览器被关：退出码 4，提示「测试浏览器在运行过程中被关闭」，不生成诊断包。

视口：常驻和 `--headless` 固定 1280x720，`--headed` / `--watch` 最大化。两者页面尺寸不同，对比失败时要用同一种模式。

### 观看模式

`run --watch` 和 `--headed` 一样显示窗口、一次性启动，但会：

**演示顺序**：`--watch` 只用于向用户展示刚在无头下通过的流程。流程没通过或需要修改时，回到无头常驻模式修，修好后再演示；不要在观看模式里反复试错（每次都要杀常驻、起窗、关窗，开销大）。`probe` 同理只无头使用。用户说「演示」时直接 `run --watch` 跑已沉淀流程，不要另写脚本或手开 Chrome 代替。

- 在每个步骤开始前停顿，默认 1.5 秒；步骤文案较长时按阅读速度自动延长（最多 5 秒），并随当前档速同比例缩放，便于看清操作过程；流程 YAML 不用改。
- 在页面右上角注入控制条（可拖到任意位置，位置按站点记住）：`暂停/继续`、`慢一点`（0.2/0.5/0.8/1.5/2.5 秒五档）、`快一点`，并显示当前步骤；长文案自动换行完整显示，不再用省略号截断。
- 每类定位动作（点击/输入/选择/勾选/悬停）执行前，把目标元素框出来并标上动作，如「点击 · 提交订单」；目标文字最多取 40 字并完整换行显示，停顿 `min(0.5 秒, 当前档速的一半)` 后再执行，高亮停留时间随文字长度延长（最长约 4 秒）。高亮层不拦鼠标，取不到元素位置时静默跳过，不影响流程结果。
- 控制条和高亮层使用 closed shadow DOM，页面自身的定位器和断言看不到它们；高亮文字不会让 `get_by_text` 等非 exact 定位多命中，控制条按钮也不会混进页面按钮查询。
- 演示文案要给观众看得懂：流程步骤 `name` 和 `impl` 里的 `ctx.watch.pace(...)` 写完整短句（说明这一步在验证什么、看哪一列），不要只写「单号」「下一步」这类过短提示；控制条会完整显示全文。
- `impl` 步骤里直接调用 `ctx.page` 的常见 Playwright 动作会自动高亮并按档速停顿，也会响应暂停/继续；`ctx.watch.click/fill/select/check/hover` 仍可用且不会重复停顿。`page.keyboard.*` / `page.mouse.*` 等底层操作不拦截，需要演示时用 `ctx.watch.pace` / `ctx.watch.highlight`。写法见「8. impl」。
- 点「快一点/慢一点」后控制条上的档速文字立即变化；实际停顿从下一次步骤边界或 impl/`ctx.watch` 动作开始，不会打断当前这一拍。点「暂停/继续」按钮立即切换文案并防连点误触；暂停轮询和状态刷新带超时，页面跳转或暂时无响应时不会卡死演示。正在执行的一次点击/输入无法冻结，暂停期间手动操作页面可能导致后续步骤对不上。
- 演示结束后浏览器保持打开：控制条变成「演示结束 · 通过/失败」并出现「关闭浏览器」按钮，命令一直等用户点它或直接关窗口才结束（关窗口不算环境错误，结果仍然有效）。
- 失败截图前临时隐藏控制条，截图后重新显示；控制条只存在于本次观看模式，不影响后台常驻跑法。

| 退出码 | 含义 |
|---|---|
| 0 | 通过 |
| 1 | 流程失败 |
| 2 | 配置错误（含流程引用了未定义的变量） |
| 3 | 流程不存在 |
| 4 | 环境错误（含运行中测试浏览器被关闭） |
