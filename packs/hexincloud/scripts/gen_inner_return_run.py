"""对已建好的库内加工单跑：提交加工 → 回货登记 → 加工完成，并打印计划和单据状态。

用法：
  python gen_inner_return_run.py --order-id <wmsOrderId> --sku <sku> --qty 2
  python gen_inner_return_run.py ... --stop return     只跑到回货登记
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all  # noqa: E402


def show(tag, res):
    print(f"--- {tag} --- code={res.code} msg={res.msg}")
    d = res.data
    if isinstance(d, dict):
        print("  successIds:", d.get("successIds"))
        for f in (d.get("failures") or [])[:5]:
            print("    fail:", json.dumps(f, ensure_ascii=False))
    return res.code == 200


def dump(order_id, plan_id):
    rows = fetch_all(
        "hexin_wms",
        "select id, order_no, status, plan_id, out_id, inner_finish_time "
        "from wms_processing_order where id=%s", (order_id,))
    print("加工单:", rows)
    lines = fetch_all(
        "hexin_wms",
        "select sku, ship_qty, picked_qty, submit_qty, return_qty, return_abnormal_qty, "
        "finish_qty, inner_finish_qty from wms_processing_order_line "
        "where order_id=%s and del_flag='0'", (order_id,))
    print("加工单行:", lines)
    plans = fetch_all(
        "hexin_wms",
        "select id, plan_no, mode, status from wms_processing_plan where id=%s", (plan_id,))
    print("计划:", plans)
    plines = fetch_all(
        "hexin_wms",
        "select sku, plan_qty, finished_qty, finished_defect_qty from wms_processing_plan_line "
        "where plan_id=%s and del_flag='0'", (plan_id,))
    print("计划行:", plines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--order-id", type=int, required=True)
    ap.add_argument("--sku", required=True)
    ap.add_argument("--qty", type=int, required=True)
    ap.add_argument("--stop", default="")
    args = ap.parse_args()

    c = HexinClient()
    c.login(force=True)

    plan_id = fetch_all("hexin_wms", "select plan_id from wms_processing_order where id=%s", (args.order_id,))[0][0]
    print("plan_id", plan_id)
    dump(args.order_id, plan_id)

    print("\n=== 提交加工 ===")
    show("submit", c.post("/wms/processingOrder/submit",
                          [{"orderId": args.order_id,
                            "handlerId": 1, "handlerPhone": "13800138000",
                            "lines": [{"sku": args.sku, "qty": args.qty}]}]))
    dump(args.order_id, plan_id)

    print("\n=== 回货登记 ===")
    show("return", c.post("/wms/processingOrder/return",
                          [{"orderId": args.order_id, "remark": "包裹转仓回货验证",
                            "lines": [{"sku": args.sku, "qty": args.qty, "abnormalQty": 0}]}]))
    dump(args.order_id, plan_id)
    if args.stop == "return":
        return

    print("\n=== 加工完成 ===")
    show("finish", c.post("/wms/processingOrder/finish", [args.order_id]))
    dump(args.order_id, plan_id)


if __name__ == "__main__":
    main()
