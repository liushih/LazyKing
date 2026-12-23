"""造一张低库存 B2D 待审订单：订单量等于该仓可用量，拣完可用为 0。

用于包裹质检「库存不够 → 业务确认」场景。订单停在 wait_review，不生成包裹。
"""

from __future__ import annotations

import sys
import time
import uuid
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

import chain  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import execute, fetch_all  # noqa: E402

WAREHOUSE_ID = 565
MAX_AVAILABLE = 5


def _pick_candidate():
    """挑一个可售（有历史订单）且可用量很小的 SKU，并带上它所属店铺。

    优先 SHOP 店铺：TTS/AMZ 等店铺的新单会被自动审核并生成包裹，留不住待审状态。
    """
    rows = fetch_all(
        "hexin_wms",
        "select sku, qty_available from wms_inventory_summary "
        "where warehouse_id=%d and coalesce(del_flag,'0')='0' "
        "and qty_available > 1 and qty_available <= %d and sku is not null" % (WAREHOUSE_ID, MAX_AVAILABLE),
    )
    if not rows:
        raise AssertionError("该仓没有可用量很小且大于 1 的 SKU")
    avail = {r[0]: int(float(r[1])) for r in rows}
    orders = fetch_all(
        "hexin_oms",
        "select o.store_code, o.platform_id, o.store_id, i.sys_sku "
        "from oms_order o join oms_order_item i on i.order_id=o.id and i.del_flag='0' "
        "where o.del_flag='0' and i.sys_sku = any(%s) "
        "order by (case when o.store_code like '%%SHOP%%' then 0 else 1 end), o.create_time desc limit 1",
        (list(avail.keys()),),
    )
    if not orders:
        raise AssertionError("低库存 SKU 没有可用于复制店铺的历史订单")
    store_code, platform_id, store_id, sku = orders[0]
    return sku, avail[sku], store_code, platform_id, store_id


def _wait_order(sku: str, store_code: str, started: float):
    """建单是后台任务，按 SKU + 店铺轮询最新一张，等到可审批。"""
    while time.time() - started < 120:
        time.sleep(2)
        found = fetch_all(
            "hexin_oms",
            "select o.id, o.order_no, o.order_status from oms_order o "
            "join oms_order_item i on i.order_id=o.id and i.del_flag='0' "
            "where o.del_flag='0' and i.sys_sku=%s and o.store_code=%s "
            "and o.create_time > now() - interval '10 minutes' "
            "order by o.create_time desc limit 1",
            (sku, store_code),
        )
        if found and found[0][2] in ("pending_submit_approval", "wait_approval", "wait_review"):
            return found[0]
    return None


def run(ctx, resp=None) -> dict:
    client = HexinClient()
    external_no = ctx["external_no"]

    sku, qty, store_code, platform_id, store_id = _pick_candidate()
    print("低库存 B2D：SKU %s 可用 %s 件，店铺 %s" % (sku, qty, store_code))

    sku_rows = fetch_all("hexin_masterdata", "select id from md_sku where sku=%s limit 1", (sku,))
    if not sku_rows:
        raise AssertionError(f"md_sku 找不到 {sku}")
    sku_id = sku_rows[0][0]

    draft = str(uuid.uuid4())
    started = time.time()
    appended = client.post("/oms/manualOrder/item-stage/items", [{
        "sysSkuId": sku_id, "sysSku": sku, "sysSkuName": sku,
        "orderQty": qty, "unitPriceExclTax": 10, "unitWeight": 0.2,
    }], params={"clientDraftId": draft})
    rows = (appended.data or {}).get("rows") or []
    if not rows:
        raise AssertionError("追加商品明细失败")
    # 追加接口不带税率，必须用改行接口补上，否则建单任务会以「商品税率不能为空」失败
    row_id = rows[0].get("clientRowId")
    client.put("/oms/manualOrder/item-stage/items/%s?clientDraftId=%s" % (row_id, draft), {
        "orderQty": qty, "unitPriceExclTax": 10, "productTaxRate": 0,
    })

    summary = client.get("/oms/manualOrder/item-stage/summary", {"clientDraftId": draft})
    stage_token = (summary.data or {}).get("stageToken")
    if not stage_token:
        raise AssertionError("建单未拿到 stageToken")

    client.post("/oms/manualOrder", {
        "basicInfo": {
            "manualOrderSource": "customer_order", "platformId": platform_id,
            "storeCode": store_code, "storeId": store_id,
            "externalOrderNo": external_no, "platformCurrency": "USD",
            # TTS 平台手工单必须带订单渠道，非 TTS 不校验
            "platformChannel": "TTS",
            "orderSalesman": "admin", "orderRemark": "package qc low stock",
        },
        "customerInfo": {
            "receiverName": "QC Buyer", "buyerName": "QC Buyer",
            "receiverPhone": "13800138000", "receiverEmail": "qc@example.com",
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
        "clientDraftId": draft,
        "stageToken": stage_token,
    })

    found = _wait_order(sku, store_code, started)
    if not found:
        raise AssertionError("建单 120 秒内未进入可审批状态")
    order_id, order_no, status = found
    print("订单落库：%s 状态=%s" % (order_no, status))

    if status in ("pending_submit_approval", "wait_approval"):
        chain.approve_order(client, {"order_id": order_id})

    for _ in range(20):
        rows = fetch_all("hexin_oms",
                         "select order_status from oms_order where id=%s", (order_id,))
        if rows and rows[0][0] == "wait_review":
            break
        time.sleep(1.5)
    else:
        raise AssertionError("订单 30 秒内未进入待审核")

    pkgs = fetch_all("hexin_oms",
                     "select count(*) from oms_package where order_id=%s and del_flag='0'", (order_id,))
    if pkgs and int(pkgs[0][0]) != 0:
        raise AssertionError("低库存用例不应提前生成包裹")

    ctx.update({"order_id": order_id, "order_no": order_no, "sku": sku, "qty": qty})
    print("可用低库存订单：%s（SKU %s，数量 %s）" % (order_no, sku, qty))
    return ctx
