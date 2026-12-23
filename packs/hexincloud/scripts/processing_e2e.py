"""加工 + 包裹质检衔接端到端回归（API 驱动，一步跑完）。

用法：
  python processing_e2e.py --sku MT200277-BE1s-XL/XXL --qty 3 [--mode OUTSOURCE] [--defect 0]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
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


def plan_row(plan_id):
    return fetch_all(
        "hexin_wms",
        "select plan_no, status from wms_processing_plan where id=%s",
        (plan_id,),
    )[0]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sku", default="MT200277-BE1s-XL/XXL")
    parser.add_argument("--qty", type=int, default=3)
    parser.add_argument("--mode", default="OUTSOURCE")
    parser.add_argument("--defect", type=int, default=0)
    parser.add_argument("--qc-before-method", default="full_inspection")
    parser.add_argument("--qc-before-rate", type=int, default=100)
    parser.add_argument("--qc-after-method", default="full_inspection")
    parser.add_argument("--qc-after-rate", type=int, default=100)
    args = parser.parse_args()

    c = HexinClient()
    c.login()

    # 1. 建计划（需前后检）+ 审核 + 转仓
    body = {
        "mode": args.mode,
        "warehouseId": WAREHOUSE_ID,
        "factoryId": None if args.mode == "INNER" else FACTORY_ID,
        "typeIds": [TYPE_ID],
        "salesmanId": USER_ID,
        "customizerId": USER_ID,
        "qcBeforeRequired": "Y",
        "qcBeforeMethod": args.qc_before_method,
        "qcBeforeSampleRate": args.qc_before_rate if args.qc_before_method == "sampling" else None,
        "qcBeforeRemark": "E2E-前检",
        "qcAfterRequired": "Y",
        "qcAfterMethod": args.qc_after_method,
        "qcAfterSampleRate": args.qc_after_rate if args.qc_after_method == "sampling" else None,
        "qcAfterRemark": "E2E-后检",
        "lines": [{"sku": args.sku, "planQty": args.qty}],
        "files": [{"ossId": int(json.loads(Path(__file__).with_name("processing_fixture.json").read_text())["ossId"])}],
    }
    plan_id = int(_check(c.post("/wms/processingPlan/submit", body), "提交计划"))
    print("计划", plan_row(plan_id))
    _check(c.post("/wms/processingPlan/approve", {"ids": [plan_id]}), "审核")
    transfer = _check(
        c.post(
            "/wms/processingPlan/transfer",
            {
                "planId": plan_id,
                "requestNo": str(uuid.uuid4()),
                "factoryId": FACTORY_ID,
                "customizerId": USER_ID,
                "lines": [{"sku": args.sku, "qty": args.qty}],
            },
        ),
        "转仓",
    )
    out_id = int(transfer["outboundId"])
    out_no = transfer["outboundNo"]
    print("出库", out_no)

    # 2. 拣货 + 装箱 + 待出库
    rows = (c.get("/wms/pickList/list", {"pageNum": 1, "pageSize": 5, "outboundOrderNo": out_no}).raw or {}).get("rows") or []
    pick_no = rows[0]["pickingOrderNo"]
    _check(c.post("/wms/pickList/assignPicker", {"pickingOrderNos": [pick_no], "pickerUserId": USER_ID}), "分配拣货")
    _check(c.post("/wms/pickList/confirmQcA4", {"pickingOrderNos": [pick_no], "printMethod": "piece_picking"}), "A4打印")
    tasks = _check(c.get("/wms/pickList/listPickTasks", {"pickingOrderNo": pick_no}), "拣货任务")
    _check(
        c.post(
            "/wms/pickList/savePick",
            {"pickingOrderNo": pick_no, "requestId": str(uuid.uuid4()),
             "lines": [{"detailId": int(t["detailId"]), "thisPickQty": t["remainQty"]} for t in tasks]},
        ),
        "实拣",
    )
    for path, payload in (
        ("/wms/processingOutbound/openPacking", {"ids": [out_id], "packerId": USER_ID, "packingMode": "ORDER"}),
        ("/wms/processingOutbound/completePacking", [out_id]),
        ("/wms/processingOutbound/toWaitSend", [out_id]),
    ):
        _check(c.post(path, payload), path.rsplit("/", 1)[-1])

    # 3. 加工前质检
    qc_id = int(_check(c.post("/wms/processingOutbound/notifyQc", None, params={"outId": out_id}), "通知前检"))
    detail = _check(c.get(f"/oms/packageQc/{qc_id}"), "前检详情")
    print("前检需检数", [(g.get("sku"), g.get("shipQty"), g.get("inspectQty")) for g in detail["goods"]],
          "execution=", detail.get("qcExecution"), "rate=", detail.get("sampleRate"))
    lines = [{"id": g["id"], "inspectQty": g["inspectQty"]} for g in detail["goods"]]
    _check(c.post("/oms/packageQc/assign",
                  {"id": qc_id, "documentTemplate": DOCUMENT_TEMPLATE, "inspectorId": USER_ID,
                   "qcExecution": detail.get("qcExecution") or "full_inspection",
                   "sampleRate": detail.get("sampleRate"), "lines": lines}), "前检分配")
    if args.defect > 0:
        _check(c.post("/oms/packageQc/submit",
                      {"id": qc_id, "documentTemplate": DOCUMENT_TEMPLATE, "lines": lines,
                       "defectLines": [{"inspectionGoodsId": lines[0]["id"], "defectQty": args.defect,
                                        "defectCategory": "other", "craftTitle": "E2E"}]}), "前检不合格")
        detail = _check(c.get(f"/oms/packageQc/{qc_id}"), "前检详情2")
        _check(c.post("/oms/packageQc/bindSupplier",
                      {"id": qc_id, "lines": [{"inspectionGoodsId": x["inspectionGoodsId"],
                                               "supplierId": 5471, "qty": x["defectQty"]}
                                              for x in detail["defectLines"]]}), "绑定供应商")
        _check(c.post("/oms/packageQc/warehouseConfirm", None, params={"id": qc_id}), "前检仓储确认")
    else:
        _check(c.post("/oms/packageQc/submit",
                      {"id": qc_id, "documentTemplate": DOCUMENT_TEMPLATE, "lines": lines, "defectLines": []}), "前检合格")
    print("前检", fetch_all("hexin_oms", "select qc_order_no, status, biz_confirm from oms_qc_inspection where id=%s", (qc_id,))[0])

    # 4. 转已出库 → 加工单
    _check(c.post("/wms/processingOutbound/ship", [out_id]), "转已出库")
    orders = fetch_all("hexin_wms", "select id, order_no, status from wms_processing_order where out_no=%s", (out_no,))
    order_id = int(orders[0][0])
    print("加工单", orders[0])

    # 5. 提交加工 → 回货 → 提交后检
    _check(c.post("/wms/processingOrder/submit", [{"orderId": order_id, "handlerId": USER_ID, "lines": []}]), "提交加工")
    if args.mode == "INNER":
        _check(c.post("/wms/processingOrder/innerComplete",
                      [{"orderId": order_id, "handlerId": USER_ID, "lines": [{"sku": args.sku, "qty": args.qty}]}]), "库内完成")
    else:
        # 回货数取加工单发货数（拣货数 − 疵品数），有疵品时不能直接用计划数
        ship_qty = fetch_all("hexin_wms",
                             "select ship_qty from wms_processing_order_line where order_id=%s", (order_id,))[0][0]
        _check(c.post("/wms/processingOrder/return",
                      [{"orderId": order_id, "handlerId": USER_ID, "lines": [{"sku": args.sku, "qty": ship_qty}]}]), "回货")
    _check(c.post("/wms/processingOrder/submitQc", [order_id]), "提交加工质检")

    # 5.1 加工单后检合格
    for row in fetch_all("hexin_oms",
                         "select id from oms_qc_inspection where source_doc_type='process_order' and source_doc_id=%s and status<>'pkg_cancelled'",
                         (order_id,)):
        qcid = int(row[0])
        d = _check(c.get(f"/oms/packageQc/{qcid}"), "后检详情")
        print("加工单后检需检数", [(g.get("sku"), g.get("shipQty"), g.get("inspectQty")) for g in d["goods"]],
              "execution=", d.get("qcExecution"), "rate=", d.get("sampleRate"))
        l = [{"id": g["id"], "inspectQty": g["inspectQty"]} for g in d["goods"]]
        _check(c.post("/oms/packageQc/assign",
                      {"id": qcid, "documentTemplate": DOCUMENT_TEMPLATE, "inspectorId": USER_ID,
                       "qcExecution": d.get("qcExecution") or "full_inspection",
                       "sampleRate": d.get("sampleRate"), "lines": l}), "后检分配")
        _check(c.post("/oms/packageQc/submit",
                      {"id": qcid, "documentTemplate": DOCUMENT_TEMPLATE, "lines": l, "defectLines": []}), "后检合格")

    # 6. 加工入库 + 提交（触发 process_in 后检）
    inbound_ids = _check(
        c.post("/wms/processingInbound/save",
               {"outboundId": out_id, "processingOrderId": order_id, "submit": True, "remark": "E2E",
                "lines": [{"sku": args.sku, "finishQty": fetch_all(
                    "hexin_wms", "select ship_qty from wms_processing_order_line where order_id=%s", (order_id,))[0][0],
                           "finishDefectQty": 0,
                           "returnQty": 0, "returnDefectQty": 0}]}), "加工入库")
    in_id = int(inbound_ids[0])
    for row in fetch_all("hexin_oms",
                         "select id from oms_qc_inspection where source_doc_type='process_in' and source_doc_id=%s and status<>'pkg_cancelled'",
                         (in_id,)):
        qcid = int(row[0])
        d = _check(c.get(f"/oms/packageQc/{qcid}"), "入库后检详情")
        print("入库后检需检数", [(g.get("sku"), g.get("shipQty"), g.get("inspectQty")) for g in d["goods"]],
              "execution=", d.get("qcExecution"), "rate=", d.get("sampleRate"))
        l = [{"id": g["id"], "inspectQty": g["inspectQty"]} for g in d["goods"]]
        _check(c.post("/oms/packageQc/assign",
                      {"id": qcid, "documentTemplate": DOCUMENT_TEMPLATE, "inspectorId": USER_ID,
                       "qcExecution": d.get("qcExecution") or "full_inspection",
                       "sampleRate": d.get("sampleRate"), "lines": l}), "入库后检分配")
        _check(c.post("/oms/packageQc/submit",
                      {"id": qcid, "documentTemplate": DOCUMENT_TEMPLATE, "lines": l, "defectLines": []}), "入库后检合格")

    # 7. 审核 → 上架 → 加工完成
    _check(c.post("/wms/processingInbound/audit", [in_id]), "入库审核")
    _check(c.post("/wms/processingInbound/putawayAll", [in_id]), "上架")
    _check(c.post("/wms/processingOrder/finish", [order_id]), "加工完成")

    print("加工单", fetch_all("hexin_wms", "select order_no, status, qc_submit_status from wms_processing_order where id=%s", (order_id,))[0])
    print("入库单", fetch_all("hexin_wms", "select in_no, in_status from wms_order_in where id=%s", (in_id,))[0])
    print("计划", plan_row(plan_id))


if __name__ == "__main__":
    main()
