"""CPJC 演示辅助：按质检单号取本次生成的返架任务号，供演示流程后续步骤使用。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from probe_step import fetch_all  # noqa: E402


def read_confirm_no(ctx) -> dict:
    qc_no = ctx.vars.get("qc_no")
    rows = fetch_all(
        "hexin_oms",
        "select status, related_defect_confirm_no from oms_qc_inspection where qc_order_no = %s",
        (qc_no,),
    )
    if not rows:
        raise AssertionError(f"质检单不存在：{qc_no}")
    print(f"绑定后质检状态 {rows[0][0]}，疵品进出确认 {rows[0][1] or '（未生成）'}")
    if not rows[0][1]:
        raise AssertionError("绑定供应商后没有生成疵品进出确认")
    return {"confirm_no": rows[0][1]}


def read_out_no(ctx) -> dict:
    confirm_no = ctx.vars.get("confirm_no")
    rows = fetch_all("hexin_wms",
                     "select relation_no from wms_defect_in_out_confirm where confirm_no = %s",
                     (confirm_no,))
    if not rows or not rows[0][0]:
        raise AssertionError(f"疵品进出确认 {confirm_no} 没有关联出库单")
    print("关联出库单：", rows[0][0])
    return {"out_no": rows[0][0]}


def verify_all_defect(ctx) -> dict:
    """全疵品：出库作废、无返架任务、OMS 回写无需返架。"""
    qc_no = ctx.vars.get("qc_no")
    confirm_no = ctx.vars.get("confirm_no")
    qc = fetch_all("hexin_oms",
                   "select status, biz_confirm, related_return_rack_task_no, return_rack_status "
                   "from oms_qc_inspection where qc_order_no = %s", (qc_no,))
    cpjc = fetch_all("hexin_wms",
                     "select relation_no, execute_status, transfer_demand_no, purchase_dispute_no, "
                     "transfer_in_warehouse_id from wms_defect_in_out_confirm where confirm_no = %s",
                     (confirm_no,))
    if not cpjc:
        raise AssertionError(f"疵品进出确认不存在：{confirm_no}")
    out_no = cpjc[0][0]
    out = fetch_all("hexin_wms", "select out_status, return_flag from wms_order_out where out_no = %s",
                    (out_no,))
    racks = fetch_all("hexin_wms",
                      "select count(*) from wms_return_rack_task where source_doc_no = %s and del_flag = '0'",
                      (qc_no,))
    print(f"出库单 {out_no}：{out}（CANCELLED=已关闭）")
    print("返架任务数：", racks[0][0], "（全疵品应为 0）")
    print("质检单：", qc)
    print("疵品进出确认：", cpjc)
    if not out or out[0][0] != "CANCELLED":
        raise AssertionError(f"全疵品应作废出库，实际 {out}")
    if int(racks[0][0]) != 0:
        raise AssertionError("全疵品不应生成返架任务")
    return {}


def read_rack_task_no(ctx) -> dict:
    qc_no = ctx.vars.get("qc_no")
    rows = fetch_all(
        "hexin_wms",
        "select task_no, status, need_return_qty from wms_return_rack_task "
        "where source_doc_no = %s and source_doc_type = 'PACKAGE_QC' and del_flag = '0' "
        "order by id desc limit 1",
        (qc_no,),
    )
    if not rows:
        raise AssertionError(f"质检单 {qc_no} 没有生成返架任务")
    print(f"返架任务 {rows[0][0]}（状态 {rows[0][1]}，应返 {rows[0][2]} 件）")
    return {"task_no": rows[0][0], "rack_status": rows[0][1], "rack_qty": str(rows[0][2])}


def show_result(ctx) -> dict:
    qc_no = ctx.vars.get("qc_no")
    confirm_no = ctx.vars.get("confirm_no")
    qc = fetch_all("hexin_oms",
                   "select status, biz_confirm, related_defect_confirm_no, related_return_rack_task_no, "
                   "return_rack_status from oms_qc_inspection where qc_order_no = %s", (qc_no,))
    cpjc = fetch_all("hexin_wms",
                     "select execute_status, transfer_demand_no, purchase_dispute_no, transfer_in_warehouse_id "
                     "from wms_defect_in_out_confirm where confirm_no = %s", (confirm_no,))
    out_no = fetch_all("hexin_wms",
                       "select relation_no from wms_defect_in_out_confirm where confirm_no = %s", (confirm_no,))
    out = fetch_all("hexin_wms", "select out_status, return_flag from wms_order_out where out_no = %s",
                    (out_no[0][0],)) if out_no else []
    print("质检单：", qc)
    print("疵品进出确认：", cpjc)
    print("出库单：", out)
    return {}
