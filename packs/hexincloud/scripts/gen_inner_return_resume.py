"""接着已建好的包裹往下跑：设报关模式 → 选物流 → 面单 → 转仓。

用法：python gen_inner_return_resume.py --order-id <omsOrderId> --package-id <id>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain as chain_mod  # noqa: E402
import package_qc_factory as factory  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all  # noqa: E402


def _check(res, stage):
    if not res.ok:
        raise RuntimeError(f"[{stage}] {res.msg}")
    return res.data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--order-id", type=int, required=True)
    ap.add_argument("--package-id", type=int, required=True)
    args = ap.parse_args()

    c = HexinClient()
    c.login(force=True)

    row = fetch_all("hexin_oms",
                    "select package_no, customs_mode from oms_package where id=%s", (args.package_id,))[0]
    pkg_no, customs = row
    print("包裹:", args.package_id, pkg_no, "customs=", customs)
    if not customs:
        _check(c.post("/oms/package/setCustomsMode", [args.package_id], params={"customsMode": "9610"}),
               "设置报关模式")

    ctx = {"packages": [{"id": args.package_id, "package_no": pkg_no}], "external_no": f"IR{args.package_id}"}
    factory._apply_globals()
    factory._select_logistics(c, ctx)
    _check(c.post(f"/oms/package/applyShippingLabel/{args.package_id}"), "获取面单")
    chain_mod.transfer(c, ctx)
    out_no = ctx["packages"][0]["out_no"]
    print("转仓出库单:", out_no)

    rows = fetch_all(
        "hexin_wms",
        "select o.id, o.order_no, o.status, o.plan_id, x.id, x.out_status "
        "from wms_processing_order o join wms_order_out x on x.id=o.out_id "
        "where x.out_no=%s and o.del_flag='0'", (out_no,))
    print("加工单:", rows)


if __name__ == "__main__":
    main()
