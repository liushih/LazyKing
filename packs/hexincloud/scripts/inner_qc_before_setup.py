"""库内加工前质检回归：把已审核的库内加工包裹转仓并拣完，产出待核单出库。

用法：
  python inner_qc_before_setup.py create --order-id <id> [--sku ...] [--qty 3]
  python inner_qc_before_setup.py transfer --package-id <id>
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain  # noqa: E402
import package_qc_factory as factory  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all  # noqa: E402

WAREHOUSE_ID = 565
TYPE_ID = 908297096560525375
USER_ID = 1
FILE_OSS_ID = 913758998879203404


def _check(res, stage):
    if not res.ok:
        raise RuntimeError(f"[{stage}] {res.msg}")
    return res.data


def create(args) -> None:
    c = HexinClient()
    c.login()
    body = {
        "orderId": args.order_id,
        "mode": args.mode,
        "warehouseId": args.warehouse_id,
        "typeIds": [TYPE_ID],
        "salesmanId": USER_ID,
        "customizerId": USER_ID,
        "customerBrandFlag": "N",
        "processRemark": "库内加工前质检回归",
        "qcBeforeRequired": "Y",
        "qcBeforeMethod": args.qc_before_method,
        "qcBeforeRemark": "库内前检回归",
        "qcAfterRequired": "N",
        "lines": [{"sku": args.sku, "planQty": args.qty}],
        "files": [{"ossId": FILE_OSS_ID}],
        "requestNo": f"inner-qc-before-{uuid.uuid4().hex[:12]}",
        "submit": True,
    }
    created = _check(c.post("/oms/order/processingPlan", body), "创建加工计划")
    print(json.dumps(created, ensure_ascii=False))
    _check(c.post("/wms/processingPlan/approve", {"ids": [created["planId"]]}), "审核计划")
    print("plan approved:", created["planNo"])


def transfer(args) -> None:
    c = HexinClient()
    c.login()
    rows = fetch_all("hexin_oms", "select package_no from oms_package where id=%s", (args.package_id,))
    ctx = {"packages": [{"id": args.package_id, "package_no": rows[0][0]}],
           "external_no": f"INNERQC{args.package_id}"}

    factory._apply_globals()
    customs = fetch_all("hexin_oms", "select coalesce(customs_mode,'') from oms_package where id=%s",
                        (args.package_id,))[0][0]
    if not customs:
        # 订单没带报关方式时包裹报关模式为空，选物流匹配接口会报「报关模式为空」；
        # 用业务接口补一个，不改库
        _check(c.post("/oms/package/setCustomsMode", [args.package_id],
                      params={"customsMode": args.customs_mode}), "设置报关模式")
    factory._select_logistics(c, ctx)
    _check(c.post(f"/oms/package/applyShippingLabel/{args.package_id}"), "获取面单")
    chain.transfer(c, ctx)
    chain.bind_and_print(c, ctx)
    chain.complete_pick(c, ctx)

    out_no = ctx["packages"][0]["out_no"]
    out = fetch_all(
        "hexin_wms",
        "select id, out_no, out_type, out_status from wms_order_out where out_no=%s",
        (out_no,),
    )[0]
    print(json.dumps({"outboundId": out[0], "outboundNo": out[1],
                      "outType": out[2], "status": out[3]}, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    c1 = sub.add_parser("create")
    c1.add_argument("--order-id", type=int, required=True)
    c1.add_argument("--sku", default="MT200277-BE1s-XL/XXL")
    c1.add_argument("--qty", type=int, default=3)
    c1.add_argument("--warehouse-id", type=int, default=WAREHOUSE_ID)
    c1.add_argument("--mode", default="INNER")
    c1.add_argument("--factory-id", type=int, default=20)
    c1.add_argument("--qc-before-method", default="full_inspection")
    c2 = sub.add_parser("transfer")
    c2.add_argument("--package-id", type=int, required=True)
    c2.add_argument("--customs-mode", default="9610")
    args = parser.parse_args()
    create(args) if args.cmd == "create" else transfer(args)


if __name__ == "__main__":
    main()
