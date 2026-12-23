"""T-18162 test 环境造数：B2D 订单 + 订单来源纯委外加工计划，加工完成并转 B2D 出库到待拣货。

用法：
  set HEXIN_DB_PREFIX=TEST
  python t18162_prepare.py --qty 5
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

from _project_paths import workspace_scripts_dir  # noqa: E402

import chain as chain_mod  # noqa: E402
import chain_b2d  # noqa: E402
import hexin_client as hc  # noqa: E402
from probe_step import PROBE_PNG, fetch_all  # noqa: E402

TEST_API = "http://192.168.66.12/test-api"
WAREHOUSE_ID = 565
FACTORY_ID = 913246050100363342
TYPE_ID = 913246683306070027
SKU_ID = 427426
SKU = "WSWb61008-BK01s-PLS-2"
SKU_NAME = "绑带长款罩裙"
PLATFORM_ID = 30
STORE_ID = 19371
STORE_CODE = "SX-TTS-US-001"
USER_ID = 1


def _check(res, stage):
    if not res.ok:
        raise RuntimeError(f"[{stage}] {res.msg} raw={str(res.raw)[:300]}")
    return res.data


def _wait(fn, timeout=60, interval=2, desc="等待"):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    raise RuntimeError(f"{desc} 超时")


def upload_fixture(c: hc.HexinClient) -> int:
    pdf = (
        b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]>>endobj\n"
        b"trailer<</Root 1 0 R>>\n%%EOF\n"
    )
    res = c.post_multipart("/resource/oss/upload", files={"file": ("T-18162-test.pdf", pdf, "application/pdf")})
    if not res.ok:
        raise RuntimeError(f"[上传附件] {res.msg}")
    return int(res.data["ossId"])


def create_manual_b2d_order(client: hc.HexinClient, external_no: str, qty: int) -> dict:
    """B2D 手工单：TTS 平台必填 platformChannel，沿用 chain_b2d 的商品暂存流程。"""
    draft_id = str(uuid.uuid4())
    item = {
        "sysSkuId": SKU_ID, "sysSku": SKU, "sysSkuName": SKU_NAME,
        "orderQty": qty, "unitPriceExclTax": 10, "unitWeight": 0.2,
    }
    res = client.post("/oms/manualOrder/item-stage/items", [item], params={"clientDraftId": draft_id})
    if not res.ok:
        raise RuntimeError(f"[追加商品] {res.msg}")
    rows = (res.data or {}).get("rows") or []
    if not rows:
        raise RuntimeError("[追加商品] 明细为空")
    row_id = rows[0].get("clientRowId")
    res = client.put(
        f"/oms/manualOrder/item-stage/items/{row_id}?clientDraftId={draft_id}",
        {"orderQty": qty, "unitPriceExclTax": 10, "productTaxRate": 0},
    )
    if not res.ok:
        raise RuntimeError(f"[补税率] {res.msg}")
    summary = client.get("/oms/manualOrder/item-stage/summary", {"clientDraftId": draft_id})
    stage_token = (summary.data or {}).get("stageToken")
    if not stage_token:
        raise RuntimeError("[暂存汇总] 无 stageToken")
    body = {
        "basicInfo": {
            "manualOrderSource": "customer_order",
            "platformId": PLATFORM_ID,
            "platformChannel": "TTS",
            "storeCode": STORE_CODE, "storeId": STORE_ID,
            "externalOrderNo": external_no, "platformCurrency": "USD",
            "orderSalesman": "admin", "orderRemark": "T-18162 浏览器实测",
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
            "settlementMethod": "immediate_pay", "totalAmount": 10 * qty,
            "freightAmount": 0, "goodsTotalTax": 0,
            "lines": [{"lineNo": 1, "payMethod": "bank_transfer", "paidAmount": 10 * qty,
                       "payCurrency": "USD", "payRatio": 100}],
        },
        "clientDraftId": draft_id,
        "stageToken": stage_token,
    }
    res = client.post("/oms/manualOrder", body)
    if not res.ok:
        raise RuntimeError(f"[创建订单] {res.msg}")
    for _ in range(20):
        time.sleep(1.5)
        rows = fetch_all(
            "hexin_oms",
            "select id, order_no, order_status from oms_order where external_order_no=%s and del_flag='0'",
            (external_no,),
        )
        if rows:
            return {"external_no": external_no, "order_id": rows[0][0],
                    "order_no": rows[0][1], "order_status": rows[0][2]}
    raise RuntimeError("[创建订单] 30 秒内未落库")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--qty", type=int, default=5)
    args = ap.parse_args()

    hc.BASE_URL = TEST_API
    hc.TOKEN_FILE = hc.TOKEN_DIR / ".token_test.json"
    chain_mod.BASE_URL = TEST_API
    for name, value in (("SKU_ID", SKU_ID), ("SKU", SKU), ("SKU_NAME", SKU_NAME),
                        ("WAREHOUSE_ID", WAREHOUSE_ID), ("PLATFORM_ID", PLATFORM_ID),
                        ("STORE_ID", STORE_ID), ("STORE_CODE", STORE_CODE)):
        if hasattr(chain_mod, name):
            setattr(chain_mod, name, value)

    client = hc.HexinClient()
    client.login(force=True)

    external_no = f"T18162{uuid.uuid4().hex[:8].upper()}"
    ctx = create_manual_b2d_order(client, external_no, args.qty)
    print("订单:", ctx)
    _check(client.post(f"/oms/manualOrder/{ctx['order_id']}/submitApproval"), "提交审批")
    _check(client.post("/oms/manualOrder/approve", {"id": ctx["order_id"], "passFlag": True}), "审批")

    oss_id = upload_fixture(client)
    body = {
        "orderId": ctx["order_id"],
        "orderNo": ctx["order_no"],
        "mode": "OUTSOURCE",
        "warehouseId": WAREHOUSE_ID,
        "factoryId": FACTORY_ID,
        "typeIds": [TYPE_ID],
        "salesmanId": USER_ID,
        "customizerId": USER_ID,
        "customerBrandFlag": "N",
        "processRemark": "T-18162 浏览器实测",
        "qcBeforeRequired": "N",
        "qcAfterRequired": "N",
        "lines": [{"sku": SKU, "planQty": args.qty}],
        "files": [{"ossId": oss_id}],
        "requestNo": f"t18162-{uuid.uuid4().hex[:16]}",
        "submit": True,
    }
    created = _check(client.post("/oms/order/processingPlan", body), "创建加工计划")
    print("加工计划:", json.dumps(created, ensure_ascii=False, default=str))
    plan_id = int(created["planId"])
    package_id = int(created["packageId"])
    package_no = created["packageNo"]

    _check(client.post("/wms/processingPlan/approve", {"ids": [plan_id]}), "审核计划")
    print("计划状态:", fetch_all("hexin_wms", "select plan_no,status from wms_processing_plan where id=%s", (plan_id,)))

    transfer = _check(client.post("/wms/processingPlan/transfer", {
        "planId": plan_id, "requestNo": str(uuid.uuid4()), "factoryId": FACTORY_ID,
        "customizerId": USER_ID, "lines": [{"sku": SKU, "qty": args.qty}],
    }), "转仓")
    out_id = int(transfer["outboundId"])
    out_no = transfer["outboundNo"]
    print("加工出库:", out_id, out_no)

    _check(client.post("/wms/processingOutbound/bindPicker", {"ids": [out_id], "pickerId": USER_ID}), "加工出库绑定拣货员")
    _check(client.post("/wms/processingOutbound/confirmA4", {"ids": [out_id], "mode": "piece_picking", "previewPickerId": USER_ID}), "加工出库确认A4")

    def _pick_rows():
        raw = client.get("/wms/pickList/list", {"pageNum": 1, "pageSize": 5, "outboundOrderNo": out_no}).raw or {}
        return raw.get("rows") or []

    rows = _wait(_pick_rows, timeout=45, desc="加工出库拣货单未生成")
    pick_no = rows[0]["pickingOrderNo"]
    tasks = _check(client.get("/wms/pickList/listPickTasks", {"pickingOrderNo": pick_no}), "拣货任务")
    _check(client.post("/wms/pickList/savePick", {
        "pickingOrderNo": pick_no, "requestId": str(uuid.uuid4()),
        "lines": [{"detailId": int(t["detailId"]), "thisPickQty": int(t["remainQty"])} for t in tasks],
    }), "实拣")
    for path, payload in (
        ("/wms/processingOutbound/openPacking", {"ids": [out_id], "packerId": USER_ID, "packingMode": "ORDER"}),
        ("/wms/processingOutbound/completePacking", [out_id]),
        ("/wms/processingOutbound/toWaitSend", [out_id]),
    ):
        _check(client.post(path, payload), path.rsplit("/", 1)[-1])
    delivery = _wait(lambda: fetch_all(
        "hexin_wms",
        "select d.id, d.delivery_no from wms_delivery_order d "
        "join wms_processing_outbound_ext e on e.delivery_no=d.delivery_no and e.del_flag='0' "
        "where e.out_id=%s and d.del_flag='0' order by d.id desc limit 1", (out_id,)),
        timeout=30, desc="提货单未生成")
    delivery_id, delivery_no = int(delivery[0][0]), delivery[0][1]
    print("提货单:", delivery_id, delivery_no)
    res = client.post_multipart(
        "/wms/deliveryOrder/uploadAttachment",
        files={"file": ("t18162.png", PROBE_PNG, "image/png")},
        params={"deliveryOrderId": delivery_id},
    )
    if not res.ok:
        raise RuntimeError(f"[上传提货单附件] {res.msg}")
    ship = _check(client.post(f"/wms/deliveryOrder/processShip?id={delivery_id}", {}), "提货单转已发货")
    print("转已出库:", json.dumps(ship, ensure_ascii=False, default=str)[:300])

    orders = fetch_all("hexin_wms",
                       "select id, order_no, status from wms_processing_order where out_no=%s and del_flag='0' order by id desc limit 1",
                       (out_no,))
    order_id = int(orders[0][0])
    order_no = orders[0][1]
    print("加工单:", order_id, order_no, orders[0][2])

    _check(client.post("/wms/processingOrder/submit", [{"orderId": order_id, "handlerId": USER_ID, "lines": []}]), "提交加工")
    _check(client.post("/wms/processingOrder/return", [{"orderId": order_id, "handlerId": USER_ID, "lines": [{"sku": SKU, "qty": args.qty}]}]), "回货")
    inbound_ids = _check(client.post("/wms/processingInbound/save", {
        "outboundId": out_id, "processingOrderId": order_id, "submit": True, "remark": "T-18162",
        "lines": [{"sku": SKU, "finishQty": args.qty, "finishDefectQty": 0, "returnQty": 0, "returnDefectQty": 0}],
    }), "加工入库")
    in_id = int(inbound_ids[0] if isinstance(inbound_ids, list) else inbound_ids)
    _check(client.post("/wms/processingInbound/audit", [in_id]), "入库审核")
    _check(client.post("/wms/processingInbound/putawayAll", [in_id]), "上架")
    fin = _check(client.post("/wms/processingOrder/finish", [order_id]), "加工完成")
    print("加工完成:", json.dumps(fin, ensure_ascii=False, default=str)[:300])

    plan_row = _wait(lambda: fetch_all("hexin_wms", "select id,plan_no,status from wms_processing_plan where id=%s", (plan_id,))
                     and (fetch_all("hexin_wms", "select id,plan_no,status from wms_processing_plan where id=%s", (plan_id,))[0][2] == "FINISHED")
                     and fetch_all("hexin_wms", "select id,plan_no,status from wms_processing_plan where id=%s", (plan_id,)),
                     timeout=60, desc="计划未到已完成")
    print("计划:", plan_row)

    # 包裹转 B2D 出库
    pkg = fetch_all("hexin_oms", "select id,package_no,customs_mode from oms_package where id=%s", (package_id,))[0]
    if not pkg[2]:
        _check(client.post("/oms/package/setCustomsMode", [package_id], params={"customsMode": "0110"}), "设报关模式")
    pctx = {"packages": [{"id": package_id, "package_no": package_no}]}
    chain_b2d.select_logistics(client, pctx)
    _check(client.post("/oms/package/fillTrackingNo", {"id": package_id, "trackingNo": f"LZ{external_no}"}), "填跟踪号")
    res = _check(client.post("/oms/package/batchTransferWarehouse", [package_id]), "包裹转仓")
    print("包裹转仓:", json.dumps(res, ensure_ascii=False, default=str)[:300])

    out_row = _wait(lambda: fetch_all("hexin_wms",
                                      "select id,out_no,out_type,out_status from wms_order_out where relation_no=%s and del_flag='0'",
                                      (package_no,)),
                    timeout=60, desc="销售出库单未生成")
    out_id2, sale_out_no, out_type, out_status = out_row[0]
    pick_row = _wait(lambda: fetch_all("hexin_wms",
                                       "select id,picking_order_no,shipping_mode from wms_picking_plan where outbound_order_no=%s and del_flag='0'",
                                       (sale_out_no,)),
                     timeout=60, desc="B2D 拣货计划未生成")
    print("B2D 出库:", out_id2, sale_out_no, out_type, out_status)
    print("B2D 拣货:", pick_row)

    state = {
        "external_no": external_no, "order_id": ctx["order_id"], "order_no": ctx["order_no"],
        "plan_id": plan_id, "plan_no": created.get("planNo"),
        "package_id": package_id, "package_no": package_no,
        "process_out_no": out_no, "process_order_id": order_id,
        "sale_out_id": out_id2, "sale_out_no": sale_out_no,
        "picking_order_no": pick_row[0][1],
        "sku": SKU, "qty": args.qty,
    }
    out_file = workspace_scripts_dir() / "t18162_state.json"
    out_file.write_text(json.dumps(state, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("STATE:", json.dumps(state, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
