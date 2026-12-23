"""B2D 出库链路（手工单），可停在待拣货。

复用 chain.py 的 B2D 物流、转仓与审批能力；建单补税率字段，
与 chain_b2c 一样适配适配层环境（base_url / db_prefix / SKU / 仓）。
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
    fetch_all,
    fill_tracking,
    transfer,
)


def _package_rows(order_id: int) -> list:
    return fetch_all(
        "hexin_oms",
        "select id, package_no, customs_mode from oms_package "
        "where order_id=%s and del_flag='0'",
        (order_id,),
    )


# B2D 转仓要求包裹报关非空参与物流匹配；0110 对应 B2D-ALI 店铺常用报关
CUSTOMS_MODE = "0110"


def _ready_packages(client: _hexin_client.HexinClient, rows: list) -> list[dict]:
    for package_id, _, customs in rows:
        if not customs:
            _post(client, "package", "/oms/package/setCustomsMode", [package_id],
                  params={"customsMode": CUSTOMS_MODE})
    return [{"id": r[0], "package_no": r[1]} for r in rows]


def wait_or_generate_packages(client: _hexin_client.HexinClient, ctx: dict,
                              timeout: int = 25) -> list[dict]:
    """策略引擎未建包时显式生成，并补齐转仓所需的报关模式。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        rows = _package_rows(ctx["order_id"])
        if rows:
            return _ready_packages(client, rows)
        time.sleep(2)
    items = fetch_all(
        "hexin_oms",
        "select id, order_qty, pending_ship_qty from oms_order_item "
        "where order_id=%s and del_flag='0'",
        (ctx["order_id"],),
    )
    pkgs = [[{"orderItemId": r[0], "planShipQty": int(r[2] or r[1])}] for r in items]
    gen_body = {"orderId": ctx["order_id"], "packages": pkgs,
                "warehouseId": _chain_mod.WAREHOUSE_ID}
    res = client.post("/oms/order/generatePackage", gen_body)
    if not res.ok and "策略派单队列" in (res.msg or ""):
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
            return _ready_packages(client, rows)
        time.sleep(1)
    raise ChainError("package", "包裹未生成")


def _match_b2d_logistics(client: _hexin_client.HexinClient, package_id: int) -> dict:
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
        "warehouseId": str(warehouse_id), "customsClearanceModel": customs or "",
        "sysSkuLogisticsAttrs": attrs, "platformId": str(platform_id),
        "countryCode": country, "storeId": str(store_id),
        "revenueCompanyId": str(company_id), "pageNum": 1, "pageSize": 200,
    }
    resp = client.session.get(
        f"{_hexin_client.BASE_URL}/masterdata/logisticsType/match",
        params=params, headers=client._headers(), timeout=60,
    )
    rows = (resp.json() or {}).get("rows") or []
    b2d = [r for r in rows if str(r.get("isB2d", "")).upper() == "Y"]
    if not b2d:
        raise ChainError("logistics", f"匹配 {len(rows)} 个物流方式，无 B2D")
    return b2d[0]


def select_logistics(client: _hexin_client.HexinClient, ctx: dict) -> None:
    for pkg in ctx["packages"]:
        target = _match_b2d_logistics(client, pkg["id"])
        _post(client, "logistics", "/oms/package/selectLogisticsMethod", {
            "id": pkg["id"],
            "logisticsTypeId": target["id"],
            "logisticsMethod": target["typeName"],
            "fetchTrackingNo": False,
        })
        pkg["logistics_type_id"], pkg["customs_model"] = target["id"], target.get("customsClearanceModel") or ""
        customs_mode = fetch_all(
            "hexin_oms", "select customs_mode from oms_package where id=%s", (pkg["id"],),
        )[0][0]
        if not customs_mode and pkg["customs_model"]:
            # 包裹报关为空而物流方式有报关值时，转仓校验会判不一致
            mode = pkg["customs_model"].split(",")[0].strip()
            _post(client, "package", "/oms/package/setCustomsMode", [pkg["id"]],
                  params={"customsMode": mode})


def _apply_env(ctx: dict) -> None:
    env = ctx.get("env") or {}
    base = (env.get("base_url") or "").rstrip("/")
    if base:
        for mod in (_hexin_client, _chain_mod, _probe_mod):
            if hasattr(mod, "BASE_URL"):
                mod.BASE_URL = base
    prefix = env.get("db_prefix")
    if prefix:
        os.environ["HEXIN_DB_PREFIX"] = prefix
    name = env.get("name")
    if name:
        _hexin_client.TOKEN_FILE = _hexin_client.TOKEN_DIR / f".token_{name}.json"
    overrides = (("sku_id", "SKU_ID", int), ("sku", "SKU", str),
                 ("sku_name", "SKU_NAME", str), ("warehouse_id", "WAREHOUSE_ID", int))
    for key, gname, conv in overrides:
        if env.get(key) not in (None, ""):
            setattr(_chain_mod, gname, conv(env[key]))


def create_order(client: _hexin_client.HexinClient, external_no: str) -> dict:
    draft_id = str(uuid.uuid4())
    item = {
        "sysSkuId": _chain_mod.SKU_ID, "sysSku": _chain_mod.SKU,
        "sysSkuName": _chain_mod.SKU_NAME,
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
            "manualOrderSource": "customer_order",
            "platformId": _chain_mod.PLATFORM_ID,
            "storeCode": _chain_mod.STORE_CODE, "storeId": _chain_mod.STORE_ID,
            "externalOrderNo": external_no, "platformCurrency": "USD",
            "orderSalesman": "admin", "orderRemark": "b2d data",
        },
        "customerInfo": {
            "receiverName": "B2D Buyer", "buyerName": "B2D Buyer",
            "receiverPhone": "13800138000", "receiverEmail": "b2d@example.com",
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


def assert_wait_pick(ctx: dict) -> None:
    out_nos = [pkg.get("out_no") for pkg in ctx["packages"] if pkg.get("out_no")]
    rows = fetch_all(
        "hexin_wms",
        "select out_no, out_status from wms_order_out where out_no = any(%s) and del_flag='0'",
        (out_nos,),
    )
    bad = [f"{no}={status}" for no, status in rows if status != "WAIT_PICK"]
    if not rows or bad:
        raise ChainError("transfer", f"出库单未到待拣货: {bad or '无出库单'}")


def run(ctx, resp=None) -> dict:
    _apply_env(ctx)
    client = _hexin_client.HexinClient()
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
    stage("填写跟踪号")
    fill_tracking(client, ctx)
    stage("转仓")
    transfer(client, ctx)
    if stop_at in ("WAIT_PICK", "待拣货"):
        assert_wait_pick(ctx)
        stage("完成")
        return {"order_no": ctx.get("order_no"),
                "out_nos": [p.get("out_no") for p in ctx["packages"]]}
    stage("完成")
    return {"order_no": ctx.get("order_no"),
            "out_nos": [p.get("out_no") for p in ctx["packages"]]}
