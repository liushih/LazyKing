"""B2C 直发出库链路，造到已发货（out_status=SEND）。

与 B2D 复用 OMS 建单 → 审批 → 转仓 → 拣货 → 核单，
差别在：选非 B2D 且非组包的物流方式；尾段走「生成提货单 → 上传附件 → 转已发货」。
"""

from __future__ import annotations

import os
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain as _chain_mod  # noqa: E402
import hexin_client as _hexin_client  # noqa: E402
import probe_step as _probe_mod  # noqa: E402
from chain import (  # noqa: E402
    ChainError,
    _get,
    _post,
    approve_order,
    bind_and_print,
    complete_pick,
    fetch_all,
    generate_delivery,
    scan_and_check,
    transfer,
    upload,
)
from hexin_client import BASE_URL, HexinClient  # noqa: E402
from probe_step import SKU, SKU_ID, SKU_NAME, WAREHOUSE_ID  # noqa: E402

# B2C 直发可用组合：门店 PL-TTS-US-001 / 平台 TTS / 仓 565
STORE_ID = 19373
STORE_CODE = "PL-TTS-US-001"
PLATFORM_ID = 30
CUSTOMS_MODE = "9610"

# 转仓前置校验要求包裹已有 OSS 面单附件；造数用最小合法 PDF 代替真实面单
DUMMY_LABEL_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n"
    b"trailer<</Root 1 0 R>>\n%%EOF\n"
)


def _upload_shipping_label(client: HexinClient) -> int:
    res = client.post_multipart(
        "/resource/oss/upload",
        files={"file": ("shipping-label.pdf", DUMMY_LABEL_PDF, "application/pdf")},
    )
    if not res.ok:
        raise ChainError("label", res.msg or f"HTTP {res.code}")
    oss_id = (res.data or {}).get("ossId")
    if not oss_id:
        raise ChainError("label", "上传面单未返回 ossId")
    return int(oss_id)


def _apply_env(ctx: dict) -> None:
    """把适配层选的 base_url / db_prefix 灌给共用脚本（它们按模块常量读环境）。"""
    env = ctx.get("env") or {}
    base = (env.get("base_url") or "").rstrip("/")
    if base:
        for mod in (_hexin_client, _chain_mod, _probe_mod):
            if hasattr(mod, "BASE_URL"):
                mod.BASE_URL = base
        globals()["BASE_URL"] = base
    prefix = env.get("db_prefix")
    if prefix:
        os.environ["HEXIN_DB_PREFIX"] = prefix
    name = env.get("name")
    if name:
        _hexin_client.TOKEN_FILE = _hexin_client.TOKEN_DIR / f".token_{name}.json"
    # 各环境库存不同的 SKU 由适配层 env 覆盖
    overrides = (("sku_id", "SKU_ID", int), ("sku", "SKU", str),
                 ("sku_name", "SKU_NAME", str), ("warehouse_id", "WAREHOUSE_ID", int))
    for key, gname, conv in overrides:
        if env.get(key) not in (None, ""):
            globals()[gname] = conv(env[key])


def _package_rows(order_id: int) -> list:
    return fetch_all(
        "hexin_oms",
        "select id, package_no, customs_mode from oms_package "
        "where order_id=%s and del_flag='0'",
        (order_id,),
    )


def wait_or_generate_packages(client: HexinClient, ctx: dict, timeout: int = 20) -> list[dict]:
    """先等策略引擎建包；未命中的店（如 TTS 平台）显式建包并补报关模式。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rows = _package_rows(ctx["order_id"])
        if rows and all(row[2] for row in rows):
            return [{"id": row[0], "package_no": row[1]} for row in rows]
        time.sleep(2)

    rows = _package_rows(ctx["order_id"])
    if not rows:
        items = fetch_all(
            "hexin_oms",
            "select id, order_qty, pending_ship_qty from oms_order_item "
            "where order_id=%s and del_flag='0'",
            (ctx["order_id"],),
        )
        pkgs = [[{"orderItemId": r[0], "planShipQty": int(r[2] or r[1])}] for r in items]
        gen_body = {"orderId": ctx["order_id"], "packages": pkgs, "warehouseId": WAREHOUSE_ID}
        res = client.post("/oms/order/generatePackage", gen_body)
        if not res.ok and "策略派单队列" in (res.msg or ""):
            # dev 的订单会先进入策略派单队列，需移出后才能显式建包
            rm = client.post("/oms/order/removePolicyQueue",
                             {"ids": [ctx["order_id"]], "source": "MANUAL_ORDER_LIST"})
            if not rm.ok:
                raise ChainError("package", rm.msg or f"HTTP {rm.code}")
            res = client.post("/oms/order/generatePackage", gen_body)
        if not res.ok:
            raise ChainError("package", res.msg or f"HTTP {res.code}")
        for _ in range(10):
            rows = _package_rows(ctx["order_id"])
            if rows:
                break
            time.sleep(1)
    if not rows:
        raise ChainError("package", "包裹未生成")

    for package_id, _, customs in rows:
        if not customs:
            _post(client, "package", "/oms/package/setCustomsMode", [package_id],
                  params={"customsMode": CUSTOMS_MODE})
    return [{"id": row[0], "package_no": row[1]} for row in rows]


def create_order(client: HexinClient, external_no: str) -> dict:
    draft_id = str(uuid.uuid4())
    item = {
        "sysSkuId": SKU_ID, "sysSku": SKU, "sysSkuName": SKU_NAME,
        "orderQty": 1, "unitPriceExclTax": 10, "unitWeight": 0.2,
    }
    appended = _post(client, "create", "/oms/manualOrder/item-stage/items", [item],
                     params={"clientDraftId": draft_id})
    rows = (appended.data or {}).get("rows") or []
    if not rows:
        raise ChainError("create", "追加商品明细失败")
    # 追加接口不带税率，必须用改行接口补上，否则建单任务报「商品税率不能为空」
    row_id = rows[0].get("clientRowId")
    res = client.put(
        f"/oms/manualOrder/item-stage/items/{row_id}?clientDraftId={draft_id}",
        {"orderQty": 1, "unitPriceExclTax": 10, "productTaxRate": 0},
    )
    if not res.ok:
        raise ChainError("create", res.msg or f"HTTP {res.code}")
    summary = _get(client, "create", "/oms/manualOrder/item-stage/summary",
                   {"clientDraftId": draft_id})
    stage_token = (summary.data or {}).get("stageToken")
    if not stage_token:
        raise ChainError("create", "未拿到 stageToken")

    body = {
        "basicInfo": {
            "manualOrderSource": "customer_order", "platformId": PLATFORM_ID,
            "storeCode": STORE_CODE, "storeId": STORE_ID,
            "externalOrderNo": external_no, "platformCurrency": "USD",
            # TTS 平台手工单必须带订单渠道，非 TTS 不校验
            "platformChannel": "TTS",
            "orderSalesman": "admin", "orderRemark": "b2c data",
        },
        "customerInfo": {
            "receiverName": "B2C Buyer", "buyerName": "B2C Buyer",
            "receiverPhone": "13800138000", "receiverEmail": "b2c@example.com",
            "countryName": "United States", "countryCode": "US",
            "provinceName": "California", "provinceCode": "CA",
            "cityName": "Los Angeles", "postCode": "90001",
            "addressLines": "123 Main St",
        },
        "paymentInfo": {
            "settlementMethod": "immediate_pay", "totalAmount": 10,
            "freightAmount": 0, "goodsTotalTax": 0,
            "lines": [{"lineNo": 1, "payMethod": "bank_transfer", "paidAmount": 10,
                       "payCurrency": "USD", "payRatio": 100}],
        },
        "clientDraftId": draft_id,
        "stageToken": stage_token,
    }
    _post(client, "create", "/oms/manualOrder", body)

    for _ in range(20):
        time.sleep(1.5)
        rows = fetch_all(
            "hexin_oms",
            "select id, order_no, order_status from oms_order "
            "where external_order_no=%s and del_flag='0'",
            (external_no,),
        )
        if rows:
            return {"external_no": external_no, "order_id": rows[0][0],
                    "order_no": rows[0][1], "order_status": rows[0][2]}
    raise ChainError("create", "订单 30 秒内未落库")


def _resolve_b2c_logistics(client: HexinClient, package_id: int) -> dict:
    row = fetch_all(
        "hexin_oms",
        "select warehouse_id, customs_mode, platform_id, country_code, store_id, revenue_company_id "
        "from oms_package where id=%s",
        (package_id,),
    )[0]
    warehouse_id, customs, platform_id, country, store_id, company_id = row
    attrs_rows = fetch_all(
        "hexin_oms",
        "select distinct sys_sku_logistics_attr from oms_package_sku where package_id=%s",
        (package_id,),
    )
    attrs = ",".join(sorted({a.strip() for (a,) in attrs_rows if a and a.strip()}))
    params = {
        "warehouseId": str(warehouse_id), "customsClearanceModel": customs,
        "sysSkuLogisticsAttrs": attrs, "platformId": str(platform_id),
        "countryCode": country, "storeId": str(store_id),
        "revenueCompanyId": str(company_id), "pageNum": 1, "pageSize": 200,
    }
    resp = client.session.get(
        f"{BASE_URL}/masterdata/logisticsType/match",
        params=params, headers=client._headers(), timeout=60,
    )
    rows = resp.json().get("rows") or []
    b2c = [
        r for r in rows
        if str(r.get("isB2d", "")).upper() != "Y"
        and str(r.get("isGroupPackage", "")).upper() != "Y"
    ]
    if not b2c:
        raise ChainError("logistics", f"匹配 {len(rows)} 个物流方式，无 B2C 直发")
    return b2c[0]


def select_logistics(client: HexinClient, ctx: dict) -> None:
    for pkg in ctx["packages"]:
        target = _resolve_b2c_logistics(client, pkg["id"])
        _post(client, "logistics", "/oms/package/selectLogisticsMethod", {
            "id": pkg["id"],
            "logisticsTypeId": target["id"],
            "logisticsMethod": target["typeName"],
            "fetchTrackingNo": False,
        })
        pkg["logistics_type_id"] = target["id"]
        # 模拟手工填单：跟踪号与面单一起提交。仅手工填号后走「获取面单」会被物流网关拒绝，
        # 而转仓前置校验要求跟踪号有效且 OSS 面单已归档。
        label_oss_id = _upload_shipping_label(client)
        _post(client, "tracking", "/oms/package/fillTrackingNo", {
            "id": pkg["id"],
            "trackingNo": ctx["external_no"],
            "shippingLabelOssId": label_oss_id,
        })


def _plan_ids(ctx: dict) -> list[int]:
    out_nos = [pkg["out_no"] for pkg in ctx["packages"] if pkg.get("out_no")]
    if not out_nos:
        return []
    rows = fetch_all(
        "hexin_wms",
        "select id from wms_picking_plan where outbound_order_no = any(%s) and del_flag='0'",
        (out_nos,),
    )
    return [row[0] for row in rows]


def batch_ship(client: HexinClient, ctx: dict) -> None:
    plan_ids = _plan_ids(ctx)
    if not plan_ids:
        raise ChainError("ship", "未找到拣货计划")
    _post(client, "ship", "/wms/pickingPlan/delivery/batchShip", {"planIds": plan_ids})
    ctx["plan_ids"] = plan_ids


def assert_sent(ctx: dict) -> None:
    out_nos = [pkg["out_no"] for pkg in ctx["packages"] if pkg.get("out_no")]
    rows = fetch_all(
        "hexin_wms",
        "select out_no, out_status from wms_order_out where out_no = any(%s) and del_flag='0'",
        (out_nos,),
    )
    bad = [f"{no}={status}" for no, status in rows if status != "SEND"]
    if not rows or bad:
        raise ChainError("ship", f"出库单未到已发货: {bad or '无出库单'}")


def assert_wait_pick(ctx: dict) -> None:
    out_nos = [pkg["out_no"] for pkg in ctx["packages"] if pkg.get("out_no")]
    rows = fetch_all(
        "hexin_wms",
        "select out_no, out_status from wms_order_out where out_no = any(%s) and del_flag='0'",
        (out_nos,),
    )
    bad = [f"{no}={status}" for no, status in rows if status != "WAIT_PICK"]
    if not rows or bad:
        raise ChainError("transfer", f"出库单未到待拣货: {bad or '无出库单'}")


def assert_wait_send(ctx: dict) -> None:
    out_nos = [pkg["out_no"] for pkg in ctx["packages"] if pkg.get("out_no")]
    rows = fetch_all(
        "hexin_wms",
        "select out_no, out_status from wms_order_out where out_no = any(%s) and del_flag='0'",
        (out_nos,),
    )
    bad = [f"{no}={status}" for no, status in rows if status != "WAIT_SEND"]
    if not rows or bad:
        raise ChainError("check", f"出库单未到待发货: {bad or '无出库单'}")


def run(ctx, resp=None) -> dict:
    _apply_env(ctx)
    client = HexinClient()
    external_no = ctx["external_no"]
    stop_at = (ctx.get("stop_at") or "").upper()

    def stage(name: str) -> None:
        ctx["stage"] = name

    stage("创建订单")
    ctx.update(create_order(client, external_no))
    stage("提交审批")
    approve_order(client, ctx)
    stage("等待包裹")
    ctx["packages"] = wait_or_generate_packages(client, ctx)
    stage("选择物流方式")
    select_logistics(client, ctx)
    stage("转仓")
    transfer(client, ctx)
    if stop_at in ("WAIT_PICK", "待拣货"):
        assert_wait_pick(ctx)
        stage("完成")
        return {"order_no": ctx.get("order_no"), "out_nos": [p["out_no"] for p in ctx["packages"]]}
    stage("绑定拣货员并打印")
    bind_and_print(client, ctx)
    stage("完成拣货")
    complete_pick(client, ctx)
    stage("核单称重")
    scan_and_check(client, ctx)
    if stop_at in ("WAIT_SEND", "待发货"):
        assert_wait_send(ctx)
        stage("完成")
        return {"order_no": ctx.get("order_no"), "out_nos": [p["out_no"] for p in ctx["packages"]]}
    stage("生成提货单")
    generate_delivery(client, ctx)
    stage("上传附件")
    upload(client, ctx)
    if stop_at == "UPLOADED":
        stage("完成")
        return {"order_no": ctx.get("order_no"), "out_nos": [p["out_no"] for p in ctx["packages"]]}
    stage("转已发货")
    batch_ship(client, ctx)
    assert_sent(ctx)
    stage("完成")
    return {"order_no": ctx.get("order_no"), "out_nos": [p["out_no"] for p in ctx["packages"]]}
