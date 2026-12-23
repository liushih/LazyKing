"""缺货异常（补拣中）取消出库复测：确认补拣 → 出库取消 → 补拣单一并作废 → 返架完成。

用法：python repick_cancel_verify.py [--sku SKU] [--qty N] [--defect D] [--pick-topup]
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hexin_client import HexinClient  # noqa: E402
from probe_step import execute, fetch_all  # noqa: E402

WAREHOUSE_ID = 565
FACTORY_ID = 20
TYPE_ID = 908297096560525375
USER_ID = 1
DOCUMENT_TEMPLATE = "衣服"


def _check(res, stage):
    if not res.ok:
        raise RuntimeError(f"[{stage}] {res.msg}")
    return res.data


def snapshot(sku, out_id=None, plan_id=None):
    print("计划:", fetch_all("hexin_wms",
        "select plan_no, status, qc_shortage_qty from wms_processing_plan where id=%s", (plan_id,)))
    print("出库:", fetch_all("hexin_wms",
        "select out_no, out_status from wms_order_out where id=%s", (out_id,)))
    print("出库行:", fetch_all("hexin_wms",
        "select picked_qty, defect_qty, repick_pending, need_re_qc from wms_processing_outbound_line_ext "
        "where out_id=%s", (out_id,)))
    print("计划行:", fetch_all("hexin_wms",
        "select plan_qty, occupied_qty, transferred_qty, outbound_qty, lack_qty "
        "from wms_processing_plan_line where plan_id=%s and del_flag='0'", (plan_id,)))
    print("库存:", fetch_all("hexin_wms",
        "select qty_available, qty_allocated from wms_inventory_summary where sku=%s and warehouse_id=%s",
        (sku, WAREHOUSE_ID)))
    print("补拣拣货单:", fetch_all("hexin_wms",
        "select picking_order_no, picking_status from wms_picking_order where biz_order_no like %s",
        ("%:repick",))[-2:])
    print("返架任务:", fetch_all("hexin_wms",
        "select id, task_no, status from wms_return_rack_task where out_nos_snapshot like %s",
        ("%" + str(out_id) + "%",))[:2])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sku", default="NY250005-SK1-M")
    parser.add_argument("--qty", type=int, default=2)
    parser.add_argument("--defect", type=int, default=1)
    parser.add_argument("--topup", action="store_true", help="确认补拣前把可用补到 >= 疵品数（直接改库存汇总）")
    parser.add_argument("--cancel", action="store_true", help="确认后取消出库")
    parser.add_argument("--norepick", action="store_true", help="确认时不生成补拣单")
    parser.add_argument("--rack", action="store_true", help="返架任务一键交接+返架")
    args = parser.parse_args()

    c = HexinClient()
    c.login()

    fixture_oss = int(json.loads(Path(__file__).with_name("processing_fixture.json").read_text())["ossId"])
    body = {
        "mode": "OUTSOURCE", "warehouseId": WAREHOUSE_ID, "factoryId": FACTORY_ID,
        "typeIds": [TYPE_ID], "salesmanId": USER_ID, "customizerId": USER_ID,
        "qcBeforeRequired": "Y", "qcBeforeMethod": "full_inspection", "qcBeforeRemark": "取消补拣复测",
        "qcAfterRequired": "N",
        "lines": [{"sku": args.sku, "planQty": args.qty}],
        "files": [{"ossId": fixture_oss}],
    }
    plan_id = int(_check(c.post("/wms/processingPlan/submit", body), "提交计划"))
    _check(c.post("/wms/processingPlan/approve", {"ids": [plan_id]}), "审核")
    transfer = _check(c.post("/wms/processingPlan/transfer", {
        "planId": plan_id, "requestNo": str(uuid.uuid4()), "factoryId": FACTORY_ID,
        "customizerId": USER_ID, "lines": [{"sku": args.sku, "qty": args.qty}]}), "转仓")
    out_id = int(transfer["outboundId"])
    out_no = transfer["outboundNo"]
    print("计划/出库:", plan_id, out_no)

    rows = (c.get("/wms/pickList/list", {"pageNum": 1, "pageSize": 5, "outboundOrderNo": out_no}).raw or {}).get("rows") or []
    pick_no = rows[0]["pickingOrderNo"]
    _check(c.post("/wms/pickList/assignPicker", {"pickingOrderNos": [pick_no], "pickerUserId": USER_ID}), "分配拣货")
    _check(c.post("/wms/pickList/confirmQcA4", {"pickingOrderNos": [pick_no], "printMethod": "piece_picking"}), "A4打印")
    tasks = _check(c.get("/wms/pickList/listPickTasks", {"pickingOrderNo": pick_no}), "拣货任务")
    _check(c.post("/wms/pickList/savePick", {
        "pickingOrderNo": pick_no, "requestId": str(uuid.uuid4()),
        "lines": [{"detailId": int(t["detailId"]), "thisPickQty": t["remainQty"]} for t in tasks]}), "实拣")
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
        "sampleRate": detail.get("sampleRate"), "lines": lines}), "前检分配")
    _check(c.post("/oms/packageQc/submit", {
        "id": qc_id, "documentTemplate": DOCUMENT_TEMPLATE, "lines": lines,
        "defectLines": [{"inspectionGoodsId": lines[0]["id"], "defectQty": args.defect,
                         "defectCategory": "other", "craftTitle": "取消补拣复测"}]}), "前检不合格")
    detail = _check(c.get(f"/oms/packageQc/{qc_id}"), "前检详情2")
    _check(c.post("/oms/packageQc/bindSupplier", {
        "id": qc_id, "lines": [{"inspectionGoodsId": x["inspectionGoodsId"], "supplierId": 5471,
                                "qty": x["defectQty"]} for x in detail["defectLines"]]}), "绑定供应商")
    _check(c.post("/oms/packageQc/warehouseConfirm", None, params={"id": qc_id}), "前检仓储确认")
    print("仓储确认后:", fetch_all("hexin_wms", "select out_status from wms_order_out where id=%s", (out_id,)),
          fetch_all("hexin_oms", "select status from oms_qc_inspection where id=%s", (qc_id,)))

    if args.topup:
        execute("hexin_wms",
                "update wms_inventory_summary set qty_available = qty_available + %s "
                "where sku=%s and warehouse_id=%s",
                (args.defect, args.sku, WAREHOUSE_ID))
        print("造数补货后库存:", fetch_all("hexin_wms",
            "select qty_available, qty_allocated from wms_inventory_summary where sku=%s and warehouse_id=%s",
            (args.sku, WAREHOUSE_ID)))

    r = c.post("/wms/processingPlan/qcBeforeConfirm", {
        "planId": plan_id, "qcIds": [qc_id], "way": "ship_qualified", "repick": not args.norepick,
        "remark": "复测-只发合格品+补拣"})
    print("确认补拣:", r.code, r.msg)
    snapshot(args.sku, out_id, plan_id)

    if args.cancel:
        r = c.post("/wms/processingOutbound/cancel", {"ids": [out_id], "reason": "复测取消补拣"})
        print("取消出库:", r.code, r.msg, json.dumps(r.raw.get("data"), ensure_ascii=False)[:300])
        snapshot(args.sku, out_id, plan_id)

    if args.rack:
        tasks = fetch_all("hexin_wms",
            "select id from wms_return_rack_task where out_nos_snapshot like %s", ("%" + str(out_id) + "%",))
        for (task_id,) in tasks:
            r1 = c.post(f"/wms/returnRack/{task_id}/oneClickHandover", None)
            print("一键交接:", task_id, r1.code, r1.msg)
            r2 = c.post(f"/wms/returnRack/{task_id}/oneClickReturn", None)
            print("一键返架:", task_id, r2.code, r2.msg)
        snapshot(args.sku, out_id, plan_id)


if __name__ == "__main__":
    main()
