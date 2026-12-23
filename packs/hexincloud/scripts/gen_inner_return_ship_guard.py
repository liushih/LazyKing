"""拣货 → 核单扫描，验证库内加工未完成/完工数不足时发货被拦截。

用法：python gen_inner_return_ship_guard.py --out-no WOS26113001002 --package-no BO20261130001007
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain as chain_mod  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all, WAREHOUSE_ID  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-no", required=True)
    ap.add_argument("--package-no", required=True)
    args = ap.parse_args()

    c = HexinClient()
    c.login(force=True)

    plan_ids = [r[0] for r in fetch_all(
        "hexin_wms", "select id from wms_picking_plan where outbound_order_no=%s and del_flag='0'",
        (args.out_no,))]
    print("拣货计划:", plan_ids)
    ctx = {"plan_ids": plan_ids, "packages": [{"package_no": args.package_no, "out_no": args.out_no}]}

    chain_mod.bind_and_print(c, ctx)
    print("拣货单:", ctx["picking_order_nos"])
    chain_mod.complete_pick(c, ctx)

    print("拣货后:", fetch_all(
        "hexin_wms", "select out_no, out_status from wms_order_out where out_no=%s", (args.out_no,)))

    print("\n=== 核单扫描包裹（预期被库内加工完工数拦住）===")
    r = c.post("/wms/checkTask/scanPackage",
               {"packageNo": args.package_no, "warehouseId": WAREHOUSE_ID, "logisticsTypeId": None})
    print("code=", r.code, "msg=", r.msg)
    print(json.dumps(r.data, ensure_ascii=False, default=str)[:800])


if __name__ == "__main__":
    main()
