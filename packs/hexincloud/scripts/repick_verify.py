"""加工前检补拣复测：确认 → 补拣拣货 → 完成回写 → 重新通知质检。

用法：python repick_verify.py --confirm | --pick | --notify | --ship | --show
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

PLAN_ID = 910381998621802520
OUT_ID = 910382059506319419
OUT_NO = "JGCK202611171019"
QC_ID = 910382143379812381


def snapshot() -> None:
    print("计划:", fetch_all("hexin_wms", "select plan_no, status, qc_shortage_qty from wms_processing_plan where id=%s",
                            (PLAN_ID,)))
    print("出库:", fetch_all("hexin_wms", "select out_no, out_status from wms_order_out where id=%s", (OUT_ID,)))
    print("出库扩展:", fetch_all("hexin_wms",
                             "select qc_disposal, repick_status from wms_processing_outbound_ext where out_id=%s",
                             (OUT_ID,)))
    print("出库行:", fetch_all("hexin_wms",
                            "select picked_qty, defect_qty, repick_pending, need_re_qc "
                            "from wms_processing_outbound_line_ext where out_id=%s", (OUT_ID,)))
    print("计划行:", fetch_all("hexin_wms",
                            "select plan_qty, occupied_qty, transferred_qty, outbound_qty, lack_qty "
                            "from wms_processing_plan_line where plan_id=%s and del_flag='0'", (PLAN_ID,)))
    print("库存:", fetch_all("hexin_wms",
                           "select qty_available, qty_allocated from wms_inventory_summary "
                           "where sku='MT190188-BK1-L' and warehouse_id=565"))
    print("补拣拣货单:", fetch_all("hexin_wms",
                              "select picking_order_no, picking_status, work_stage, biz_order_no, total_qty "
                              "from wms_picking_order where biz_order_no like %s", (OUT_NO + ":repick",)))
    print("质检:", fetch_all("hexin_oms", "select qc_order_no, status, biz_confirm from oms_qc_inspection where id=%s",
                           (QC_ID,)))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["show", "confirm", "pick", "notify", "ship"])
    args = parser.parse_args()
    c = HexinClient()
    c.login()

    if args.action == "confirm":
        r = c.post("/wms/processingPlan/qcBeforeConfirm",
                   {"planId": PLAN_ID, "qcIds": [QC_ID], "way": "ship_qualified", "repick": True,
                    "remark": "复测-只发合格品+补拣"})
        print("确认:", r.code, r.msg, json.dumps(r.raw.get("data"), ensure_ascii=False)[:200])
        snapshot()
        return

    if args.action == "pick":
        rows = (c.get("/wms/pickList/list",
                      {"pageNum": 1, "pageSize": 5, "outboundOrderNo": OUT_NO}).raw or {}).get("rows") or []
        repick = [row for row in rows if str(row.get("pickingOrderNo") or "") and
                  str(row.get("bizOrderNo") or "").endswith(":repick")]
        if not repick:
            # 列表未必返回 bizOrderNo，退回按补拣单号查库
            nos = fetch_all("hexin_wms",
                            "select picking_order_no from wms_picking_order where biz_order_no=%s",
                            (OUT_NO + ":repick",))
            if not nos:
                print("没有补拣拣货单")
                return
            pick_no = nos[0][0]
        else:
            pick_no = repick[0]["pickingOrderNo"]
        print("补拣拣货单:", pick_no)
        c.post("/wms/pickList/assignPicker", {"pickingOrderNos": [pick_no], "pickerUserId": 1})
        c.post("/wms/pickList/confirmQcA4", {"pickingOrderNos": [pick_no], "printMethod": "piece_picking"})
        tasks = c.get("/wms/pickList/listPickTasks", {"pickingOrderNo": pick_no}).data or []
        lines = [{"detailId": int(t["detailId"]), "thisPickQty": t["remainQty"]} for t in tasks]
        r = c.post("/wms/pickList/savePick",
                   {"pickingOrderNo": pick_no, "requestId": str(uuid.uuid4()), "lines": lines})
        print("实拣完成:", r.code, r.msg, json.dumps(r.raw.get("data"), ensure_ascii=False)[:150])
        snapshot()
        return

    if args.action == "notify":
        r = c.post("/wms/processingOutbound/notifyQc", None, params={"outId": OUT_ID})
        print("再次通知质检:", r.code, r.msg, r.raw.get("data"))
        print("质检:", fetch_all("hexin_oms",
                              "select id, qc_order_no, status from oms_qc_inspection "
                              "where source_doc_type='process_out' and source_doc_id=%s order by id desc limit 3",
                              (OUT_ID,)))
        return

    if args.action == "ship":
        r = c.post("/wms/processingOutbound/ship", [OUT_ID])
        print("转已出库:", r.code, r.msg, json.dumps(r.raw.get("data"), ensure_ascii=False)[:200])
        print("出库:", fetch_all("hexin_wms", "select out_no, out_status from wms_order_out where id=%s", (OUT_ID,)))
        print("加工单:", fetch_all("hexin_wms",
                                "select order_no, status, (select sum(qty) from wms_processing_order_line l "
                                "where l.order_id=o.id) qty from wms_processing_order o where out_id=%s", (OUT_ID,)))
        return

    snapshot()


if __name__ == "__main__":
    main()
