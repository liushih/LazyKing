"""反向回归：普通 B2D（无加工单）缺货补拣完成后不得自动建质检单。

用法：
  python reverse_plain_b2d.py prep --order-id <待审单> --sku <SKU> --sku-id <id> --qty 5 --picked 3
  python reverse_plain_b2d.py refill
  python reverse_plain_b2d.py continue
  python reverse_plain_b2d.py repick
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import b2d_repick_qc_verify as m
import chain
from hexin_client import HexinClient
from probe_step import execute, fetch_all
from _project_paths import workspace_scripts_dir

STATE_FILE = workspace_scripts_dir() / "reverse_plain_b2d_state.json"


def load_state() -> dict:
    return json.loads(STATE_FILE.read_text(encoding="utf-8")) if STATE_FILE.exists() else {}


def save_state(s: dict) -> None:
    STATE_FILE.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")


def cmd_prep(args) -> None:
    m._apply_globals(args.sku, args.sku_id, args.sku_name)
    c = HexinClient()
    c.login()
    rows = fetch_all("hexin_oms", "select id, order_no, order_status from oms_order where id=%s", (args.order_id,))
    if not rows or rows[0][2] != "wait_review":
        raise RuntimeError(f"订单不可用：{rows}")
    order_id, order_no = rows[0][0], rows[0][1]
    execute("hexin_oms", "update oms_order set fulfillment_type='b_to_d' where id=%s and order_status='wait_review'", (order_id,))
    execute("hexin_oms",
            "update oms_order_item set sys_sku=%s, sys_sku_id=%s, sys_sku_name=%s, order_qty=%s, "
            "pending_ship_qty=%s where order_id=%s and del_flag='0'",
            (args.sku, args.sku_id, args.sku_name, args.qty, args.qty, order_id))
    items = fetch_all("hexin_oms", "select id, order_qty, pending_ship_qty from oms_order_item "
                                  "where order_id=%s and del_flag='0'", (order_id,))
    if not items:
        raise RuntimeError("订单没有商品行")
    pkgs = [[{"orderItemId": row[0], "planShipQty": args.qty}] for row in items]
    res = c.post("/oms/order/generatePackage", {
        "orderId": order_id, "dispatchType": "manual", "packages": pkgs, "warehouseId": m.WAREHOUSE_ID,
    })
    if not res.ok:
        raise RuntimeError(f"[生成包裹] {res.msg}")
    prows = fetch_all("hexin_oms", "select id, package_no, coalesce(customs_mode,'') from oms_package "
                                   "where order_id=%s and del_flag='0' order by create_time desc", (order_id,))
    if not prows:
        raise RuntimeError("生成包裹后查不到")
    pkg_id, pkg_no, customs = prows[0]
    if not customs:
        r = c.post("/oms/package/setCustomsMode", [pkg_id], params={"customsMode": "9610"})
        print("报关模式", r.ok, r.msg)
    m.select_any_logistics(c, pkg_id)
    ctx = {"external_no": "REV" + time.strftime("%m%d%H%M%S"),
           "packages": [{"id": pkg_id, "package_no": pkg_no}]}
    chain.transfer(c, ctx)
    out_no = ctx["packages"][0]["out_no"]
    chain.bind_and_print(c, ctx)
    pick_no = ctx["picking_order_nos"][0]
    details = fetch_all("hexin_wms",
                        "select outbound_order_no, picking_sku, operation_qty, inventory_id, loc_id "
                        "from wms_picking_detail where picking_order_no=%s and del_flag='0'", (pick_no,))
    body = {"orders": [{"pickingOrderNo": pick_no, "details": [
        {"outboundOrderNo": d[0], "pickingSku": d[1],
         "operationQty": min(int(d[2]), args.picked), "inventoryId": d[3], "locId": d[4]}
        for d in details]}]}
    r = c.post("/wms/pickList/completePick", body)
    print("部分拣货", r.ok, r.msg)
    if not r.ok:
        raise RuntimeError(f"[部分拣货] {r.msg}")
    time.sleep(2)
    out = m.outbound_of(out_no)
    shortage = fetch_all("hexin_wms",
                         "select id, sku, qty, status from wms_pick_shortage "
                         "where outbound_order_no=%s and del_flag='0'", (out_no,))
    print("出库", out, "缺货", shortage)
    state = {"order_id": order_id, "order_no": order_no, "sku": args.sku, "sku_id": args.sku_id,
             "sku_name": args.sku_name, "package_id": pkg_id, "package_no": pkg_no,
             "out_no": out_no, "out_id": out[0], "picking_no": pick_no, "picked": args.picked}
    save_state(state)
    print(json.dumps(state, ensure_ascii=False, indent=2))


def _swap_state(fn):
    """把主验证脚本的运行态临时切到反向场景，复用 refill-count 等实现。"""
    def inner(args):
        s = load_state()
        m.STATE_FILE.write_text(json.dumps({**s, "defect": 0}, ensure_ascii=False), encoding="utf-8")
        try:
            fn(args)
        finally:
            pass
    return inner


def cmd_continue(args) -> None:
    s = load_state()
    c = HexinClient()
    c.login()
    r = c.post(f"/oms/package/{s['package_id']}/b2dWaitBizConfirm", {"action": "CONTINUE"})
    print("继续发货", r.ok, r.msg, json.dumps(r.data, ensure_ascii=False, default=str)[:200])
    if not r.ok:
        raise RuntimeError(f"[继续发货] {r.msg}")
    rows = _wait(lambda: fetch_all("hexin_wms",
                                   "select picking_order_no, biz_order_no, picking_status, total_qty "
                                   "from wms_picking_order where biz_order_no=%s",
                                   (s["out_no"] + ":b2d-repick",)))
    print("补拣单", rows)
    s["repick_no"] = rows[0][0]
    save_state(s)


def _wait(fn, timeout: int = 60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        rows = fn()
        if rows:
            return rows
        time.sleep(2)
    raise RuntimeError("等待超时")


def cmd_refill(args) -> None:
    s = load_state()
    c = HexinClient()
    c.login()
    shortage = fetch_all("hexin_wms",
                         "select id, sku, qty from wms_pick_shortage where outbound_order_no=%s "
                         "and status='OPEN' and del_flag='0'", (s["out_no"],))
    if not shortage:
        raise RuntimeError("没有待复核缺货")
    need = sum(int(r[2]) for r in shortage)
    res = c.post("/wms/lackAbnormal/createCount", {"warehouseId": m.WAREHOUSE_ID,
                                                   "ids": [r[0] for r in shortage], "counterIds": "1"})
    if not res.ok:
        raise RuntimeError(f"[开盘点] {res.msg}")
    count_id = int(res.data["id"])
    details = fetch_all("hexin_wms",
                        "select id, qty_available_snapshot from wms_inventory_count_detail "
                        "where count_id=%s and del_flag='0' order by id", (count_id,))
    remaining, lines = need, []
    for did, snap in details:
        add = remaining if remaining > 0 else 0
        remaining -= add
        lines.append({"detailId": did, "qtyActual": float(snap) + add})
    if remaining > 0:
        lines[0]["qtyActual"] += remaining
    for step, resp in (
        ("实盘", c.post(f"/wms/inventoryCount/{count_id}/detail/save", {"lines": lines})),
        ("提交盈亏", c.put(f"/wms/inventoryCount/{count_id}/submitConfirm")),
        ("确认盈亏", c.post(f"/wms/inventoryCount/{count_id}/confirm", {"lines": []})),
    ):
        print(step, resp.ok, resp.msg)
        if not resp.ok:
            raise RuntimeError(f"[{step}] {resp.msg}")
    row = _wait(lambda: [o for o in [m.outbound_of(s["out_no"])] if o and o[2] == "WAIT_CONFIRM"])
    print("出库", row)
    print("包裹", fetch_all("hexin_oms", "select wait_biz_confirm from oms_package where package_no=%s",
                         (s["package_no"],)))


def cmd_repick(args) -> None:
    s = load_state()
    c = HexinClient()
    m._apply_globals(s["sku"], s["sku_id"], s["sku_name"])
    pick_no = s["repick_no"]
    details = fetch_all("hexin_wms",
                        "select outbound_order_no, picking_sku, operation_qty, inventory_id, loc_id "
                        "from wms_picking_detail where picking_order_no=%s and del_flag='0'", (pick_no,))
    body = {"orders": [{"pickingOrderNo": pick_no, "details": [
        {"outboundOrderNo": d[0], "pickingSku": d[1], "operationQty": int(d[2]),
         "inventoryId": d[3], "locId": d[4]} for d in details]}]}
    r = c.post("/wms/pickList/completePick", body)
    print("补拣完成", r.ok, r.msg)
    if not r.ok:
        raise RuntimeError(f"[补拣完成] {r.msg}")
    time.sleep(3)
    print("出库", m.outbound_of(s["out_no"]))
    print("质检单", fetch_all("hexin_oms",
                          "select id, qc_order_no, status, inspection_category, order_qty, source_doc_no, "
                          "related_picking_order_no from oms_qc_inspection where source_doc_no=%s order by id",
                          (s["out_no"],)))
    print("加工单", fetch_all("hexin_wms",
                          "select id, order_no from wms_processing_order where out_id=%s and del_flag='0'",
                          (s["out_id"],)))


def main() -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("prep")
    a.add_argument("--order-id", type=int, required=True)
    a.add_argument("--sku", required=True)
    a.add_argument("--sku-id", type=int, required=True)
    a.add_argument("--sku-name", default="")
    a.add_argument("--qty", type=int, default=5)
    a.add_argument("--picked", type=int, default=3)
    sub.add_parser("refill")
    sub.add_parser("continue")
    sub.add_parser("repick")
    args = p.parse_args()
    {"prep": cmd_prep, "refill": cmd_refill, "continue": cmd_continue, "repick": cmd_repick}[args.cmd](args)


if __name__ == "__main__":
    main()
