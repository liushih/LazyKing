"""浏览器演示的造数/前置脚本：把计划与出库单摆到每个演示节点需要的样子。

用法：
  python demo_ui_prep.py reset  --plan-id 913786588339892281   # 返架后重新拣货，完工 0、已核 0，出库单待核单
  python demo_ui_prep.py finish --plan-id 913786588339892281   # 完工数补到计划数（核单可放行）
  python demo_ui_prep.py reject --plan-id 913786588339892281   # 模拟头程驳回：出库单退回待核单
  python demo_ui_prep.py return --plan-id 913786588339892281   # 建返架任务并打印任务号（供 UI 一键返架）
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain as chain_mod  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import execute, fetch_all  # noqa: E402


def _ctx(plan_id: int):
    row = fetch_all(
        "hexin_wms",
        "select p.plan_no, l.sku, l.plan_qty, x.out_no, x.relation_no "
        "from wms_processing_plan p "
        "join wms_processing_plan_line l on l.plan_id=p.id and l.del_flag='0' "
        "join wms_processing_order o on o.plan_id=p.id and o.del_flag='0' and o.action_type='NEW' "
        "join wms_order_out x on x.id=o.out_id and x.del_flag='0' "
        "where p.id=%s order by l.line_sort, l.id limit 1", (plan_id,))[0]
    plan_no, sku, plan_qty, out_no, package_no = row
    plan_ids = [r[0] for r in fetch_all(
        "hexin_wms", "select id from wms_picking_plan where outbound_order_no=%s and del_flag='0'",
        (out_no,))]
    return plan_no, sku, plan_qty, out_no, package_no, plan_ids


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["reset", "finish", "reject", "return"])
    ap.add_argument("--plan-id", type=int, required=True)
    args = ap.parse_args()

    plan_no, sku, plan_qty, out_no, package_no, plan_ids = _ctx(args.plan_id)
    c = HexinClient()
    c.login(force=True)

    if args.action == "reset":
        execute("hexin_wms",
                "update wms_processing_plan_line set finished_qty=0, checked_qty=0 "
                "where plan_id=%s and del_flag='0'", (args.plan_id,))
        execute("hexin_wms", "update wms_picking_detail set ck_qty=0 where outbound_order_no=%s", (out_no,))
        execute("hexin_wms", "update wms_order_out set out_status='WAIT_PICK' where out_no=%s", (out_no,))
        ctx = {"plan_ids": plan_ids, "packages": [{"package_no": package_no, "out_no": out_no}]}
        chain_mod.bind_and_print(c, ctx)
        chain_mod.complete_pick(c, ctx)
        execute("hexin_wms", "update wms_order_out set out_status='WAIT_CHECK' where out_no=%s", (out_no,))
        print(f"reset ok: 计划 {plan_no} 完工 0 / 已核 0，出库单 {out_no} 待核单")

    elif args.action == "finish":
        execute("hexin_wms",
                "update wms_processing_plan_line set finished_qty=%s where plan_id=%s and del_flag='0'",
                (plan_qty, args.plan_id))
        print(f"finish ok: 计划 {plan_no} 完工 {plan_qty}")

    elif args.action == "reject":
        execute("hexin_wms", "update wms_order_out set out_status='WAIT_CHECK' where out_no=%s", (out_no,))
        print(f"reject ok: 出库单 {out_no} 退回待核单（已核数与 ck_qty 保留）")

    elif args.action == "return":
        execute("hexin_wms", "update wms_order_out set out_status='WAIT_CHECK' where out_no=%s", (out_no,))
        rb = c.post("/wms/pickingPlan/returnRollback",
                    {"planIds": plan_ids, "outboundCategory": "B2C"})
        data = rb.data or {}
        if not data.get("successTaskNos"):
            raise RuntimeError(f"建返架任务失败: {rb.msg} {data}")
        task_no = data["successTaskNos"][0]
        print(f"return ok: 返架任务 {task_no}（出库单 {out_no}），可在返架中心一键返架")


if __name__ == "__main__":
    main()
