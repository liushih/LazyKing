"""造「加工入库后检不合格 → 计划待业务确认」场景，供演示疵品可用/不可用。

用法：python processing_after_qc_defect.py --sku MT200277-BE1s-XL/XXL --qty 3 --defect 1
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hexin_client import HexinClient  # noqa: E402
from probe_step import PROBE_PNG, fetch_all  # noqa: E402

WAREHOUSE_ID = 565
FACTORY_ID = 20
TYPE_ID = 908297096560525375
USER_ID = 1
DOCUMENT_TEMPLATE = "衣服"


def _check(res, stage):
    if not res.ok:
        raise RuntimeError(f"[{stage}] {res.msg}")
    return res.data


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sku", default="MT200277-BE1s-XL/XXL")
    parser.add_argument("--qty", type=int, default=3)
    parser.add_argument("--defect", type=int, default=1)
    args = parser.parse_args()
    c = HexinClient()
    c.login()

    body = {
        "mode": "OUTSOURCE",
        "warehouseId": WAREHOUSE_ID,
        "factoryId": FACTORY_ID,
        "typeIds": [TYPE_ID],
        "salesmanId": USER_ID,
        "customizerId": USER_ID,
        "qcBeforeRequired": "N",
        "qcAfterRequired": "Y",
        "qcAfterMethod": "full_inspection",
        "qcAfterRemark": "演示-后检疵品",
        "lines": [{"sku": args.sku, "planQty": args.qty}],
        "files": [{"ossId": int(json.loads(Path(__file__).with_name("processing_fixture.json").read_text())["ossId"])}],
    }
    plan_id = int(_check(c.post("/wms/processingPlan/submit", body), "提交计划"))
    plan_no = fetch_all("hexin_wms", "select plan_no from wms_processing_plan where id=%s", (plan_id,))[0][0]
    approve = _check(c.post("/wms/processingPlan/approve", {"ids": [plan_id]}), "审核")
    if isinstance(approve, dict) and approve.get("failures"):
        raise RuntimeError(f"[审核] {approve['failures']}")
    transfer = _check(c.post("/wms/processingPlan/transfer", {
        "planId": plan_id, "requestNo": str(uuid.uuid4()), "factoryId": FACTORY_ID,
        "customizerId": USER_ID, "lines": [{"sku": args.sku, "qty": args.qty}],
    }), "转仓")
    out_id = int(transfer["outboundId"])
    out_no = transfer["outboundNo"]

    rows = (c.get("/wms/pickList/list", {"pageNum": 1, "pageSize": 5, "outboundOrderNo": out_no}).raw or {}).get("rows") or []
    pick_no = rows[0]["pickingOrderNo"]
    _check(c.post("/wms/pickList/assignPicker", {"pickingOrderNos": [pick_no], "pickerUserId": USER_ID}), "分配拣货")
    _check(c.post("/wms/pickList/confirmQcA4", {"pickingOrderNos": [pick_no], "printMethod": "piece_picking"}), "A4打印")
    tasks = _check(c.get("/wms/pickList/listPickTasks", {"pickingOrderNo": pick_no}), "拣货任务")
    _check(c.post("/wms/pickList/savePick", {
        "pickingOrderNo": pick_no, "requestId": str(uuid.uuid4()),
        "lines": [{"detailId": int(t["detailId"]), "thisPickQty": t["remainQty"]} for t in tasks],
    }), "实拣")
    for path, payload in (
        ("/wms/processingOutbound/openPacking", {"ids": [out_id], "packerId": USER_ID, "packingMode": "ORDER"}),
        ("/wms/processingOutbound/completePacking", [out_id]),
        ("/wms/processingOutbound/toWaitSend", [out_id]),
    ):
        _check(c.post(path, payload), path.rsplit("/", 1)[-1])
    delivery = fetch_all(
        "hexin_wms",
        "select d.id from wms_delivery_order d "
        "join wms_processing_outbound_ext e on e.delivery_no=d.delivery_no and e.del_flag='0' "
        "where e.out_id=%s and d.del_flag='0' order by d.id desc limit 1",
        (out_id,),
    )
    delivery_id = int(delivery[0][0])
    _check(c.post_multipart(
        "/wms/deliveryOrder/uploadAttachment",
        files={"file": ("demo.png", PROBE_PNG, "image/png")},
        params={"deliveryOrderId": delivery_id},
    ), "上传提货单附件")
    _check(c.post(f"/wms/deliveryOrder/processShip?id={delivery_id}", {}), "提货单转已发货")

    orders = fetch_all("hexin_wms", "select id, order_no from wms_processing_order where out_no=%s", (out_no,))
    order_id, order_no = int(orders[0][0]), orders[0][1]
    _check(c.post("/wms/processingOrder/submit", [{"orderId": order_id, "handlerId": USER_ID, "lines": []}]), "提交加工")
    ship_qty = int(fetch_all("hexin_wms", "select ship_qty from wms_processing_order_line where order_id=%s", (order_id,))[0][0])
    _check(c.post("/wms/processingOrder/return",
                  [{"orderId": order_id, "handlerId": USER_ID, "lines": [{"sku": args.sku, "qty": ship_qty}]}]), "回货")

    in_ids = _check(c.post("/wms/processingInbound/save", {
        "outboundId": out_id, "processingOrderId": order_id, "submit": True, "remark": "演示-后检疵品",
        "lines": [{"sku": args.sku, "finishQty": ship_qty, "finishDefectQty": 0,
                   "returnQty": 0, "returnDefectQty": 0}],
    }), "加工入库")
    in_id = int(in_ids[0])

    qc = fetch_all("hexin_oms",
                   "select id, qc_order_no from oms_qc_inspection "
                   "where source_doc_type='process_in' and source_doc_id=%s and status<>'pkg_cancelled' "
                   "order by id desc limit 1", (in_id,))
    qc_id, qc_no = int(qc[0][0]), qc[0][1]
    detail = _check(c.get(f"/oms/packageQc/{qc_id}"), "后检详情")
    lines = [{"id": g["id"], "inspectQty": g["inspectQty"]} for g in detail["goods"]]
    _check(c.post("/oms/packageQc/assign", {
        "id": qc_id, "documentTemplate": DOCUMENT_TEMPLATE, "inspectorId": USER_ID,
        "qcExecution": detail.get("qcExecution") or "full_inspection",
        "sampleRate": detail.get("sampleRate"), "lines": lines,
    }), "后检分配")
    _check(c.post("/oms/packageQc/submit", {
        "id": qc_id, "documentTemplate": DOCUMENT_TEMPLATE, "lines": lines,
        "defectLines": [{"inspectionGoodsId": lines[0]["id"], "defectQty": args.defect,
                         "defectCategory": "other", "craftTitle": "演示-后检疵品"}],
    }), "提交疵品")

    print(json.dumps({
        "plan_id": plan_id, "plan_no": plan_no, "out_id": out_id, "out_no": out_no,
        "order_id": order_id, "order_no": order_no, "in_id": in_id,
        "qc_id": qc_id, "qc_no": qc_no,
        "plan": fetch_all("hexin_wms", "select plan_no,status,qc_shortage_qty from wms_processing_plan where id=%s", (plan_id,)),
        "qc_status": fetch_all("hexin_oms", "select qc_order_no,status from oms_qc_inspection where id=%s", (qc_id,)),
        "in_status": fetch_all("hexin_wms", "select in_no,in_status from wms_order_in where id=%s", (in_id,)),
    }, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
