"""在 dev 造一条干净的包裹转仓链路，跑「提交加工 → 回货 → 加工完成 → 计划完成」。

用法：python gen_inner_return_chain.py --order-id <id> --sku <sku> --qty 2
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--order-id", type=int, required=True)
    ap.add_argument("--sku", required=True)
    ap.add_argument("--qty", type=int, default=2)
    args = ap.parse_args()

    c = HexinClient()
    c.login(force=True)

    # 1) 订单上创建库内加工计划：不要求加工前/后质检，避免被质检门禁挡住
    body = {
        "orderId": args.order_id,
        "mode": "INNER",
        "warehouseId": WAREHOUSE_ID,
        "typeIds": [TYPE_ID],
        "salesmanId": USER_ID,
        "customizerId": USER_ID,
        "customerBrandFlag": "N",
        "processRemark": "包裹转仓回货链路验证",
        "qcBeforeRequired": "N",
        "qcAfterRequired": "N",
        "lines": [{"sku": args.sku, "planQty": args.qty}],
        "files": [{"ossId": FILE_OSS_ID}],
        "requestNo": f"inner-return-{uuid.uuid4().hex[:12]}",
        "submit": True,
    }
    created = _check(c.post("/oms/order/processingPlan", body), "创建加工计划")
    print("创建加工计划:", json.dumps(created, ensure_ascii=False))
    plan_id = int(created["planId"])
    _check(c.post("/wms/processingPlan/approve", {"ids": [plan_id]}), "审核计划")

    # 2) 找出这张计划对应的包裹，转仓
    pkg_rows = fetch_all(
        "hexin_oms",
        "select id, package_no from oms_package where order_id=%s and del_flag='0' "
        "order by create_time desc limit 1", (args.order_id,))
    if not pkg_rows:
        raise RuntimeError("创建加工计划后没有生成包裹")
    pkg_id, pkg_no = pkg_rows[0]
    print("包裹:", pkg_id, pkg_no)

    ctx = {"packages": [{"id": pkg_id, "package_no": pkg_no}], "external_no": f"IR{pkg_id}"}
    factory._apply_globals()
    customs = fetch_all("hexin_oms",
                        "select coalesce(customs_mode,'') from oms_package where id=%s", (pkg_id,))[0][0]
    if not customs:
        _check(c.post("/oms/package/setCustomsMode", [pkg_id], params={"customsMode": "9610"}),
               "设置报关模式")
    factory._select_logistics(c, ctx)
    _check(c.post(f"/oms/package/applyShippingLabel/{pkg_id}"), "获取面单")
    chain.transfer(c, ctx)
    out_no = ctx["packages"][0]["out_no"]
    print("转仓出库单:", out_no)

    # 3) 确认加工单已生成
    ord_rows = fetch_all(
        "hexin_wms",
        "select o.id, o.order_no, o.status, o.plan_id, x.out_status "
        "from wms_processing_order o join wms_order_out x on x.id=o.out_id "
        "where x.out_no=%s and o.del_flag='0'", (out_no,))
    if not ord_rows:
        raise RuntimeError(f"转仓后没有生成加工单: {out_no}")
    order_id, order_no, status, plan_id_db, out_status = ord_rows[0]
    print("加工单:", order_id, order_no, "status=", status, "out_status=", out_status)

    print(json.dumps({"planId": plan_id, "planNo": created.get("planNo"),
                      "packageId": pkg_id, "outNo": out_no,
                      "orderId": order_id, "orderNo": order_no, "sku": args.sku,
                      "qty": args.qty}, ensure_ascii=False))


if __name__ == "__main__":
    main()
