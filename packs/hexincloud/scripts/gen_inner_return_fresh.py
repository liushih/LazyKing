"""dev 造一条干净的「B2C 订单 + 库内加工」链路：建单 → 审批 → 建加工计划 → 转仓。

加工计划提交时会自己建包裹与出库单，这里只负责把它转到本仓、生成加工单。

用法：python gen_inner_return_fresh.py --qty 2 [--sku SY220002-GY1-4XL-2]
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain as chain_mod  # noqa: E402
import chain_b2c  # noqa: E402
import package_qc_factory as factory  # noqa: E402
import probe_step  # noqa: E402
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
    ap.add_argument("--sku", default="SY220002-GY1-4XL-2")
    ap.add_argument("--qty", type=int, default=2)
    args = ap.parse_args()

    # 建单用的是 probe_step 里的模块级 SKU 常量
    sku_row = fetch_all(
        "hexin_masterdata",
        "select id, sku from md_sku where sku=%s and del_flag='0' limit 1",
        (args.sku,))
    name_rows = fetch_all(
        "hexin_wms",
        "select sku_name from wms_inventory_summary where sku=%s and sku_name is not null limit 1",
        (args.sku,))
    if not sku_row:
        raise RuntimeError(f"SKU {args.sku} 不存在")
    sku_id, sku = sku_row[0]
    sku_name = name_rows[0][0] if name_rows else sku
    probe_step.SKU_ID, probe_step.SKU, probe_step.SKU_NAME = int(sku_id), sku, sku_name
    chain_b2c.SKU_ID, chain_b2c.SKU, chain_b2c.SKU_NAME = int(sku_id), sku, sku_name

    c = HexinClient()
    c.login(force=True)

    external_no = f"IR{uuid.uuid4().hex[:10].upper()}"
    ctx = chain_b2c.create_order(c, external_no)
    print("订单:", ctx)
    chain_mod.approve_order(c, ctx)

    # 建库内加工计划（无加工前/后质检），提交即建包裹与出库单
    body = {
        "orderId": ctx["order_id"],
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
    print("加工计划:", json.dumps(created, ensure_ascii=False))
    plan_id = int(created["planId"])
    _check(c.post("/wms/processingPlan/approve", {"ids": [plan_id]}), "审核计划")

    pkg_rows = fetch_all(
        "hexin_oms",
        "select id, package_no, customs_mode from oms_package where order_id=%s and del_flag='0' "
        "order by create_time desc", (ctx["order_id"],))
    if not pkg_rows:
        raise RuntimeError("创建加工计划后没有生成包裹")
    pkg_id, pkg_no, customs = pkg_rows[0]
    print("包裹:", pkg_id, pkg_no, "customs=", customs)

    pctx = {"packages": [{"id": pkg_id, "package_no": pkg_no}], "external_no": ctx["external_no"]}
    factory._apply_globals()
    if not customs:
        _check(c.post("/oms/package/setCustomsMode", [pkg_id], params={"customsMode": "B2C"}),
               "设置报关模式")
    factory._select_logistics(c, pctx)
    _check(c.post(f"/oms/package/applyShippingLabel/{pkg_id}"), "获取面单")
    chain_mod.transfer(c, pctx)
    out_no = pctx["packages"][0]["out_no"]
    print("转仓出库单:", out_no)

    ord_rows = fetch_all(
        "hexin_wms",
        "select o.id, o.order_no, o.status, o.plan_id, x.id, x.out_status "
        "from wms_processing_order o join wms_order_out x on x.id=o.out_id "
        "where x.out_no=%s and o.del_flag='0'", (out_no,))
    if not ord_rows:
        raise RuntimeError(f"转仓后没有生成加工单: {out_no}")
    order_id, order_no, status, plan_id_db, out_id, out_status = ord_rows[0]
    print("加工单:", order_id, order_no, "status=", status, "out_status=", out_status)

    result = {"planId": plan_id, "planNo": created.get("planNo"),
              "packageId": pkg_id, "outNo": out_no, "outId": out_id,
              "orderId": order_id, "orderNo": order_no, "sku": args.sku,
              "qty": args.qty, "omsOrderId": ctx["order_id"]}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
