"""REM-06/07 复测第二组：B2D 包裹质检补拣单本身走回退。

用法：python repick_pick_rollback_verify.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain  # noqa: E402
import package_qc_demo_prep as prep  # noqa: E402
import qc_chain  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all  # noqa: E402


def ok(res, stage):
    if not res.ok:
        raise RuntimeError(f"[{stage}] {res.msg}")
    return res.data


def main() -> None:
    prep.factory._apply_globals()
    client = prep._client()

    info = prep.prepare_b2d_repick(type("Ctx", (), {"vars": {}})())
    print("准备:", info)
    order_row = fetch_all("hexin_oms", "select id, order_status from oms_order where order_no=%s", (info["order_no"],))[0]
    order_id, order_status = int(order_row[0]), order_row[1]
    if order_status == "wait_review":
        chain.approve_order(client, {"order_id": order_id})
    package_id = fetch_all("hexin_oms", "select id from oms_package where package_no=%s", (info["package_no"],))[0][0]
    req = client.post("/oms/packageQc/requirement", {
        "packageId": package_id, "needQc": True, "inspectionCategory": "pkg_normal",
        "execution": "full_inspection", "remark": "REM复测", "transferred": False, "shortage": False})
    if not req.ok:
        raise RuntimeError(f"[质检要求] {req.msg}")
    ctx = {"packages": [{"id": package_id, "package_no": info["package_no"]}]}
    chain.transfer(client, ctx)
    out_no = ctx["packages"][0]["out_no"]
    out_id = fetch_all("hexin_wms", "select id from wms_order_out where out_no=%s", (out_no,))[0][0]
    print("出库:", out_no, out_id)

    plan_ids = chain._plan_ids(ctx)
    chain.bind_and_print(client, ctx)
    pick_nos = fetch_all(
        "hexin_wms",
        "select distinct picking_order_no from wms_picking_detail where outbound_order_no=%s", (out_no,))
    ctx["picking_order_nos"] = [pick_nos[0][0]]
    chain.complete_pick(client, ctx)
    print("拣货完成:", ctx["picking_order_nos"])

    qc_id = int(ok(client.post("/oms/packageQc/notify", params={"outboundId": out_id}), "通知质检"))
    print("质检单:", fetch_all("hexin_oms", "select qc_order_no,status from oms_qc_inspection where id=%s", (qc_id,)))

    qc_chain.cmd_assign(client, type("A", (), {"qc": qc_id})())
    qc_chain.cmd_fail(client, type("A", (), {"qc": qc_id, "defect_qty": 1, "category": "other"})())
    qc_chain.cmd_bind(client, type("A", (), {"qc": qc_id, "supplier": 5471})())
    qc_chain.cmd_warehouse(client, type("A", (), {"qc": qc_id})())

    qc_no = fetch_all("hexin_oms", "select qc_order_no,status from oms_qc_inspection where id=%s", (qc_id,))[0]
    print("仓储确认后质检单:", qc_no)
    repick = fetch_all(
        "hexin_wms",
        "select id,picking_order_no,picking_status,list_snap_package_nos from wms_picking_order "
        "where biz_order_no=%s", (qc_no[0] + ":pkg-repick",))
    print("补拣单:", repick)
    if not repick:
        raise SystemExit("没有生成补拣单，流程与预期不符，先人工看质检单状态")

    print("取消前预占:", fetch_all("hexin_wms",
        "select id,planned_qty,actual_qty,preoccupy_status from wms_preoccupy_detail where package_no=%s and del_flag='0' order by id",
        (info["package_no"],)))
    before = fetch_all("hexin_wms",
        "select qty_available,qty_allocated from wms_inventory_summary where warehouse_id=565 and sku=%s", (info["sku"],))
    print("取消前库存:", before)

    rid = repick[0][0]
    r = ok(client.post("/wms/pickList/returnRollback", {"pickingOrderIds": [rid]}), "回退补拣单")
    print("回退结果:", json.dumps(r, ensure_ascii=False))

    print("补拣单:", fetch_all("hexin_wms",
        "select picking_order_no,picking_status from wms_picking_order where id=%s", (rid,)))
    print("补拣明细:", fetch_all("hexin_wms",
        "select picking_sku,operation_qty,picked_qty,picking_status from wms_picking_detail where picking_order_no=%s", (repick[0][1],)))
    print("关联行:", fetch_all("hexin_wms",
        "select plan_id,picking_order_no,del_flag from wms_picking_plan_order where picking_order_no=%s", (repick[0][1],)))
    print("取消后库存:", fetch_all("hexin_wms",
        "select qty_available,qty_allocated from wms_inventory_summary where warehouse_id=565 and sku=%s", (info["sku"],)))
    print("预占:", fetch_all("hexin_wms",
        "select package_no,sku,actual_qty,preoccupy_status from wms_preoccupy_detail where package_no=%s and del_flag='0'",
        (info["package_no"],)))
    print("出库:", fetch_all("hexin_wms", "select out_no,out_status from wms_order_out where id=%s", (out_id,)))


if __name__ == "__main__":
    main()
