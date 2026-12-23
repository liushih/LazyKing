"""T-16603 包裹质检演示：准备可转仓的 B2C 包裹，并在演示过程中补状态。

演示主链路（保存质检要求、转仓、通知质检、分配、执行、绑定、确认）都用页面点击；
本脚本只做前置与中间准备：
- 挑一张没有包裹的待审核订单 → 生成包裹、补发货仓/物流方式/跟踪号；
- 低库存用例：挑单件订单且 SKU 在目标仓可用库存只剩 1 件，拣货后可用归零，
  仓储确认会进入业务确认；
- 转仓后完成拣货，让出库进入「待核单」页签（通知质检按钮在那里）。
"""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain  # noqa: E402
import package_qc_factory as factory  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import execute, fetch_all  # noqa: E402

DEMO_WAREHOUSE_ID = int(os.getenv("QC_DEMO_WAREHOUSE_ID", "565"))


def _client() -> HexinClient:
    client = HexinClient()
    client.login(force=True)
    return client


def _b2d_logistics(client: HexinClient, package_id: int) -> dict:
    """按包裹匹配一个 B2D 物流方式（isB2d=Y）。"""
    row = fetch_all(
        "hexin_oms",
        "select warehouse_id, customs_mode, platform_id, country_code, store_id, revenue_company_id "
        "from oms_package where id=%s",
        (package_id,),
    )[0]
    warehouse_id, customs, platform_id, country, store_id, company_id = row
    attrs = fetch_all(
        "hexin_oms",
        "select distinct sys_sku_logistics_attr from oms_package_sku where package_id=%s",
        (package_id,),
    )
    attr_text = ",".join(sorted({a.strip() for (a,) in attrs if a and a.strip()}))
    from hexin_client import BASE_URL
    resp = client.session.get(
        f"{BASE_URL}/masterdata/logisticsType/match",
        params={
            "warehouseId": str(warehouse_id), "customsClearanceModel": customs,
            "sysSkuLogisticsAttrs": attr_text, "platformId": str(platform_id),
            "countryCode": country, "storeId": str(store_id),
            "revenueCompanyId": str(company_id), "pageNum": 1, "pageSize": 200,
        },
        headers=client._headers(), timeout=60,
    )
    rows = resp.json().get("rows") or []
    for item in rows:
        if str(item.get("isB2d", "")).upper() == "Y":
            return item
    raise AssertionError(f"包裹 {package_id} 没有匹配到 B2D 物流方式（候选 {len(rows)} 个）")


def _ensure_package(client: HexinClient, order_id: int, order_no: str, b2d: bool = False) -> str:
    """给订单生成包裹，并补齐转仓所需的发货仓、物流方式和跟踪号。"""
    items = fetch_all(
        "hexin_oms",
        "select id, order_qty, pending_ship_qty from oms_order_item "
        "where order_id=%s and del_flag='0' and coalesce(requires_ship,'Y') <> 'N' order by id",
        (order_id,),
    )
    if not items:
        raise AssertionError(f"订单 {order_no} 没有商品行")
    lines = [{"orderItemId": row[0], "planShipQty": int(row[2] or row[1])} for row in items]

    # 订单可能挂在策略派单队列里；移出后手工生成包裹
    removed = client.post("/oms/order/removePolicyQueue",
                          {"ids": [str(order_id)], "source": "ORDER_LIST"})
    print("移出策略派单队列：%s" % removed.msg)
    res = client.post("/oms/order/generatePackage", {
        "orderId": order_id,
        "dispatchType": "manual",
        "packages": [lines],
        "warehouseId": DEMO_WAREHOUSE_ID,
    })
    if not res.ok:
        raise AssertionError(f"生成包裹失败：{res.msg or res}")

    packages = fetch_all(
        "hexin_oms",
        "select id, package_no, coalesce(customs_mode, '') from oms_package "
        "where order_id=%s and del_flag='0' order by create_time desc",
        (order_id,),
    )
    if not packages:
        raise AssertionError("生成包裹后查不到包裹")

    package_id, package_no, _ = packages[0]
    for pkg_id, _, customs in packages:
        if not customs:
            resp = client.post("/oms/package/setCustomsMode", [pkg_id],
                               params={"customsMode": "9610"})
            if not resp.ok:
                raise AssertionError(f"设置报关模式失败：{resp.msg or resp}")

    # 转仓要求发货仓、物流方式和跟踪号。dev 的 selectLogisticsMethod 走联邦白名单
    # 接口，当前报「白名单获取异常」，这里直接补字段，再补跟踪号。
    current = fetch_all(
        "hexin_oms",
        "select coalesce(warehouse_id::text, ''), coalesce(logistics_method, ''), "
        "coalesce(tracking_no, '') from oms_package where id=%s",
        (package_id,),
    )[0]
    if not current[0]:
        execute("hexin_oms", "update oms_package set warehouse_id=%s where id=%s",
                (DEMO_WAREHOUSE_ID, package_id))
    if not current[1]:
        candidate = _b2d_logistics(client, package_id) if b2d else None
        if candidate is None:
            candidates = factory._logistics_candidates(client, package_id)
            if not candidates:
                raise AssertionError(f"包裹 {package_no} 没有匹配到物流方式")
            candidate = candidates[0]
        execute("hexin_oms",
                "update oms_package set logistics_method=%s, logistics_type_id=%s where id=%s",
                (candidate["typeName"], candidate["id"], package_id))
    if not current[2]:
        resp = client.post("/oms/package/fillTrackingNo", {
            "id": package_id,
            "trackingNo": "QCDEMO" + datetime.now().strftime("%m%d%H%M%S"),
        })
        if not resp.ok:
            raise AssertionError(f"填写物流跟踪号失败：{resp.msg or resp}")

    return package_no


def _fresh_orders(limit: int = 1) -> list[tuple[int, str]]:
    return fetch_all(
        "hexin_oms",
        "select o.id, o.order_no from oms_order o where o.del_flag='0' "
        "and o.order_status='wait_review' "
        "and o.fulfillment_type in ('b_to_c', 'self_ship') "
        "and not exists (select 1 from oms_package p "
        "                where p.order_id=o.id and p.del_flag='0') "
        # 至少一行数量 >=2，保证演示里 1 件疵品不超过需检数 50%，不弹二次确认
        "and exists (select 1 from oms_order_item i "
        "            where i.order_id=o.id and i.del_flag='0' and i.pending_ship_qty >= 2) "
        "order by o.create_time desc limit %d" % limit,
    )


def prepare(ctx) -> dict:
    """挑一张没有包裹的待审核订单，生成包裹并补齐转仓所需字段。"""
    factory._apply_globals()
    client = _client()

    orders = _fresh_orders(1)
    if not orders:
        raise AssertionError("没有可用于演示的待审核订单")
    order_id, order_no = orders[0]

    package_no = _ensure_package(client, order_id, order_no)
    print("演示包裹：%s（订单 %s）" % (package_no, order_no))
    return {"package_no": package_no, "order_no": order_no}


def prepare_short_stock(ctx) -> dict:
    """低库存用例：单件订单 + 该仓可用库存只剩 1 件，拣货后仓储确认会进业务确认。"""
    factory._apply_globals()
    client = _client()

    low = fetch_all(
        "hexin_wms",
        "select sku, qty_available from wms_inventory_summary "
        "where warehouse_id=%d and coalesce(del_flag,'0')='0' "
        "and qty_available > 0 and qty_available <= 5" % DEMO_WAREHOUSE_ID,
    )
    if not low:
        raise AssertionError("该仓没有可用库存只剩 1 件的 SKU")
    skus = [row[0] for row in low]
    available = {row[0]: float(row[1] or 0) for row in low}

    rows = fetch_all(
        "hexin_oms",
        "select o.id, o.order_no, i.sys_sku, coalesce(i.pending_ship_qty, i.order_qty) q "
        "from oms_order o "
        "join oms_order_item i on i.order_id=o.id and i.del_flag='0' "
        "where o.del_flag='0' and o.order_status='wait_review' "
        "and o.fulfillment_type in ('b_to_c', 'self_ship') "
        "and not exists (select 1 from oms_package p where p.order_id=o.id and p.del_flag='0') "
        "and (select count(*) from oms_order_item x where x.order_id=o.id and x.del_flag='0')=1 "
        "and coalesce(i.requires_ship,'Y') <> 'N' "
        "and i.sys_sku = any(%s) order by o.create_time desc",
        (skus,),
    )
    # 订单量要盖住可用量，拣完可用才会是 0，仓储确认才判不够
    picked = [r for r in rows if float(r[3] or 0) >= available.get(r[2], 0)]
    if not picked:
        raise AssertionError("低库存 SKU 没有「订单量 >= 可用量」的待审核订单")
    order_id, order_no, sku, _qty = picked[0]
    print("低库存演示：SKU %s 可用 %s 件" % (sku, available[sku]))

    package_no = _ensure_package(client, order_id, order_no)
    print("演示包裹：%s（订单 %s，SKU %s）" % (package_no, order_no, sku))
    return {"package_no": package_no, "order_no": order_no, "sku": sku}


def prepare_b2d_repick(ctx) -> dict:
    """补拣用例：SHOP 店铺双件订单改成 B2D，库存充足，仓储确认后自动生成补拣单。

    B2D 出库在仓储确认库存够时自动按只发合格品处理，并生成合格品补拣单；
    B2C 不补拣，所以必须走 B2D。
    """
    factory._apply_globals()
    client = _client()

    rows = fetch_all(
        "hexin_oms",
        "select o.id, o.order_no, i.id, i.sys_sku, coalesce(i.pending_ship_qty, i.order_qty) q "
        "from oms_order o join oms_order_item i on i.order_id=o.id and i.del_flag='0' "
        "where o.del_flag='0' and o.order_status='wait_review' "
        "and o.fulfillment_type in ('b_to_c', 'self_ship') "
        "and o.store_code = 'SX-SHOP-US-001' "
        "and not exists (select 1 from oms_package p where p.order_id=o.id and p.del_flag='0') "
        "and coalesce(i.requires_ship,'Y') <> 'N' "
        "and coalesce(i.pending_ship_qty, i.order_qty) = 2 "
        "order by o.create_time desc limit 200",
    )
    if not rows:
        raise AssertionError("没有数量为 2 的 SHOP 待审核订单")
    skus = sorted({row[3] for row in rows})
    inventory = fetch_all(
        "hexin_wms",
        "select sku, qty_available from wms_inventory_summary "
        "where warehouse_id=%d and coalesce(del_flag,'0')='0' and sku = any(%%s)" % DEMO_WAREHOUSE_ID,
        (skus,),
    )
    available = {row[0]: float(row[1] or 0) for row in inventory}

    chosen = None
    for order_id, order_no, item_id, sku, qty in rows:
        if available.get(sku, 0) >= 2:
            chosen = (order_id, order_no, sku)
            break
    if not chosen:
        raise AssertionError("数量 2 的订单没有库存足够的 SKU")
    order_id, order_no, sku = chosen
    print("补拣演示：SKU %s 可用 %s 件，发货 2 件" % (sku, available[sku]))

    execute("hexin_oms",
            "update oms_order set fulfillment_type='b_to_d' "
            "where id=%s and order_status='wait_review'",
            (order_id,))
    package_no = _ensure_package(client, order_id, order_no, b2d=True)
    print("演示包裹：%s（订单 %s，SKU %s）" % (package_no, order_no, sku))
    return {"package_no": package_no, "order_no": order_no, "sku": sku}


def prepare_b2d_short(ctx) -> dict:
    """库存不够用例：单件订单改成 B2D，该仓可用库存只剩 1 件，拣货后仓储确认会进业务确认。"""
    factory._apply_globals()
    client = _client()

    low = fetch_all(
        "hexin_wms",
        "select sku, qty_available from wms_inventory_summary "
        "where warehouse_id=%d and coalesce(del_flag,'0')='0' "
        "and qty_available > 0 and qty_available <= 5" % DEMO_WAREHOUSE_ID,
    )
    if not low:
        raise AssertionError("该仓没有可用库存只剩 1 件的 SKU")
    skus = [row[0] for row in low]
    available = {row[0]: float(row[1] or 0) for row in low}

    rows = fetch_all(
        "hexin_oms",
        "select o.id, o.order_no, i.sys_sku, coalesce(i.pending_ship_qty, i.order_qty) q "
        "from oms_order o "
        "join oms_order_item i on i.order_id=o.id and i.del_flag='0' "
        "where o.del_flag='0' and o.order_status='wait_review' "
        "and o.fulfillment_type in ('b_to_c', 'self_ship') "
        "and not exists (select 1 from oms_package p where p.order_id=o.id and p.del_flag='0') "
        "and (select count(*) from oms_order_item x where x.order_id=o.id and x.del_flag='0')=1 "
        "and coalesce(i.requires_ship,'Y') <> 'N' "
        "and i.sys_sku = any(%s) order by o.create_time desc",
        (skus,),
    )
    # 订单量要盖住可用量，拣完可用才会是 0，仓储确认才判不够
    picked = [r for r in rows if float(r[3] or 0) >= available.get(r[2], 0)]
    if not picked:
        raise AssertionError("低库存 SKU 没有「订单量 >= 可用量」的待审核订单")
    order_id, order_no, sku, _qty = picked[0]
    print("低库存 B2D 演示：SKU %s 可用 %s 件" % (sku, available[sku]))

    execute("hexin_oms",
            "update oms_order set fulfillment_type='b_to_d' "
            "where id=%s and order_status='wait_review'",
            (order_id,))
    package_no = _ensure_package(client, order_id, order_no, b2d=True)
    print("演示包裹：%s（订单 %s，SKU %s）" % (package_no, order_no, sku))
    return {"package_no": package_no, "order_no": order_no, "sku": sku}


def assert_wait_biz_confirm(ctx) -> dict:
    """仓储确认库存不够后，质检单应停在业务确认。"""
    qc_no = str(ctx.vars["qc_no"])
    rows = fetch_all(
        "hexin_oms",
        "select status, defective_qty from oms_qc_inspection where qc_order_no=%s",
        (qc_no,),
    )
    if not rows:
        raise AssertionError(f"质检单不存在：{qc_no}")
    status = rows[0][0]
    print("质检单状态：%s" % status)
    if status != "pkg_biz_confirm":
        raise AssertionError(f"库存不够时质检单应停在业务确认，实际 {status}")
    return {"qc_status": status}


def assert_biz_confirm_done(ctx) -> dict:
    """业务确认后质检单应完成，且出库不再是待核单。"""
    qc_no = str(ctx.vars["qc_no"])
    rows = fetch_all(
        "hexin_oms",
        "select status, biz_confirm from oms_qc_inspection where qc_order_no=%s",
        (qc_no,),
    )
    if not rows:
        raise AssertionError(f"质检单不存在：{qc_no}")
    status, biz_confirm = rows[0]
    print("业务确认后：状态=%s 结果=%s" % (status, biz_confirm))
    if status != "pkg_completed":
        raise AssertionError(f"业务确认后质检单应完成，实际 {status}")
    out_rows = fetch_all(
        "hexin_wms",
        "select out_no, out_status from wms_order_out where relation_no=%s",
        (str(ctx.vars["package_no"]),),
    )
    if out_rows:
        print("出库单：%s 状态=%s" % (out_rows[0][0], out_rows[0][1]))
    return {"qc_status": status, "biz_confirm": biz_confirm}


def _qc_and_outbound(ctx):
    qc_no = str(ctx.vars["qc_no"])
    qc = fetch_all("hexin_oms",
                   "select status, biz_confirm, related_purchase_dispute_no "
                   "from oms_qc_inspection where qc_order_no=%s", (qc_no,))
    if not qc:
        raise AssertionError(f"质检单不存在：{qc_no}")
    out = fetch_all("hexin_wms",
                    "select out_no, out_status from wms_order_out where relation_no=%s",
                    (str(ctx.vars["package_no"]),))
    repick = fetch_all("hexin_wms",
                       "select count(*) from wms_picking_order where biz_order_no=%s",
                       (qc_no + ":pkg-repick",))
    return qc[0], (out[0] if out else (None, None)), (repick[0][0] if repick else 0)


def assert_ship_all_done(ctx) -> dict:
    """全部发货：不调拨、不争议、不补拣，出库按原单继续。"""
    qc, out, repick = _qc_and_outbound(ctx)
    status, biz_confirm, dispute_no = qc
    print("全部发货后：质检单=%s 结果=%s 争议=%s 出库=%s 补拣单数=%s"
          % (status, biz_confirm, dispute_no, out[1], repick))
    if status != "pkg_completed":
        raise AssertionError(f"质检单应完成，实际 {status}")
    if biz_confirm != "ship_all":
        raise AssertionError(f"业务确认结果应为 ship_all，实际 {biz_confirm}")
    if dispute_no:
        raise AssertionError(f"全部发货不应生成采购争议，实际 {dispute_no}")
    if repick:
        raise AssertionError("全部发货不应生成补拣单")
    if out[1] != "WAIT_CHECK":
        raise AssertionError(f"全部发货后出库应仍在核单装箱，实际 {out[1]}")
    return {"qc_status": status, "biz_confirm": biz_confirm}


def assert_ship_none_done(ctx) -> dict:
    """全部不发：调拨疵品并出生争议，不补拣，出库不再发货。"""
    qc, out, repick = _qc_and_outbound(ctx)
    status, biz_confirm, dispute_no = qc
    confirm = fetch_all("hexin_wms",
                        "select transfer_demand_no, purchase_dispute_no "
                        "from wms_defect_in_out_confirm where qc_no=%s and coalesce(del_flag,'0')='0'",
                        (str(ctx.vars["qc_no"]),))
    demand_no = confirm[0][0] if confirm else None
    confirm_dispute = confirm[0][1] if confirm else None
    print("全部不发后：质检单=%s 结果=%s 调拨需求=%s 争议=%s 出库=%s 补拣单数=%s"
          % (status, biz_confirm, demand_no, confirm_dispute, out[1], repick))
    if status != "pkg_completed":
        raise AssertionError(f"质检单应完成，实际 {status}")
    if biz_confirm != "ship_none":
        raise AssertionError(f"业务确认结果应为 ship_none，实际 {biz_confirm}")
    if not demand_no:
        raise AssertionError("全部不发应生成疵品调拨需求")
    if not confirm_dispute:
        raise AssertionError("全部不发应生成采购争议")
    if repick:
        raise AssertionError("全部不发不应生成补拣单")
    if out[1] != "CANCELLED":
        raise AssertionError(f"全部不发后出库应关闭，实际 {out[1]}")
    return {"qc_status": status, "biz_confirm": biz_confirm}


def create_b2d_low_stock(ctx) -> dict:
    """现场建一张低库存 B2D 单：订单量=该仓可用量，拣完后可用为 0，仓储确认会进业务确认。"""
    import uuid as _uuid

    factory._apply_globals()
    client = _client()

    rows = fetch_all(
        "hexin_wms",
        "select sku, qty_available from wms_inventory_summary "
        "where warehouse_id=%d and coalesce(del_flag,'0')='0' "
        "and qty_available > 0 and qty_available < 2 and sku is not null" % DEMO_WAREHOUSE_ID,
    )
    if not rows:
        raise AssertionError("该仓没有可用库存只剩 1 件的 SKU")
    sku, qty = rows[0][0], int(float(rows[0][1]))

    sku_rows = fetch_all("hexin_masterdata",
                         "select id from md_sku where sku=%s limit 1", (sku,))
    if not sku_rows:
        raise AssertionError(f"md_sku 里找不到 {sku}")
    sku_id = sku_rows[0][0]

    draft = str(_uuid.uuid4())
    client.post("/oms/manualOrder/item-stage/items", [{
        "sysSkuId": sku_id, "sysSku": sku, "sysSkuName": sku,
        "orderQty": qty, "unitPriceExclTax": 10, "unitWeight": 0.2,
    }], params={"clientDraftId": draft})
    summary = client.get("/oms/manualOrder/item-stage/summary", {"clientDraftId": draft})
    stage_token = (summary.data or {}).get("stageToken")
    if not stage_token:
        raise AssertionError("建单未拿到 stageToken")

    external_no = "QC-SHORT-" + draft[:8]
    client.post("/oms/manualOrder", {
        "basicInfo": {
            "manualOrderSource": "customer_order", "platformId": chain.PLATFORM_ID,
            "storeCode": chain.STORE_CODE, "storeId": chain.STORE_ID,
            "externalOrderNo": external_no, "platformCurrency": "USD",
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

    # 建单是后台任务，按单号查不到，按 SKU 找最近 10 分钟内新建且待审核的单
    order_id = order_no = None
    for _ in range(40):
        time.sleep(2)
        found = fetch_all(
            "hexin_oms",
            "select o.id, o.order_no, o.order_status from oms_order o "
            "join oms_order_item i on i.order_id=o.id and i.del_flag='0' "
            "where o.del_flag='0' and i.sys_sku=%s "
            "and o.create_time > now() - interval '10 minutes' "
            "order by o.create_time desc limit 1",
            (sku,))
        if found and found[0][2] == "wait_approval":
            order_id, order_no = found[0][0], found[0][1]
            break
    if order_id is None:
        raise AssertionError("建单 80 秒内未落库到待审核")

    chain.approve_order(client, {"order_id": order_id})
    print("低库存 B2D 新建单：%s SKU %s 可用 %s 件" % (order_no, sku, qty))

    package_no = _ensure_package(client, order_id, order_no, b2d=True)
    print("演示包裹：%s（订单 %s，SKU %s）" % (package_no, order_no, sku))
    return {"package_no": package_no, "order_no": order_no, "sku": sku}


def ensure_need_qc(ctx) -> None:
    """质检要求弹窗里把「是否质检」选成是；已保存过要求时单选是禁用且已选中的。"""
    radio = ctx.page.locator(".package-qc-requirement-dialog .el-radio").first
    if radio.is_enabled():
        radio.click()


def read_outbound(ctx) -> dict:
    """转仓后按包裹号查出库单号；转仓落库可能是异步的，最多等 30 秒。"""
    package_no = str(ctx.vars["package_no"])
    rows = []
    for _ in range(20):
        rows = fetch_all(
            "hexin_oms",
            "select d.related_id, d.related_no from oms_package_related_doc d "
            "join oms_package p on p.id = d.package_id "
            "where p.package_no = %s and d.related_source = 'outbound' "
            "order by d.related_id desc limit 1",
            (package_no,),
        )
        if rows:
            break
        time.sleep(1.5)
    if not rows:
        raise AssertionError(f"包裹 {package_no} 转仓后没有关联出库单")
    return {"outbound_id": rows[0][0], "outbound_no": rows[0][1]}


def complete_picking(ctx) -> None:
    """绑定拣货员、打印拣货单并完成拣货，让出库进入待核单。"""
    client = _client()
    package_no = str(ctx.vars["package_no"])
    out_no = str(ctx.vars["outbound_no"])
    data = {"packages": [{"id": 0, "package_no": package_no, "out_no": out_no}]}
    chain.bind_and_print(client, data)
    chain.complete_pick(client, data)


def read_qc(ctx) -> dict:
    """通知质检后按出库单号查生成的质检单。"""
    outbound_no = str(ctx.vars["outbound_no"])
    rows = fetch_all(
        "hexin_oms",
        "select i.qc_order_no, i.status, i.qc_execution, i.sample_rate, i.qc_remark "
        "from oms_qc_inspection i "
        "join oms_package_qc_package m on m.inspection_id = i.id "
        "where m.outbound_no = %s and i.qc_type = 'package_qc' and i.del_flag = '0' "
        "order by i.create_time desc limit 1",
        (outbound_no,),
    )
    if not rows:
        raise AssertionError(f"出库 {outbound_no} 通知质检后没有生成质检单")
    qc_no, status, execution, rate, remark = rows[0]
    print("建单：%s 状态=%s 抽检/全检=%s 比例=%s 备注=%s"
          % (qc_no, status, execution, rate, remark))
    return {"qc_no": qc_no, "qc_status": status}

def read_cpjc(ctx) -> dict:
    """绑定后按质检单号查生成的疵品进出确认。"""
    qc_no = str(ctx.vars["qc_no"])
    rows = fetch_all(
        "hexin_wms",
        "select confirm_no, execute_status, relation_no, transfer_out_warehouse_id "
        "from wms_defect_in_out_confirm where qc_no=%s and coalesce(del_flag,'0')='0' "
        "order by create_time desc limit 1",
        (qc_no,),
    )
    if not rows:
        raise AssertionError(f"质检单 {qc_no} 绑定后没有生成疵品进出确认")
    print("疵品进出确认：%s 状态=%s 出库单=%s" % (rows[0][0], rows[0][1], rows[0][2]))
    return {"confirm_no": rows[0][0], "confirm_status": rows[0][1]}


def read_repick_picking(ctx) -> dict:
    """仓储确认后按质检单号找自动生成的补拣拣货单。"""
    qc_no = str(ctx.vars["qc_no"])
    request_no = qc_no + ":pkg-repick"
    rows = fetch_all(
        "hexin_wms",
        "select picking_order_no, picking_status, coalesce(total_qty, 0) "
        "from wms_picking_order where biz_order_no=%s and coalesce(del_flag,'0')='0' "
        "order by create_time desc limit 1",
        (request_no,),
    )
    if not rows:
        raise AssertionError(f"质检单 {qc_no} 没有生成补拣拣货单")
    print("补拣拣货单：%s 状态=%s 数量=%s" % (rows[0][0], rows[0][1], rows[0][2]))
    return {"repick_picking_no": rows[0][0], "repick_status": rows[0][1], "repick_qty": rows[0][2]}


def complete_repick_picking(ctx) -> None:
    """完成补拣拣货，WMS 会回调 OMS 自动再建一张质检单。"""
    client = _client()
    picking_no = str(ctx.vars.get("repick_picking_no") or "")
    if not picking_no:
        raise AssertionError("没有补拣拣货单号")
    chain.complete_pick(client, {"picking_order_nos": [picking_no]})


def read_repick_qc(ctx) -> dict:
    """补拣拣货完成后查自动新建的质检单。"""
    outbound_no = str(ctx.vars["outbound_no"])
    origin = str(ctx.vars["qc_no"])
    for _ in range(20):
        rows = fetch_all(
            "hexin_oms",
            "select i.qc_order_no, i.status, coalesce(i.related_picking_order_no, '') "
            "from oms_qc_inspection i "
            "join oms_package_qc_package m on m.inspection_id = i.id "
            "where m.outbound_no = %s and i.qc_type = 'package_qc' and i.del_flag = '0' "
            "order by i.create_time desc limit 2",
            (outbound_no,),
        )
        for row in rows:
            if row[0] != origin:
                print("补拣自动建单：%s 状态=%s 拣货键=%s" % (row[0], row[1], row[2]))
                return {"repick_qc_no": row[0], "repick_qc_status": row[1]}
        time.sleep(1.5)
    raise AssertionError(f"补拣拣货完成后没有自动建新质检单（原单 {origin}）")
