"""验证补拣分支数据准备：B2D 单双件订单 → 转仓 → 拣货 → 通知质检。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain  # noqa: E402
import package_qc_factory as factory  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import execute, fetch_all  # noqa: E402

WAREHOUSE_ID = 565


def b2d_logistics(client: HexinClient, package_id: int) -> dict:
    row = fetch_all(
        "hexin_oms",
        "select warehouse_id, customs_mode, platform_id, country_code, store_id, revenue_company_id "
        "from oms_package where id=%s", (package_id,))[0]
    warehouse_id, customs, platform_id, country, store_id, company_id = row
    attrs = fetch_all(
        "hexin_oms",
        "select distinct sys_sku_logistics_attr from oms_package_sku where package_id=%s",
        (package_id,))
    attr_text = ",".join(sorted({a.strip() for (a,) in attrs if a and a.strip()}))
    from hexin_client import BASE_URL
    resp = client.session.get(
        f"{BASE_URL}/masterdata/logisticsType/match",
        params={
            "warehouseId": str(warehouse_id), "customsClearanceModel": customs,
            "sysSkuLogisticsAttrs": attr_text, "platformId": str(platform_id),
            "countryCode": country, "storeId": str(store_id),
            "revenueCompanyId": str(company_id), "pageNum": 1, "pageSize": 200,
        }, headers=client._headers(), timeout=60)
    rows = resp.json().get("rows") or []
    for item in rows:
        if str(item.get("isB2d", "")).upper() == "Y":
            return item
    raise AssertionError(f"没有 B2D 物流方式，候选 {len(rows)} 个")


def main() -> None:
    factory._apply_globals()
    client = HexinClient()
    client.login(force=True)

    rows = fetch_all(
        "hexin_oms",
        "select o.id, o.order_no, i.id, i.sys_sku, coalesce(i.pending_ship_qty, i.order_qty) q "
        "from oms_order o join oms_order_item i on i.order_id=o.id and i.del_flag='0' "
        "where o.del_flag='0' and o.order_status='wait_review' "
        "and o.fulfillment_type in ('b_to_c', 'self_ship') "
        "and o.store_code = 'SX-SHOP-US-001' "
        "and not exists (select 1 from oms_package p where p.order_id=o.id and p.del_flag='0') "
        "and coalesce(i.pending_ship_qty, i.order_qty) = 2 "
        "order by o.create_time desc limit 200")
    if not rows:
        raise AssertionError("没有数量为 2 的待审核订单")
    skus = sorted({r[3] for r in rows})
    inv = fetch_all(
        "hexin_wms",
        "select sku, qty_available from wms_inventory_summary "
        "where warehouse_id=%d and coalesce(del_flag,'0')='0' and sku = any(%%s)" % WAREHOUSE_ID,
        (skus,))
    available = {r[0]: float(r[1] or 0) for r in inv}
    chosen = next((r for r in rows if available.get(r[3], 0) >= 2), None)
    if not chosen:
        raise AssertionError("数量 2 的订单没有库存足够的 SKU")
    order_id, order_no, item_id, sku, qty = chosen
    print("订单", order_no, "SKU", sku, "可用", available[sku])

    execute("hexin_oms",
            "update oms_order set fulfillment_type='b_to_d' where id=%s and order_status='wait_review'",
            (order_id,))
    removed = client.post("/oms/order/removePolicyQueue",
                          {"ids": [str(order_id)], "source": "ORDER_LIST"})
    print("移出队列", removed.msg)
    res = client.post("/oms/order/generatePackage", {
        "orderId": order_id, "dispatchType": "manual",
        "packages": [[{"orderItemId": item_id, "planShipQty": 2}]],
        "warehouseId": WAREHOUSE_ID})
    print("生成包裹", res.code, res.msg)
    pkg = fetch_all(
        "hexin_oms",
        "select id, package_no, coalesce(shipping_method,''), coalesce(customs_mode,'') "
        "from oms_package where order_id=%s and del_flag='0' order by create_time desc limit 1",
        (order_id,))[0]
    package_id, package_no, shipping, customs = pkg
    print("包裹", package_no, "shipping", shipping, "customs", customs)
    if not customs:
        client.post("/oms/package/setCustomsMode", [package_id], params={"customsMode": "9610"})
    cand = b2d_logistics(client, package_id)
    execute("hexin_oms",
            "update oms_package set warehouse_id=%s, logistics_method=%s, logistics_type_id=%s where id=%s",
            (WAREHOUSE_ID, cand["typeName"], cand["id"], package_id))
    client.post("/oms/package/fillTrackingNo", {"id": package_id, "trackingNo": "QCREPICKDEMO01"})

    data = {"packages": [{"id": package_id, "package_no": package_no}]}
    chain.transfer(client, data)
    out_no = data["packages"][0]["out_no"]
    out = fetch_all("hexin_wms", "select id, out_type, out_status, relation_no from wms_order_out where out_no=%s", (out_no,))[0]
    print("出库", out_no, "type", out[1], "status", out[2])

    chain.bind_and_print(client, data)
    chain.complete_pick(client, data)
    out = fetch_all("hexin_wms", "select out_status from wms_order_out where out_no=%s", (out_no,))[0]
    print("拣货完成，出库状态", out[0])

    # notify 需要 outboundId
    outbound_id = fetch_all("hexin_wms", "select id from wms_order_out where out_no=%s", (out_no,))[0][0]
    resp = client.post("/oms/packageQc/notify", params={"outboundId": outbound_id})
    print("通知质检", resp.code, resp.msg, resp.data)


if __name__ == "__main__":
    main()
