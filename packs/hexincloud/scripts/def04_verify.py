"""DEF-04 复测：加工出库取消（待业务确认自动确认 / 部分疵品 / 无疵品）。

用法：python def04_verify.py --case A|B|C
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all  # noqa: E402

CASES = {
    # 全疵品：拣 2 疵 2，待业务确认；期望取消后自动确认、不建返架、直接作废
    "A": {"out_id": 910223604627726430, "out_no": "JGCK202611171007", "qc_id": 910223668980944912,
          "plan_id": 910223566748966962, "sku": "MT250078-BK1-XL"},
    # 部分疵品：拣 3 疵 1，待出库；期望返架 2
    "B": {"out_id": 910342437829009443, "out_no": "JGCK202611171010", "qc_id": 910342674240966737,
          "plan_id": 910342398440300622, "sku": "MT200277-BE1s-XL/XXL"},
    # 无疵品：拣 2，待出库；期望返架 2（DEF-02 回归）
    "C": {"out_id": 910344517478178894, "out_no": "JGCK202611171011", "qc_id": None,
          "plan_id": 910344412352143420, "sku": "MT200277-BE1s-XL/XXL"},
    # 计划状态回写：拣 1、无质检，取消后计划应 加工中 → 待转仓
    "D": {"out_id": 910357826357108816, "out_no": "JGCK202611171013", "qc_id": None,
          "plan_id": 910357744819839004, "sku": "MT200277-BE1s-XL/XXL"},
}


def snapshot(case) -> dict:
    out = fetch_all("hexin_wms", "select out_no, out_status from wms_order_out where id=%s", (case["out_id"],))
    inv = fetch_all(
        "hexin_wms",
        "select qty_available, qty_allocated, qty_picked from wms_inventory_summary "
        "where sku=%s and warehouse_id=565",
        (case["sku"],),
    )
    line = fetch_all(
        "hexin_wms",
        "select plan_qty, occupied_qty, transferred_qty, outbound_qty from wms_processing_plan_line "
        "where plan_id=%s and del_flag='0' and sku=%s",
        (case["plan_id"], case["sku"]),
    )
    plan = fetch_all("hexin_wms", "select plan_no, status, qc_shortage_qty from wms_processing_plan where id=%s",
                     (case["plan_id"],))
    qc = (
        fetch_all("hexin_oms", "select status, biz_confirm from oms_qc_inspection where id=%s", (case["qc_id"],))
        if case["qc_id"]
        else []
    )
    racks = fetch_all(
        "hexin_wms",
        "select t.task_no, t.status, l.need_return_qty from wms_return_rack_task t "
        "join wms_return_rack_task_line l on l.task_id=t.id "
        "where t.source_doc_no=%s and t.del_flag='0'",
        (case["out_no"],),
    )
    return {"出库": out, "库存": inv, "计划行": line, "计划": plan, "质检": qc, "返架": racks}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, choices=sorted(CASES))
    parser.add_argument("--cancel", action="store_true", help="执行取消")
    parser.add_argument("--complete-rack", action="store_true", help="完成返架")
    args = parser.parse_args()
    case = CASES[args.case]

    c = HexinClient()
    c.login()
    print("=== 取消前 ===")
    print(json.dumps(snapshot(case), ensure_ascii=False, default=str))

    if args.cancel:
        r = c.post("/wms/processingOutbound/cancel",
                   {"ids": [case["out_id"]], "reason": f"DEF-04 复测-{args.case}"})
        print("=== 取消 ===", r.code, r.msg, json.dumps(r.raw.get("data"), ensure_ascii=False)[:300])
        print(json.dumps(snapshot(case), ensure_ascii=False, default=str))

    if args.complete_rack:
        racks = fetch_all(
            "hexin_wms",
            "select t.id from wms_return_rack_task t where t.source_doc_no=%s and t.del_flag='0' "
            "and t.status not in ('COMPLETED','CANCELLED') order by t.create_time desc limit 1",
            (case["out_no"],),
        )
        if not racks:
            print("=== 没有待完成返架 ===")
            return
        r = c.post(f"/wms/returnRack/{racks[0][0]}/oneClickReturn", None)
        print("=== 完成返架 ===", r.code, r.msg)
        print(json.dumps(snapshot(case), ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
