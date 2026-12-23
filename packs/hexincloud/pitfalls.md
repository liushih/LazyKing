# 造数坑

## 新建订单被自动审核并生成包裹，留不住 wait_review

**现象**：给 TTS/AMZ 等店铺造的手工单，落库后十几秒内从 pending_submit_approval 直接变成
wait_ship，并生成包裹、占掉库存；依赖 wait_review 的用例（低库存包裹质检）拿不到数据。

**原因**：这些店铺在 dev 配了自动审核/自动生成包裹（平台侧设置），手工单一落库就被推走。

**绕法**：造低库存单时优先挑 SHOP 系店铺（store_code like '%SHOP%'）的历史订单来复制店铺；
TTS/AMZ 店铺只用于不依赖 wait_review 的用例。

**适用**：所有依赖「等待审核」状态的造数与页面流程。

## B2C 转仓报「面单未归档」

**现象**：B2C 直发转仓 `batchTransferWarehouse` 返回失败行 `reason=面单未归档`；
对已手工填跟踪号的包裹调 `applyShippingLabel` 报「跟踪号已手工填写，不可获取面单」，
未填跟踪号时又报「请先获取或填写物流跟踪号」。

**原因**：转仓前置校验 `OmsPackageTransferDocGate` 要求非 B2D（或非 CN 仓）包裹同时具备
有效跟踪号和 OSS 面单附件；而「获取面单」接口只服务物流网关自动取号的场景，手工填号后会被拒。

**绕法**：模拟页面手工填单——先 `POST /resource/oss/upload`（multipart 字段 `file`）传一张
最小 PDF 拿到 `ossId`，再 `POST /oms/package/fillTrackingNo` 同时带
`trackingNo` 与 `shippingLabelOssId`，之后转仓即可通过。

**适用**：所有非 B2D 的 B2C / 调拨转仓造数（dev、test 均需）。

## B2D 手工单停在 wait_review 且不生成包裹

**现象**：B2D-ALI 店铺手工单审批后仍为 `wait_review`，30 秒内没有 `oms_package`；
显式 `generatePackage` 后，`/masterdata/logisticsType/match` 返回 0 行。

**原因**：B2D 店铺没有自动建包策略，需要显式建包；物流匹配接口要求
`customsClearanceModel` 与 `sysSkuLogisticsAttrs` 均非空，包裹报关为空时匹配不到 B2D 物流方式。

**绕法**：建单后显式 `POST /oms/order/generatePackage`，再
`POST /oms/package/setCustomsMode?customsMode=0110`（B2D-ALI 常用报关），然后匹配、选物流、
填跟踪号、转仓即可到 `WAIT_PICK`。脚本见 `scripts/chain_b2d.py`。

**适用**：B2D 手工单造数（dev、test）。

## 手工单建单任务失败：请选择订单所属渠道

**现象**：`POST /oms/manualOrder` 返回 taskId，但异步建单任务 `USER_TASK:TREE:<taskId>:UNIT_ROW` 的
result=FAIL，reason=「请选择订单所属渠道」，订单不落库。

**原因**：TTS 平台（例如店铺 FG-TTS-US-001）的手工单要求 `basicInfo.platformChannel` 必填，
取值 TTS 或 TTL；非 TTS 平台不校验。

**绕法**：`basicInfo` 带上 `"platformChannel": "TTS"`。

**适用**：所有走 `/oms/manualOrder` 的造数脚本，含低库存 B2D 用例。

## 手工单建单任务失败：商品税率不能为空

**现象**：同上，reason=「商品税率不能为空」。

**原因**：`POST /oms/manualOrder/item-stage/items` 追加明细不带税率字段。

**绕法**：追加后用 `PUT /oms/manualOrder/item-stage/items/{clientRowId}?clientDraftId=...`
补 `productTaxRate`（同时可改 orderQty/unitPriceExclTax）。

**适用**：同上。

# 仓库约定

## `.gitignore` 只改本地，永不提交

**规则**：本项目的 `.gitignore` 视为**本地个人配置**——需要忽略什么就直接追加，但不要 `git add .gitignore`、不要提交。改动留在工作区即可。

**为什么**：里面的 LazyKing / data-tools 条目是个人工具链的产物，对同事没有意义；提交会跟他人规则冲突，也容易把个人路径带进共享仓库。

**做法**：
1. 先 `git status --porcelain -uall` 确认目标路径确实**未被跟踪**（已被跟踪的文件加 ignore 不生效）。
2. 追加到 `.gitignore` 末尾，带一行注释说明来历。
3. 不 stage、不 commit。提交业务改动时只挑业务文件。

**边界**：像 `.mcp.json` 这种**已经入库**的文件，要让 ignore 生效必须先 `git rm --cached`（会产生一次删除提交），是否做由人决定，别自动执行。

## 切环境时 `HEXIN_BASE_URL` 被 .env 覆盖，请求打到 dev

**现象**：脚本里设 `os.environ["HEXIN_BASE_URL"] = <test 地址>`，再 `import hexin_client`，结果所有请求仍打到 dev；甚至会出现「test 环境查不到 test 数据、反而能查到 dev 数据」，很容易误判成环境连错库。

**原因**：`hexin_client.py` 模块导入时执行 `_load_dotenv()`，无条件把 `.env` 里每个键写回 `os.environ`，且模块级的 `BASE_URL` 在导入时就已经取值。导入前设置的环境变量会被覆盖。

**绕法**：**导入之后再改模块属性**
```python
import hexin_client as hc
hc.BASE_URL = "http://192.168.66.12/dev-api"   # test
c = hc.HexinClient(); c.login(force=True)
```
切账号同理：`hc.USERNAME = ...; hc.PASSWORD = ...` 要在导入后设置。

**适用**：所有需要临时切换环境或账号的造数/回归脚本。
