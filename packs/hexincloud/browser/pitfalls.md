# 浏览器测试坑库

## P1 登录成功判断不能用 /index 正则

- 现象：登录后脚本仍认为没登录，或登录页被误判为已登录
- 原因：登录页 URL 的 `redirect` 参数里也含 `/index`，正则匹配整个 URL 会误命中
- 绕法：只比较 `urlparse(url).path == "/index"`；`browser.yaml` 的 `success.url_path` 已按 pathname 判断
- 适用：所有带登录跳转的前端

## P2 侧边栏也有「查询」按钮

- 现象：点击查询后列表没刷新，实际点到了侧边栏
- 原因：文本选择器同时命中侧边栏和页面按钮
- 绕法：用 `data-testid`、`{in: row, ...}` 限定范围，或加精确文本/`last: true`
- 适用：所有带同名侧边栏按钮的页面

## P3 B2D 待发货行的「更多」菜单在弹层里

- 现象：点击行内「更多」后直接找「修改物流方式」会超时
- 原因：菜单项在浮动层里，且页面其他位置可能有同文案
- 绕法：先等「修改物流方式」可见，再用 `exact: true, last: true` 点击；打开后等 `/b2dLogistics/context` 和 `b2d-update-logistics-dialog`
- 适用：B2D 出库待发货列表

## P4 用 wait_visible 等表格行会因多命中失败

- 现象：`wait_visible: {css: "table tbody tr"}` 报「命中 32 个元素」，流程在切页签步骤失败
- 原因：定位器默认严格匹配，列表有多行时 `css` 命中多个；`wait_visible` 要求唯一元素
- 绕法：等列表有数据用 `expect_count: {locator: {css: "table tbody tr"}, min: 1}`；等某一行用 `use_row` + `wait_visible: true`
- 适用：所有列表页

## P5 切页签后要等对应页签的列表接口，不能只等 pickingPlan/list

- 现象：用单号定位行偶尔超时，实际页面还停在上一个页签的数据
- 原因：`/wms/pickingPlan/list` 在切页签前后都会请求，只等路径会命中上一个页签的响应
- 绕法：等带页签参数的请求，如 `wait_response: {url_contains: planTab=WAIT_SEND_DIRECT}`
- 适用：B2D/B2C 出库列表的页签切换

## P6（已更正）「日志」点击无响应不是遮罩问题

- 现象：流程第 8 步「打开行日志」超时，没有发出 /log/operlog/treeByBizKey 请求；诊断包里没有控制台报错，点击点上最顶层元素就是「日志」按钮本身
- 原因：曾误判为「弹框关闭动画的遮罩挡住点击」，后经实测推翻（不经过弹框、等网络空闲、点其他单号均复现，且点击确实到达按钮）。2026-11-03 11:44（北京时间）被测前端被重新发布，之后同一流程稳定失败；发布前同一流程多次通过
- 绕法：失败时先查被测系统自身是否变化——`curl -I <前端地址>` 看 Last-Modified，并手工在页面点一次对应按钮；确认功能本身变了再改流程，不要先改选择器或加等待
- 适用：所有在共用 dev/test 环境上的联调；测试期间目标系统可能被他人发布

## P7 点击前要等目标元素位置稳定

- 现象：列表异步渲染时，点击偶尔落在旧坐标上
- 原因：元素位置在布局完成前仍在变化
- 绕法：引擎已在 click/fill/select/check/hover 前自动等目标位置连续稳定；无需在流程里加固定等待
- 适用：所有异步渲染的页面（来自引擎的防护，不是第 8 步失败的根因）

## P8 添加商品弹窗：初始全量加载与搜索响应竞态，先等初始加载再搜索

- 现象：新建免费样品入库时，「确认添加」后明细表为空或加进了别的商品（如「吊牌」），流程在「明细行出现」失败；同一流程有时通过有时失败
- 原因：打开弹窗会请求一次未筛选的 `/wms/orderIn/manual/vendorSkus`（100 条），紧接着搜索又发一次带 `&sku=` 的请求；两个响应到达顺序不定，未筛选的结果后到会覆盖筛选结果，已勾选的行随之错位或丢失（被测前端自身的竞态，非引擎问题）
- 绕法：点「添加商品」时同步等 `/orderIn/manual/vendorSkus` 响应（`wait_response`），初始加载完成后再填 SKU 搜索
- 适用：所有「弹窗打开即加载、再按条件搜索」的选择弹窗

## P9 点击后 URL 已变，但 wait_url 仍超时（其他入库质检列表 → 编辑页）

- 现象：点列表行「编辑」后页面已进入 /purchase/otherInboundQcDetail，`wait_url: {contains: ...}` 仍报超时，「实际」显示旧 URL
- 原因：被测前端用标签页路由，URL 变化时机与引擎读取不一致（未深究）
- 绕法：不在点击步骤写 `wait_url`，改在下一步等目标页文本（如「其他入库质检编辑」）
- 适用：列表点行内按钮跳到详情页的流程

## P10 点击父级目录会折叠已展开的侧边栏子菜单

- 现象：流程里先点「采购」再点「质检」后，点「包裹质检」一直超时，诊断显示元素存在但 `element is not visible`
- 原因：「质检」子菜单默认已展开，再点一次标题会把它折叠，子项随之隐藏
- 绕法：只展开顶层菜单（采购），子目录默认展开时不要再点；需要确保展开时先判断子项可见，不可见再点父级
- 适用：ERP 左侧多级菜单的所有页面

## P11 el-select 的占位符不是 input placeholder

- 现象：`fill/click: {placeholder: 请选择质检员}` 超时，页面上明明有这个提示
- 原因：Element Plus 把占位符渲染成 `.el-select__placeholder` 里的 span，input 没有 placeholder 属性
- 绕法：用 `click: {text: 请选择质检员, exact: true}` 点开下拉；选项用 `.el-select-dropdown__item:visible` 加 `last: true`
- 适用：所有 el-select 下拉

## P12 定位器不支持 first，只有 last

- 现象：`{css: ..., first: true}` 报「定位器含未知字段：first」
- 原因：流程引擎只实现了 `last`
- 绕法：用 `:visible` 收窄后取 `last`，或用 CSS 的 `:first-child` / 伪类；需要精确项时改用文本点击
- 适用：所有需要从多个候选中取一个的步骤

## P13 ui-ERP-dev 任务没有分支参数，发版后可能仍是旧代码

- 现象：Jenkins 报 `[SUCCESS] ui-ERP-dev #967`，几分钟后打开 dev 前端，页面还是改造前的结构（HTML 里没有 `el-tabs` / `standard-modal`，仍是 `filter-field` / `detail-grid`）
- 原因：`jenkins.yaml` 注明「任务本身没有构建参数」，`ui-ERP-dev` 固定构建它自己配置的分支（通常是 dev）；CLI 回显的「分支：feature/...」只是本地当前分支，不会传给任务。特性分支没合进 dev 时，构建成功也只重新发布了 dev 的旧代码
- 绕法：发版后先按页面标记物确认部署版本（如 grep `standard-modal` / `el-tabs`），或在改造前记录 `curl -I` 的 Last-Modified 与页面关键字，对不上就说明构建的分支不是当前分支；需要分支级验证时改用本地 `npm run dev` 连 dev 接口
- 适用：所有 ui-ERP-* 任务；后端 ERP-*-dev 任务同理，触发成功 ≠ 当前分支已部署

## P13 加工出库行内按钮在「更多」菜单里

- 现象：按行找「通知质检」「转至待出库」「取消」等按钮超时，行里只看到「详情」「更多」；误以为按钮没渲染或权限不足
- 原因：加工出库用 `ErpRowActions`，行内只直出「详情」，其余动作（通知质检/转至待出库/转至已出库/取消/仓储备注等）都在「更多」浮层菜单里
- 绕法：先点行内「更多」，再在 `.row-action-menu:visible` 里按文本点目标项；不要直接 `get_by_role` 找行内按钮
- 适用：加工出库、加工计划、拣货列表等所有 ErpRowActions 行

## P14 ErpRowActions 的菜单被 teleport 到 #erp-row-action-menu-root

- 现象：点了行内「更多」，用 `{in: row, role: button, name: 操作日志}` 等它可见，一直超时；诊断 HTML 里行内只有「详情」「更多」两个按钮
- 原因：行操作菜单通过 teleport 渲染到页面级容器 `#erp-row-action-menu-root > .erp-row-action-menu-portal`，不在 `<tr>` 里，行级 locator 永远找不到
- 绕法：等待 `#erp-row-action-menu-root .erp-row-action-menu-portal` 可见，断言也用页面级 CSS，例如 `expect_count: {locator: {css: "#erp-row-action-menu-root button:has-text('审批')"}, eq: 0}`；同一时刻只会有一个菜单打开
- 适用：退件列表、加工出库等所有 ErpRowActions 行；断言「某个动作不可见」时用页面级菜单容器，不要用行 locator

## P15 probe --url 必须写完整地址

- 现象：`browser.py probe --url /wms/returns/returnList` 报 `net::ERR_FILE_NOT_FOUND at d:/.../wms/returns/returnList`
- 原因：相对路径被当成文件系统路径，不会拼 `base_url`
- 绕法：传 `http://192.168.66.11/wms/returns/returnList` 这样的完整地址
- 适用：所有 probe 调用

## P? B2D 出库造数不能直接调 completePick

- 现象：B2D 出库调 `/wms/pickList/completePick` 返回成功，但拣货明细 `picked_qty=0`、`lack_qty=全量`，出库落到 `LACK_ERROR`，后续在「核单装箱」页签找不到该单。
- 原因：`WmsPickListServiceImpl` 对 B2D 出库（`convertB2cRemainToLack(detailEntities, b2dOutNos)`）会把未报数的余量整批写进 `lack_qty`，随后 `deductRemainInventory` 算出的剩余为 0。B2D 的实拣数量必须先报数。
- 绕法：改用 `POST /wms/pickList/savePick`，body `{pickingOrderNo, forceComplete:false, requestId, lines:[{detailId, thisPickQty}]}`，全部拣完会自动完成主单。不要走 PDA 的 `/wms/debug/pdaPicking/submit`，那条路要「本仓 PDA 作业权限」，超级管理员 admin 反而没有（数据权限为空且接口禁止改超管）。
- 适用：B2D 出库造数到「待核单」；B2C 出库不受影响。

## P? 包裹质检详情的疵品数改到弹窗里填

- 现象：旧流程在疵品行表格里直接填「疵品数」列，提交后质检单却是无疵品、直接完成。
- 原因：疵品表格列已改为「不良品分类 / 不良工艺摘录 / 疵品数 / 删除」，疵品数那格是个按钮（`.qc-defect-count-tag`），点开「填写疵品数」弹窗（`table.package-qc-qty-table`）才按 SKU 录件数。旧选择器 `td:nth-child(2) input` 现在落在「不良工艺摘录」上，件数没写进去。
- 绕法：依次 点 `.qc-defect-count-tag` → 等 `section.standard-modal:has-text('填写疵品数')` → 填 `table.package-qc-qty-table tbody tr >> nth=0 >> input` → 点 `.query-btn-primary` 关闭 → 再提交结果。
- 适用：包裹质检「质检执行」页签的疵品录入。

## P? 手工建单只入队，dev 后台任务不产出订单

- 现象：`POST /oms/manualOrder` 返回 200「订单创建任务已提交，正在后台处理」，但轮询 2 分钟、甚至全库 `oms_order.create_time > now() - interval '15 minutes'` 都是 0 行，订单从未落库。
- 原因：建单是后台任务，dev 环境的 worker 没有消费队列（任务表在现有库里也查不到，无从取错误详情）。不是请求体、店铺或 SKU 的问题。
- 绕法：需要新订单时只能等 worker 恢复，或改用已有待审订单。造数实体 `b2d_order_low_stock` 已按合规流程接进 `adapter.yaml`，worker 恢复后可直接 `run.py --entity b2d_order_low_stock`。
- 适用：本机 dev 环境的所有手工建单相关流程（b2c/b2d/低库存造数）。

## P? 手工建单任务失败：商品税率不能为空

- 现象：`POST /oms/manualOrder` 返回 200 和 taskId，但订单始终不落库。
- 原因：建单任务本身没挂。任务失败原因存在 Redis `USER_TASK:TREE:<taskId>:UNIT_ROW` 里，读出来是 `result=FAIL, reason="商品税率不能为空"`。`/item-stage/items` 追加明细的入参没有税率字段，必须再用 `PUT /item-stage/items/{clientRowId}` 补 `productTaxRate`。
- 绕法：追加后拿到 `rows[0].clientRowId`，PUT `{orderQty, unitPriceExclTax, productTaxRate}`（query 带 clientDraftId）；建单后订单状态是 `pending_submit_approval`，要调 submitApproval + approve 才到 `wait_review`。
- 适用：所有手工建单（含适配层 b2c/b2d 建单链路）。查任务失败原因的通用手法：拿到 taskId 后读 Redis 该 key，项目需在 `adapter.yaml` 的 dev 段配 `redis_prefix` 与 `DEV_REDIS_*`。

## P16 提货单「生成提货单」灰掉时先看状态

- 现象：勾选 `WOS26112601027` 后「生成提货单」一直禁用，自动化以为没选中
- 原因：这张单已经是待上传（`DO261128001001`），生成按钮只对可提货生效。待上传要点行内「上传」，已上传才能「转已发货」
- 绕法：待上传走上传附件；转已发货进度弹窗结束后先点「关闭」，再切「已发货」页签核对，不要在弹窗还开着时点刷新
- 适用：提货单管理，包裹转仓这条出库单


## `--profile` 传相对路径导致「常驻 Chrome 启动失败」

**现象**：`browser.py run --profile demo1` 报「常驻 Chrome 启动失败（profile: demo1）」，换任何 profile 名都失败；不加 `--profile` 用默认 profile 时反而可能正常。

**原因**：`profile_path()` 对 `--profile` 直接 `Path(override)`，相对名会落到**当前工作目录**下（如仓库根目录的 `./demo-lsh`），Chrome 拿到相对 `--user-data-dir` 后起不来，端口始终不监听，工具报启动失败。

**绕法**：`--profile` 一律传绝对路径，例如
`--profile "<workspace>/browser/profiles/demo-lsh"`（`<workspace>` 取自 `project.py show --json`）。
多个会话并行时各用一个绝对路径 profile，互不干扰；不要对别人正在用的 profile 执行 `browser.py stop --project <项目>`。

**适用**：所有需要自定义 profile 的场景（登录态过期换 profile、多会话并行）。

## impl 步骤里 ctx.logger 可能是 None

- 现象：`browser.py run` 流程在 `impl` 步骤失败，报 `AttributeError: 'NoneType' object has no attribute 'info'`，但页面操作和接口都正常
- 原因：`flow.py` 给 impl 的 `ctx.logger` 传的是 `None`（只有引擎内部步骤会带 logger），脚本里调 `ctx.logger.info(...)` 必崩
- 绕法：impl 里不要用 `ctx.logger`；需要留痕就把结果写进 `ctx.data_home/browser/probes/*.json`，或直接返回 dict
- 适用：所有项目 `scripts/*.py` 的 impl 步骤（跑完读 probes 文件即可拿到指标）

## 同页多个 standard-modal 时不要用 has_text 过滤

- 现象：`page.locator("section.standard-modal").filter(has_text="选择加工出库单").first` 等到了弹窗可见，但弹窗里的 `.procin-picker-table tbody tr` 10 秒都找不到；失败快照里表格明明有 20 行
- 原因：页面同时开着「新增加工入库」和「选择加工出库单」两个 standard-modal，文本子串过滤不唯一，`.first` 按 DOM 顺序取到了另一个弹窗
- 绕法：用结构定位，例如 `page.locator("section.standard-modal").filter(has=page.locator(".procin-picker-table"))`
- 适用：所有页面内会同时存在多个弹窗的选择/确认场景

## P7 加工出库行「更多」菜单点菜单项后不自动收起

- 现象：点「生成提货单」后，下一步再点行内「更多」会把菜单关掉，随后找不到「转至已出库」超时
- 原因：菜单项点击不清 `activeActionMenuKey`，菜单保持展开；再点「更多」是 toggle
- 绕法：每个菜单动作后加 `press: Escape` 收口，再重新点「更多」
- 适用：加工出库、加工计划等 ErpRowActions 行操作菜单

## P8 文件选择框要用 expect_file_chooser 接管

- 现象：点「上传提货单附件」走原生文件框，流程卡住或上传没发生
- 原因：页面里是隐藏 input，点击后由浏览器弹原生框
- 绕法：impl 里 `page.get_by_text(文本, exact=True).last` 定位菜单项，`with page.expect_file_chooser() as fc: ctx.watch.click(locator)`，再 `fc.value.set_files(路径)`；`ctx.watch.click` 的第一个参数是定位器/选择器字符串
- 适用：所有隐藏 input 的文件上传

## P9 疵品进出确认执行后行会移到「已执行」页签

- 现象：确认成功后还在「全部/待执行」断言行状态「已执行」会失败
- 原因：列表默认页签不展示已执行行（或行已从当前结果集移除）
- 绕法：提交后切到「已执行」页签再断言单号存在
- 适用：疵品进出确认列表

## P10 疵品进出确认页签不是 role=tab

- 现象：`get_by_role("tab", name="已执行")` 超时
- 原因：页签是自定义按钮，不是 el-tabs role
- 绕法：执行后回到列表，按单号定位行，断言行文本含「已执行」
- 适用：疵品进出确认列表

## P17 上传提货单附件不在加工出库行菜单里

- 现象：加工出库行「更多」菜单里找「上传提货单附件」一直超时，菜单只有转至待出库/通知质检/转至已出库/取消等
- 原因：行内上传入口已下线，附件统一在「提货单管理」页的待上传行上传
- 绕法：从仓储菜单进提货单管理，按出库单号定位行后点「上传」，走 `.delivery-order-upload-dialog`；加工出库页只负责展示 `deliveryUploadTime` 并据此禁用「转至已出库」
- 适用：加工出库/提货单管理相关流程

## P18 流程脚本里的数据库校验默认连 dev 库

- 现象：test 环境跑 `_prepare-processing-outbound`，计划提交成功、页面已有单号，但步骤报 `list index out of range`；后续用 out_no 查状态也查不到
- 原因：`probe_step.db_connect` 按 `HEXIN_DB_PREFIX` 选库，默认 `DEV`，不跟随 `browser.py --env test`
- 绕法：跑 test 流程时在命令前加 `HEXIN_DB_PREFIX=TEST`；另外 test 的加工类型/加工工厂名称与 dev 不同，建计划时传 `type_label`、`factory_label`，需要跳过质检时传 `qc_before=N qc_after=N`
- 适用：所有带 `fetch_all`/`_outbound_state` 等数据库校验的流程

## P19 缺货异常路由与筛选字段位置

- 现象：直接打开 `/wms/lackAbnormal` 是 404；缺货类型下拉定位到元素但不可见
- 原因：test 的缺货异常菜单挂在「设置」下（父菜单 path=`masterdata`），实际路由是 `/masterdata/lackAbnormal`；查询区首行只放仓库/库位/SKU 三个字段，盘点状态和缺货类型在「展开」后的区域
- 绕法：goto `/masterdata/lackAbnormal`；先点查询区「展开」（`last: true`），再操作缺货类型 el-select
- 适用：缺货异常（LackAbnormal）列表流程，dev/test 均可能沿用同一菜单配置

## P17 出库列表切页签会带入「转仓时间近 15 天」

- 现象：B2C/B2D/调拨出库切到待核单、待推送封箱、已推送待封箱等页签后，早期单据查不到，`use_row` 一直超时
- 原因：这些页签切换会自动带入「转仓时间」近 15 天（后端映射 `wms_picking_plan.create_time`），且该字段位于查询区「展开」后才显示
- 绕法：先点「展开」，再点转仓时间输入框的 clear 图标（`.el-range__close-icon`），再点 `.query-btn-primary` 查询；测试单较老时必做。T-17583 回归已封装为 `scripts/t17583_steps.py:prepare_transfer_filter`
- 适用：B2C/B2D/调拨出库列表的 WAIT_CHECK / WAIT_PUSH_SEAL / WAIT_SEAL_BOX / SEND / ALL 等页签

## P18 计划列表首行复选框被吸顶表头遮挡

- 现象：对行内 `input.standard-checkbox` 执行 `check` 超时；`check(force=True)` 报「Clicking the checkbox did not change its state」
- 原因：吸顶 `thead` 覆盖首行复选框坐标，坐标点击实际落在表头复选框上
- 绕法：用 DOM click：`checkbox.evaluate("el => el.click()")`，再 `page.wait_for_function("el => el.checked", arg=handle)`；不要用坐标点击。T-17583 回归封装为 `scripts/t17583_steps.py:check_row_checkbox`
- 适用：B2C/B2D 原生 table 列表的首行勾选

## P20 dev 与 test 的质检要求字典文案不同（后期 vs 尾期）

- 现象：B-14331 流程在 test 通过，dev 第 7 步断言「尾期质检」失败，实际下拉是「前期质检/中期质检/后期质检/装箱质检」
- 原因：同一字典值 `late_qc` 在 dev 的文案是「后期质检」、test 是「尾期质检」；前端按 code 过滤，四个选项本身正确
- 绕法：文案用环境变量 `LATE_QC_LABEL`（在 `browser.yaml` 的 `envs.<env>` 配值，流程 `vars` 声明 `required`），不要写死
- 适用：B-14331 采购单质检要求流程；其它依赖字典文案断言的流程

## 保存后自动返回列表的页面不要断言「保存成功」toast

- 现象：编辑物流方式点「保存」后，`wait_text: 包含 保存成功` 失败，但失败快照显示已经回到列表且新值已展示
- 原因：保存成功提示在 `returnToList` 切页签时立刻消失，断言窗口太短
- 绕法：保存步骤只等保存接口 200，回列表后按行断言落库字段值
- 适用：所有保存后自动关闭页签/返回列表的表单

## 物流方式详情页有两个「返回」按钮

- 现象：详情页 `role=button[name=返回]` 报「命中 2 个元素」
- 原因：页头 `.page-head-left` 与页脚 `.page-footer` 各渲染一个「返回」
- 绕法：用 `last: true`，或 CSS `.page-footer button.query-btn`
- 适用：物流方式详情等带页脚操作栏的详情页

## 前端发布后旧哈希资源路径返回 index.html

- 现象：curl 快照里的 `/js/xxx.<旧哈希>.js` 得到 200，但内容是 index.html，误判为前端没发布
- 原因：nginx SPA 回退，任何不存在的路径都返回 index.html；发布前打开的页面快照里记的是旧哈希
- 绕法：发布后重新 probe 取最新页面的资源哈希，再下载资源 grep 关键文案；也可看 `/index.html` 的 `Last-Modified`
- 适用：发布后核对前端是否生效

## 疵品调拨的「和新海外仓」是一组仓，不是单个仓名

- 现象：在调出仓下拉里筛「和新海外仓」没有匹配项，误以为功能没生效
- 原因：主数据用 `warehouseIsHxOverseas=1` 标记一组海外逻辑仓（美中PL-SHOP海外仓、美西FG-AMZ海外仓等），没有叫「和新海外仓」的单仓
- 绕法：从 `/masterdata/warehouse/redis?status=Enable` 取 `warehouseIsHxOverseas=1` 的具体仓名做筛选值；报废/材料仓仍应被排除
- 适用：T-17832 手工疵品调拨调出仓回归


## 列表操作后原地重查可能读到旧行，需重新打开列表

- 现象：一键上架接口已成功，但同一页面内重新填单号查询后行状态仍是「待上架」，轮询 60 秒不变
- 原因：原地查询命中的列表 DOM 未随新响应重建，`expect_text` 绑定在旧行上
- 绕法：操作成功后先 `goto` 重新打开列表，再查询并断言；数据库状态以 `wms_order_in.in_status` 为准
- 适用：入库单、出库单等列表的批量操作后校验（T-17832 已沉淀为 `t17832-inbound-putaway`）

## 调拨需求单列表路由是 /wms/WMS/transferDemand

- 现象：直接 goto `/wms/transferDemand` 渲染 404 页面，查询输入框和行操作都找不到
- 原因：菜单层级为 仓储(`wms`) → 调拨管理(`WMS`，大写) → 调拨需求单(`transferDemand`)，动态路由拼接后中间段是大写
- 绕法：列表页用 `/wms/WMS/transferDemand`；接口仍是 `/wms/transferDemand/list`、`/wms/transferDemand/{id}/approve` 等小写路径，不要一起替换
- 适用：调拨需求单列表的审核、转仓、详情等浏览器流程

## 海外仓「转至发货」有两个连续原生 confirm

- 现象：点「转至发货」后页面提示「1条数据已加入发货队列」，但流程等待超时、未捕获提示；只接一个 dialog 时第二个弹窗被自动取消。
- 原因：物流方式为空时先弹「物流方式为空，是否继续？」，确认后再弹「确定加入发货队列？发货由队列执行，成功后不可撤销」，`page.once` 只处理第一个。
- 绕法：当前 Chrome 下 dialog 事件里 `accept()` 会报 `No dialog is showing`；点击前用 `page.evaluate("window.confirm = () => true")` 覆盖，再点按钮（见 `scripts/overseas_steps.py:accept_and_deliver`）。
- 适用：Y48 待发货「转至发货」。

## 海外仓备货入库一键上架报“无法获取sku库位信息”

- 现象：Y47「一键上架」提示已触发，但队列任务「调拨入库一键上架」反复失败，入库 putaway `actual_num` 一直为 0，ERP 镜像入库单停在 `WAIT_LISTING`。
- 原因：调入仓库位没有绑定该子 SKU（`storage_position_skus` 无记录）。
- 绕法：库位管理 `/app/Y37` → 目标库位行「更多」→「库位SKU」→「新增SKU」→ 填子SKU → 保存（`POST /api/v1/storage-positions/{id}/skus` 返回 201）；再在任务队列对失败任务点「重试」。
- 适用：海外仓→海外仓调拨的入库上架；新 SKU 首次进入目标仓时都要先绑库位。

## 海外仓调拨推送发货报 SHIP_REJECTED“调入仓SKU不存在”

- 现象：出库计划已在 Y48 加入发货队列，队列任务「调拨出库发货」失败：`调入仓SKU<sku>不存在，不能记未入库`。
- 原因：ERP `md_third_warehouse_sku_mapping` 里调入客户存在 `third_sku` 映射，但海外仓该客户的产品档案没有这个 SKU（本次 `WSHb53083-SK02-S-1` 在 FG-TTS 下缺产品）。
- 绕法：换一条两端都有产品档案和库存的 SKU 重新建单；或先在海外仓补齐产品档案。
- 适用：海外仓→海外仓疵品/重组调拨的发货环节。

## T-18162 test 环境实测要点

- 现象：test 环境 `http://192.168.66.12/dev-api` 的 `/auth/login` 是 nginx 405，浏览器登录后仍跳登录页
- 原因：test 后端 API 前缀是 `/test-api`；旧 profile 里可能残留过期 token 导致 `check_login_success` 误判已登录
- 绕法：API 脚本连 `http://192.168.66.12/test-api`；浏览器实测用独立绝对路径 profile（如 `<workspace>/browser/profiles/t18162-lsh`）强制重新登录
- 适用：所有 test 环境浏览器/API 造数与实测

## T-18162 拣货列表与 B2D 缺货查询入口

- 现象：拣货列表按「请输入出库单号」找不到输入框；B2D 出库页按出库单号查不到加工计划生成的出库单
- 原因：拣货列表查询区默认折叠，出库单号是 `textarea[data-query-field-key="outboundOrderNo"]`（占位「英文逗号、空格或换行分隔，最多20个」）；B2D出库页固定 `需要加工：否`，含加工计划的订单出库在「出库单查询」页按搜索内容查（`/wms/outbound/orderOut`，`/wms/orderOut/list`）
- 绕法：先点「展开」再填 textarea；B2D 加工单缺货状态用出库单查询页断言
- 适用：T-18162 B2D 纯委外缺货回归（流程 `t18162-b2d-outsource-shortage`、`t18162-verify-plan-b2d`）
