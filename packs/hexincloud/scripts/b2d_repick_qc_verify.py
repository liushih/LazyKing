"""B2D + 库内加工 + 加工前质检：缺货补拣完成后自动重检（QA2）验证。

用法（dev）：
  python b2d_repick_qc_verify.py prep --sku MT220067-BN5-5XL --sku-id 257935 --qty 10 --defect 4
  python b2d_repick_qc_verify.py state
  python b2d_repick_qc_verify.py qc
  python b2d_repick_qc_verify.py refill
  python b2d_repick_qc_verify.py continue
  python b2d_repick_qc_verify.py repick
  python b2d_repick_qc_verify.py gate
  python b2d_repick_qc_verify.py complete-qa
  python b2d_repick_qc_verify.py gate
  python b2d_repick_qc_verify.py assert
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain  # noqa: E402
import qc_chain  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import execute, fetch_all  # noqa: E402
from _project_paths import workspace_scripts_dir

STATE_FILE = workspace_scripts_dir() / "b2d_repick_verify_state.json"
WAREHOUSE_ID = 565
TYPE_ID = 908297096560525375
OSS_ID = 910206133510230105
SUPPLIER_ID = 5471
USER_ID = 1


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def dump(payload) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _apply_globals(sku: str, sku_id: int, sku_name: str) -> None:
    for name, value in (("SKU_ID", sku_id), ("SKU", sku), ("SKU_NAME", sku_name),
                        ("WAREHOUSE_ID", WAREHOUSE_ID)):
        if hasattr(chain, name):
            setattr(chain, name, value)


def _client() -> HexinClient:
    c = HexinClient()
    c.login()
    return c


def _wait(desc: str, fn, timeout: int = 60, interval: float = 2.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(interval)
    raise RuntimeError(f"等待超时：{desc}，最后结果 {last}")


def outbound_of(out_no: str):
    rows = fetch_all("hexin_wms",
                     "select id, out_no, out_status, warehouse_id from wms_order_out where out_no=%s",
                     (out_no,))
    return rows[0] if rows else None


def processing_order_of(out_id: int):
    rows = fetch_all("hexin_wms",
                     "select id, order_no, status, out_id, out_no from wms_processing_order "
                     "where out_id=%s and action_type='NEW'", (out_id,))
    return rows[0] if rows else None


def inventory_row(sku: str):
    return fetch_all("hexin_wms",
                     "select coalesce(sum(qty_available),0), coalesce(sum(qty_allocated),0), "
                     "coalesce(sum(qty_picked),0) from wms_inventory_summary "
                     "where warehouse_id=%s and sku=%s and del_flag='0'", (WAREHOUSE_ID, sku))


def _logistics_candidates(c: HexinClient, package_id: int) -> list[dict]:
    row = fetch_all(
        "hexin_oms",
        "select warehouse_id, customs_mode, platform_id, country_code, store_id, revenue_company_id "
        "from oms_package where id=%s",
        (package_id,),
    )[0]
    attrs_rows = fetch_all(
        "hexin_oms",
        "select distinct sys_sku_logistics_attr from oms_package_sku where package_id=%s",
        (package_id,),
    )
    attrs = ",".join(sorted({a.strip() for (a,) in attrs_rows if a and a.strip()}))
    from hexin_client import BASE_URL
    resp = c.session.get(
        f"{BASE_URL}/masterdata/logisticsType/match",
        params={
            "warehouseId": str(row[0]), "customsClearanceModel": row[1],
            "sysSkuLogisticsAttrs": attrs, "platformId": str(row[2]),
            "countryCode": row[3], "storeId": str(row[4]),
            "revenueCompanyId": str(row[5]), "pageNum": 1, "pageSize": 200,
        },
        headers=c._headers(), timeout=60,
    )
    return [r for r in (resp.json().get("rows") or [])
            if str(r.get("isGroupPackage", "")).upper() != "Y"]


def force_set_logistics(c: HexinClient, package_id: int, item: dict) -> bool:
    """dev 选物流接口的承运商回查 Dubbo 报错时，先落物流字段再以「未变更」方式重试。"""
    from hexin_client import BASE_URL
    resp = c.session.get(f"{BASE_URL}/masterdata/logisticsType/{item['id']}",
                         headers=c._headers(), timeout=30)
    detail = resp.json().get("data") or {}
    method = detail.get("typeName") or item.get("typeName")
    carrier = detail.get("companyName")
    execute("hexin_oms",
            "update oms_package set logistics_type_id=%s, logistics_method=%s, carrier_name=%s "
            "where id=%s and package_status='pkg_pending'",
            (item["id"], method, carrier, package_id))
    res = c.post("/oms/package/selectLogisticsMethod", {
        "id": package_id, "logisticsTypeId": item["id"],
        "logisticsMethod": method, "fetchTrackingNo": False,
    })
    print("  预置物流后重试", item["id"], res.ok, res.msg)
    return res.ok


def select_any_logistics(c: HexinClient, package_id: int, prefer_b2d: bool = True) -> dict:
    rows = _logistics_candidates(c, package_id)
    if prefer_b2d:
        rows = sorted(rows, key=lambda r: 0 if str(r.get("isB2d", "")).upper() == "Y" else 1)
    last = None
    for item in rows:
        res = c.post("/oms/package/selectLogisticsMethod", {
            "id": package_id, "logisticsTypeId": item["id"],
            "logisticsMethod": item.get("typeName"), "fetchTrackingNo": False,
        })
        if not res.ok and "RPC" in (res.msg or ""):
            if force_set_logistics(c, package_id, item):
                print("选用物流(预置)", item["id"], item.get("typeName"),
                      "isB2d=", item.get("isB2d"))
                return item
        if res.ok:
            print("选用物流", item["id"], item.get("typeName"),
                  "isB2d=", item.get("isB2d"))
            return item
        print("  跳过", item["id"], "isB2d=", item.get("isB2d"), "->", res.msg)
        last = f"{item['id']}:{res.msg}"
    raise RuntimeError(f"没有可选物流方式：{last}")


def cmd_prep(args) -> None:
    sku, sku_id, sku_name = args.sku, args.sku_id, args.sku_name
    _apply_globals(sku, sku_id, sku_name)
    c = _client()
    if args.order_id:
        rows = fetch_all("hexin_oms",
                         "select id, order_no, order_status, fulfillment_type from oms_order where id=%s",
                         (args.order_id,))
        if not rows:
            raise RuntimeError(f"订单不存在：{args.order_id}")
        order_id, order_no, status, _ = rows[0]
        if status != "wait_review":
            raise RuntimeError(f"订单 {order_no} 不是待审单：{status}")
        ctx = {"order_id": order_id, "order_no": order_no}
        # 测试数据准备：已有平台单改 B2D 发货 + 目标 SKU 数量
        execute("hexin_oms", "update oms_order set fulfillment_type='b_to_d' where id=%s "
                             "and order_status='wait_review'", (order_id,))
        execute("hexin_oms",
                "update oms_order_item set sys_sku=%s, sys_sku_id=%s, sys_sku_name=%s, "
                "order_qty=%s, pending_ship_qty=%s where order_id=%s and del_flag='0'",
                (sku, sku_id, sku_name, args.qty, args.qty, order_id))
        print("复用订单", order_no, "id", order_id)
    else:
        ext = "B2DQC" + datetime.now().strftime("%m%d%H%M%S")
        ctx = {"external_no": ext}
        ctx.update(chain.create_order(c, ext))
        order_id = ctx["order_id"]
        execute("hexin_oms",
                "update oms_order_item set order_qty=%s, pending_ship_qty=%s where order_id=%s and del_flag='0'",
                (args.qty, args.qty, order_id))
        execute("hexin_oms", "update oms_order set total_amount=total_amount*%s where id=%s",
                (args.qty, order_id))
        chain.approve_order(c, ctx)
        _wait("订单进入待审单", lambda: fetch_all(
            "hexin_oms", "select order_status from oms_order where id=%s", (order_id,)
        )[0][0] == "wait_review", timeout=60)
        print("订单", ctx["order_no"], "id", order_id)

    res = c.post("/oms/order/processingPlan", {
        "orderId": order_id,
        "submit": True,
        "requestNo": str(uuid.uuid4()),
        "mode": "INNER",
        "warehouseId": WAREHOUSE_ID,
        "typeIds": [TYPE_ID],
        "salesmanId": USER_ID,
        "customizerId": USER_ID,
        "qcBeforeRequired": "Y",
        "qcBeforeMethod": "full_inspection",
        "qcBeforeType": "pkg_before",
        "qcBeforeRemark": "B2D补拣重检验证-加工前质检",
        "files": [{"ossId": OSS_ID}],
        "lines": [{"sku": sku, "planQty": args.qty}],
    })
    if not res.ok:
        raise RuntimeError(f"[建加工计划] {res.msg}")
    plan = res.data or {}
    plan_id, plan_no = plan.get("planId") or plan.get("id"), plan.get("planNo")
    package_id, package_no = plan.get("packageId"), plan.get("packageNo")
    print("加工计划", plan_no, plan_id, "包裹", package_no, package_id)
    dump(plan)

    r = c.post("/wms/processingPlan/approve", {"ids": [plan_id]})
    if not r.ok:
        raise RuntimeError(f"[审核计划] {r.msg}")
    print("审核", json.dumps(r.data, ensure_ascii=False, default=str)[:300])

    ctx["packages"] = [{"id": package_id, "package_no": package_no}]
    customs = fetch_all("hexin_oms", "select coalesce(customs_mode,'') from oms_package where id=%s",
                        (package_id,))
    if customs and not customs[0][0]:
        r = c.post("/oms/package/setCustomsMode", [package_id], params={"customsMode": "9610"})
        print("报关模式", r.ok, r.msg)
    pkg_item = select_any_logistics(c, package_id)
    ctx["packages"][0]["logistics_type_id"] = pkg_item["id"]
    print("物流", ctx["packages"][0].get("logistics_type_id"))
    chain.transfer(c, ctx)
    out_no = ctx["packages"][0]["out_no"]
    print("出库单", out_no)
    chain.bind_and_print(c, ctx)
    print("拣货单", ctx.get("picking_order_nos"))
    chain.complete_pick(c, ctx)
    time.sleep(2)
    row = outbound_of(out_no)
    print("拣货完成出库状态", row)

    n = c.post("/oms/packageQc/notify", params={"outboundId": row[0]})
    if not n.ok:
        raise RuntimeError(f"[通知质检] {n.msg}")
    qc_id = n.data
    qc_rows = fetch_all("hexin_oms",
                        "select qc_order_no, status, inspection_category, order_qty from oms_qc_inspection "
                        "where id=%s", (qc_id,))
    print("QA1", qc_rows)

    vendors = fetch_all("hexin_masterdata",
                       "select vendor_id from md_sku_vendor where sku_id=%s and del_flag='0' "
                       "order by is_main_vendor desc limit 1", (sku_id,))
    state = {
        "sku": sku, "sku_id": sku_id, "sku_name": sku_name,
        "order_id": order_id, "order_no": ctx["order_no"],
        "plan_id": plan_id, "plan_no": plan_no,
        "package_id": package_id, "package_no": package_no,
        "out_no": out_no, "out_id": row[0],
        "picking_order_nos": ctx.get("picking_order_nos"),
        "qc_id": qc_id, "defect": args.defect,
        "picked_qty": args.qty,
        "supplier_id": vendors[0][0] if vendors else SUPPLIER_ID,
    }
    save_state(state)
    dump(state)


def cmd_state(args) -> None:
    s = load_state()
    if not s:
        raise RuntimeError("没有运行态，先执行 prep")
    out = {
        "出库": outbound_of(s["out_no"]),
        "加工单": processing_order_of(s["out_id"]),
        "库存": inventory_row(s["sku"]),
        "质检单": fetch_all("hexin_oms",
                        "select id, qc_order_no, status, inspection_category, order_qty, source_doc_no, "
                        "source_doc_type, related_picking_order_no, biz_confirm, defective_qty "
                        "from oms_qc_inspection where source_doc_no=%s order by id", (s["out_no"],)),
        "拣货单": fetch_all("hexin_wms",
                        "select picking_order_no, biz_order_no, picking_status, total_qty, actual_picked_qty "
                        "from wms_picking_order where biz_order_no like %s order by id",
                        (s["out_no"] + "%",)),
        "缺货": fetch_all("hexin_wms",
                       "select outbound_order_no, sku, qty, lack_type, feature, status "
                       "from wms_pick_shortage where outbound_order_no=%s order by id", (s["out_no"],)),
        "包裹": fetch_all("hexin_oms",
                       "select id, package_no, wait_biz_confirm, package_processing, package_qc "
                       "from oms_package where package_no=%s", (s["package_no"],)),
    }
    dump(out)


def cmd_qc(args) -> None:
    s = load_state()
    c = _client()
    qc_id = s["qc_id"]
    qc_chain.cmd_assign(c, SimpleNamespace(qc=qc_id))
    qc_chain.cmd_fail(c, SimpleNamespace(qc=qc_id, defect_qty=s["defect"], category="other"))
    qc_chain.cmd_bind(c, SimpleNamespace(qc=qc_id, supplier=s.get("supplier_id") or SUPPLIER_ID))
    row = fetch_all("hexin_oms",
                    "select status, related_defect_confirm_no, related_defect_confirm_id "
                    "from oms_qc_inspection where id=%s", (qc_id,))[0]
    print("绑定后", row)
    confirm_no = row[1]
    if not confirm_no:
        raise RuntimeError("绑定供应商后没有生成疵品进出确认")
    wms_row = fetch_all("hexin_wms",
                        "select id, confirm_no, execute_status, warehouse_pending_qty "
                        "from wms_defect_in_out_confirm where confirm_no=%s", (confirm_no,))
    print("CPJC", wms_row)
    cpjc_id = wms_row[0][0]
    r = c.post(f"/wms/defectInOutConfirm/{cpjc_id}/confirm", {})
    print("CPJC 执行", r.ok, r.msg, json.dumps(r.data, ensure_ascii=False, default=str)[:200])
    if not r.ok:
        raise RuntimeError(f"[疵品进出确认执行] {r.msg}")
    after = fetch_all("hexin_oms",
                      "select status, biz_confirm from oms_qc_inspection where id=%s", (qc_id,))
    print("CPJC 执行后质检", after)
    s["cpjc_id"] = cpjc_id
    s["cpjc_no"] = confirm_no
    save_state(s)


def cmd_biz(args) -> None:
    s = load_state()
    c = _client()
    before = inventory_row(s["sku"])
    print("业务确认前库存(available,allocated,picked)", before)
    r = c.post("/oms/packageQc/bizConfirm",
               {"id": s["qc_id"], "confirmType": "ship_qualified", "repick": True})
    print("业务确认", r.ok, r.msg, json.dumps(r.data, ensure_ascii=False, default=str)[:400])
    if not r.ok:
        raise RuntimeError(f"[业务确认] {r.msg}")
    dump({
        "质检": fetch_all("hexin_oms",
                       "select status, biz_confirm, defect_dispose from oms_qc_inspection where id=%s",
                       (s["qc_id"],)),
        "出库": outbound_of(s["out_no"]),
        "缺货": fetch_all("hexin_wms",
                       "select outbound_order_no, sku, qty, lack_type, feature, status "
                       "from wms_pick_shortage where outbound_order_no=%s order by id", (s["out_no"],)),
        "库存": inventory_row(s["sku"]),
    })


def cmd_refill(args) -> None:
    s = load_state()
    c = _client()
    qty = args.qty or s["defect"]
    res = c.post("/wms/orderIn/manual", {
        "inType2": "FREE_SAMPLE_INBOUND",
        "warehouseId": WAREHOUSE_ID,
        "vendorId": args.vendor,
        "isQc": False,
        "remark": "B2D补拣重检验证-补货",
        "details": [{"sku": s["sku"], "sysSkuId": s["sku_id"], "inNum": qty}],
    })
    if not res.ok or not isinstance(res.data, dict):
        raise RuntimeError(f"[建补货入库] {res.msg}")
    in_id = int(res.data["id"])
    r1 = c.put("/wms/orderIn/batchApprovePurchaseOrderIn", {"ids": [in_id], "message": "补货"})
    if not r1.ok:
        raise RuntimeError(f"[审核] {r1.msg}")
    r2 = c.put("/wms/orderIn/batchOneClickPutaway", [in_id])
    if not r2.ok:
        raise RuntimeError(f"[上架] {r2.msg}")
    print("入库单", res.data.get("inNo"), "上架完成")
    row = _wait("出库转待业务确认", lambda: (
        lambda o: o if o and o[2] == "WAIT_CONFIRM" else None
    )(outbound_of(s["out_no"])), timeout=120)
    print("出库", row)
    pkg = fetch_all("hexin_oms",
                    "select wait_biz_confirm from oms_package where package_no=%s", (s["package_no"],))
    print("包裹待业务确认", pkg)
    dump({"库存": inventory_row(s["sku"])})


def cmd_refill_count(args) -> None:
    """缺货锁生效时，用「缺货开盘点 + 盘盈」补货：确认后可用增加并自动补回出库占用。"""
    s = load_state()
    c = _client()
    rows = fetch_all("hexin_wms",
                     "select id, sku, qty from wms_pick_shortage where outbound_order_no=%s "
                     "and status='OPEN' and del_flag='0' order by id", (s["out_no"],))
    if not rows:
        raise RuntimeError(f"没有待复核缺货：{s['out_no']}")
    need = sum(int(r[2]) for r in rows)
    res = c.post("/wms/lackAbnormal/createCount",
                 {"warehouseId": WAREHOUSE_ID, "ids": [r[0] for r in rows], "counterIds": "1"})
    if not res.ok:
        raise RuntimeError(f"[缺货开盘点] {res.msg}")
    count_id = int(res.data["id"])
    print("盘点单", res.data.get("countNo"), count_id, "需补", need)
    details = fetch_all("hexin_wms",
                        "select id, sku_id, qty_available_snapshot from wms_inventory_count_detail "
                        "where count_id=%s and del_flag='0' order by id", (count_id,))
    if not details:
        raise RuntimeError("盘点单没有明细")
    remaining = need
    lines = []
    for did, _sku_id, snap in details:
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
        print(step, resp.ok, resp.msg, json.dumps(resp.data, ensure_ascii=False, default=str)[:200])
        if not resp.ok:
            raise RuntimeError(f"[{step}] {resp.msg}")
    row = _wait("出库转待业务确认", lambda: (
        lambda o: o if o and o[2] == "WAIT_CONFIRM" else None
    )(outbound_of(s["out_no"])), timeout=120)
    print("出库", row)
    pkg = fetch_all("hexin_oms",
                    "select wait_biz_confirm from oms_package where package_no=%s", (s["package_no"],))
    print("包裹待业务确认", pkg)
    dump({"库存": inventory_row(s["sku"]),
          "缺货": fetch_all("hexin_wms",
                         "select id, status, count_id from wms_pick_shortage "
                         "where outbound_order_no=%s order by id", (s["out_no"],))})


def cmd_continue(args) -> None:
    s = load_state()
    c = _client()
    r = c.post(f"/oms/package/{s['package_id']}/b2dWaitBizConfirm", {"action": "CONTINUE"})
    print("继续发货", r.ok, r.msg, json.dumps(r.data, ensure_ascii=False, default=str)[:300])
    if not r.ok:
        raise RuntimeError(f"[继续发货] {r.msg}")
    rows = _wait("补拣单生成", lambda: fetch_all(
        "hexin_wms",
        "select picking_order_no, biz_order_no, picking_status, total_qty, actual_picked_qty "
        "from wms_picking_order where biz_order_no=%s", (s["out_no"] + ":b2d-repick",)
    ), timeout=60)
    print("补拣单", rows)
    s["repick_picking_no"] = rows[0][0]
    save_state(s)


def cmd_repick(args) -> None:
    s = load_state()
    c = _client()
    pick_no = s.get("repick_picking_no")
    if not pick_no:
        rows = fetch_all("hexin_wms",
                         "select picking_order_no from wms_picking_order where biz_order_no=%s",
                         (s["out_no"] + ":b2d-repick",))
        pick_no = rows[0][0]
    details = fetch_all("hexin_wms",
                        "select outbound_order_no, picking_sku, operation_qty, inventory_id, loc_id "
                        "from wms_picking_detail where picking_order_no=%s and del_flag='0'", (pick_no,))
    print("补拣明细", details)
    body = {"orders": [{
        "pickingOrderNo": pick_no,
        "details": [{"outboundOrderNo": d[0], "pickingSku": d[1], "operationQty": int(d[2]),
                     "inventoryId": d[3], "locId": d[4]} for d in details],
    }]}
    r = c.post("/wms/pickList/completePick", body)
    print("补拣完成", r.ok, r.msg, json.dumps(r.data, ensure_ascii=False, default=str)[:300])
    if not r.ok:
        raise RuntimeError(f"[补拣完成] {r.msg}")
    time.sleep(2)
    print("出库", outbound_of(s["out_no"]))
    print("质检单", fetch_all("hexin_oms",
                          "select id, qc_order_no, status, inspection_category, order_qty, source_doc_no, "
                          "source_doc_type, related_picking_order_no from oms_qc_inspection "
                          "where source_doc_no=%s order by id", (s["out_no"],)))


def cmd_gate(args) -> None:
    s = load_state()
    c = _client()
    out = outbound_of(s["out_no"])
    check = c.post("/wms/checkTask/submitWeight/package",
                   {"packageNo": s["package_no"], "ckWeight": 1, "outboundOrderNo": s["out_no"]})
    if not check.ok and "未完成质检" not in (check.msg or ""):
        # 先扫码再核单，排除前置校验干扰
        c.post("/wms/checkTask/scanPackage",
               {"packageNo": s["package_no"], "warehouseId": WAREHOUSE_ID})
        check = c.post("/wms/checkTask/submitWeight/package",
                       {"packageNo": s["package_no"], "ckWeight": 1,
                        "outboundOrderNo": s["out_no"]})
    proc = processing_order_of(s["out_id"])
    submit = c.post("/wms/processingOrder/submit",
                    [{"orderId": proc[0], "handlerId": USER_ID}]) if proc else None
    dump({
        "出库": out,
        "核单": {"ok": check.ok, "msg": check.msg, "data": check.data},
        "加工单": proc,
        "提交加工": {"ok": submit.ok, "msg": submit.msg,
                 "data": submit.data} if submit else None,
    })


def cmd_complete_qa(args) -> None:
    s = load_state()
    c = _client()
    rows = fetch_all("hexin_oms",
                     "select id, qc_order_no, status from oms_qc_inspection "
                     "where source_doc_no=%s and status not in ('pkg_completed','cancelled') order by id",
                     (s["out_no"],))
    print("待完成质检", rows)
    for qc_id, qc_no, status in rows:
        if status == "pkg_to_assign":
            qc_chain.cmd_assign(c, SimpleNamespace(qc=qc_id))
        qc_chain.cmd_pass(c, SimpleNamespace(qc=qc_id))
        print("完成", qc_no, qc_id)
    print("质检单", fetch_all("hexin_oms",
                          "select id, qc_order_no, status from oms_qc_inspection "
                          "where source_doc_no=%s order by id", (s["out_no"],)))


def cmd_assert(args) -> None:
    s = load_state()
    qc_rows = fetch_all("hexin_oms",
                        "select id, qc_order_no, status, inspection_category, order_qty, "
                        "source_doc_type, source_doc_no, related_picking_order_no, warehouse_id "
                        "from oms_qc_inspection where source_doc_no=%s order by id", (s["out_no"],))
    pick = fetch_all("hexin_wms",
                     "select id, picking_order_no, biz_order_no, picking_status, total_qty "
                     "from wms_picking_order where biz_order_no=%s", (s["out_no"] + ":b2d-repick",))
    goods = []
    if qc_rows:
        newest = qc_rows[-1][0]
        goods = fetch_all("hexin_oms",
                          "select sku, inspect_qty, ship_qty from oms_qc_inspection_goods "
                          "where inspection_id=%s", (newest,))
    dump({
        "质检单": qc_rows,
        "补拣单": pick,
        "最新质检商品行": goods,
        "出库": outbound_of(s["out_no"]),
        "加工单": processing_order_of(s["out_id"]),
    })


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("prep")
    p.add_argument("--order-id", type=int, default=None, help="复用已有待审单，不新建")
    p.add_argument("--sku", default="MT220067-BN5-5XL")
    p.add_argument("--sku-id", type=int, default=257935)
    p.add_argument("--sku-name", default="连衣裙")
    p.add_argument("--qty", type=int, default=10)
    p.add_argument("--defect", type=int, default=4)

    sub.add_parser("state")
    sub.add_parser("qc")
    sub.add_parser("biz")
    r = sub.add_parser("refill")
    r.add_argument("--qty", type=int, default=None)
    r.add_argument("--vendor", type=int, default=3475)
    sub.add_parser("refill-count")
    sub.add_parser("continue")
    sub.add_parser("repick")
    sub.add_parser("gate")
    sub.add_parser("complete-qa")
    sub.add_parser("assert")

    args = parser.parse_args()
    {
        "prep": cmd_prep,
        "state": cmd_state,
        "qc": cmd_qc,
        "biz": cmd_biz,
        "refill": cmd_refill,
        "refill-count": cmd_refill_count,
        "continue": cmd_continue,
        "repick": cmd_repick,
        "gate": cmd_gate,
        "complete-qa": cmd_complete_qa,
        "assert": cmd_assert,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
