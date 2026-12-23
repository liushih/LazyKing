"""造「加工前检不合格 → 待业务确认」场景，停在计划待业务确认。

用法：
  python processing_scenario.py --sku YD230120-BK1s-M --qty 5 --defect 3
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all  # noqa: E402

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
    parser.add_argument("--sku", default="YD230120-BK1s-M")
    parser.add_argument("--qty", type=int, default=5)
    parser.add_argument("--defect", type=int, default=3)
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
        "qcBeforeRequired": "Y",
        "qcBeforeMethod": "full_inspection",
        "qcBeforeRemark": "场景-前检",
        "qcAfterRequired": "Y",
        "qcAfterMethod": "full_inspection",
        "qcAfterRemark": "场景-后检",
        "lines": [{"sku": args.sku, "planQty": args.qty}],
        "files": [{"ossId": int(json.loads(Path(__file__).with_name("processing_fixture.json").read_text())["ossId"])}],
    }
    plan_id = int(_check(c.post("/wms/processingPlan/submit", body), "提交计划"))
    plan_no = fetch_all("hexin_wms", "select plan_no from wms_processing_plan where id=%s", (plan_id,))[0][0]
    approve = _check(c.post("/wms/processingPlan/approve", {"ids": [plan_id]}), "审核")
    if isinstance(approve, dict) and approve.get("failures"):
        raise RuntimeError(f"[审核] {approve['failures']}")
    transfer = _check(
        c.post("/wms/processingPlan/transfer", {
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

    qc_id = int(_check(c.post("/wms/processingOutbound/notifyQc", None, params={"outId": out_id}), "通知前检"))
    detail = _check(c.get(f"/oms/packageQc/{qc_id}"), "前检详情")
    lines = [{"id": g["id"], "inspectQty": g["inspectQty"]} for g in detail["goods"]]
    _check(c.post("/oms/packageQc/assign", {
        "id": qc_id, "documentTemplate": DOCUMENT_TEMPLATE, "inspectorId": USER_ID,
        "qcExecution": detail.get("qcExecution") or "full_inspection",
        "sampleRate": detail.get("sampleRate"), "lines": lines,
    }), "前检分配")
    _check(c.post("/oms/packageQc/submit", {
        "id": qc_id, "documentTemplate": DOCUMENT_TEMPLATE, "lines": lines,
        "defectLines": [{"inspectionGoodsId": lines[0]["id"], "defectQty": args.defect,
                         "defectCategory": "other", "craftTitle": "场景"}],
    }), "提交疵品")
    detail = _check(c.get(f"/oms/packageQc/{qc_id}"), "前检详情2")
    _check(c.post("/oms/packageQc/bindSupplier", {
        "id": qc_id,
        "lines": [{"inspectionGoodsId": x["inspectionGoodsId"], "supplierId": 5471, "qty": x["defectQty"]}
                  for x in detail["defectLines"]],
    }), "绑定供应商")
    _check(c.post("/oms/packageQc/warehouseConfirm", None, params={"id": qc_id}), "仓储确认")

    print(json.dumps({
        "plan_id": plan_id, "plan_no": plan_no,
        "out_id": out_id, "out_no": out_no,
        "qc_id": qc_id,
        "plan": fetch_all("hexin_wms", "select plan_no,status,qc_shortage_qty from wms_processing_plan where id=%s", (plan_id,)),
        "outbound": fetch_all("hexin_wms", "select out_no,out_status from wms_order_out where id=%s", (out_id,)),
        "qc": fetch_all("hexin_oms", "select qc_order_no,status,biz_confirm from oms_qc_inspection where id=%s", (qc_id,)),
    }, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
