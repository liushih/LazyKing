"""T-18064 B2D 出库打印装箱明细：test 环境正常作业造单。

链路：手工单(多 SKU) → 审批 → 建包 → 物流/跟踪号 → 转仓 → 绑定拣货员按单拣货
      → 核单装箱：批次1(A 两箱/A 一箱含 2 SKU, B 一箱)封箱留已封箱；批次2(C 一箱)封箱后转待发货。
所有状态推进都走业务接口，不直接改库。
"""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _project_paths import workspace_scripts_dir  # noqa: E402

os.environ["HEXIN_DB_PREFIX"] = "TEST"

import hexin_client as hc  # noqa: E402
import chain as chain_mod  # noqa: E402
import chain_b2d  # noqa: E402
import probe_step  # noqa: E402
from probe_step import fetch_all  # noqa: E402

STATE_FILE = workspace_scripts_dir() / "t18064_state.json"

ENV = {
    "name": "test",
    "base_url": "http://192.168.66.12/dev-api",
    "db_prefix": "TEST",
    "sku_id": 202309,
    "sku": "MT200067-SK3-L2",
    "sku_name": "女士防晒长袖衣",
    "warehouse_id": 565,
}

SKU_MAIN = {"sysSkuId": 202309, "sysSku": "MT200067-SK3-L2", "sysSkuName": "女士防晒长袖衣"}
SKU_OTHER = {"sysSkuId": 264427, "sysSku": "MT230194-BK1-XS/S", "sysSkuName": "女士防晒长袖衣"}

SPEC_SMALL_NAME = "T18064标准箱30*20*15"
SPEC_BIG_NAME = "T18064大箱40*30*20"

BOX_PLAN = {
    "A": {
        "label": "A单(同批,2箱,同箱多SKU)",
        "items": [(SKU_MAIN, 2, 0.2), (SKU_OTHER, 1, 0.3)],
        "boxes": [
            {"suffix": "01", "spec": "small", "weight": 1.25,
             "items": [(SKU_MAIN["sysSku"], 1), (SKU_OTHER["sysSku"], 1)]},
            {"suffix": "02", "spec": "big", "weight": 0.86,
             "items": [(SKU_MAIN["sysSku"], 1)]},
        ],
    },
    "B": {
        "label": "B单(同批,1箱)",
        "items": [(SKU_MAIN, 2, 0.2)],
        "boxes": [
            {"suffix": "03", "spec": "small", "weight": 2.35,
             "items": [(SKU_MAIN["sysSku"], 2)]},
        ],
    },
    "C": {
        "label": "C单(另一批,1箱,转待发货)",
        "items": [(SKU_MAIN, 1, 0.2)],
        "boxes": [
            {"suffix": "04", "spec": "small", "weight": 0.62,
             "items": [(SKU_MAIN["sysSku"], 1)]},
        ],
    },
}


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def fail(stage: str, res) -> None:
    raise RuntimeError(f"[{stage}] code={res.code} msg={res.msg} data={str(res.data)[:500]}")


def need(res, stage: str):
    if not res.ok:
        fail(stage, res)
    return res


def new_client() -> hc.HexinClient:
    chain_b2d._apply_env({"env": ENV})
    client = hc.HexinClient()
    client.login(force=True)
    return client


def find_order_by_external(external_no: str) -> tuple | None:
    rows = fetch_all(
        "hexin_oms",
        "select id, order_no, order_status from oms_order where external_order_no=%s and del_flag='0'",
        (external_no,),
    )
    return rows[0] if rows else None


def create_order(client: hc.HexinClient, external_no: str, items: list) -> dict:
    draft_id = str(uuid.uuid4())
    item_rows = []
    total_qty = 0
    for sku, qty, weight in items:
        item_rows.append({
            "sysSkuId": sku["sysSkuId"], "sysSku": sku["sysSku"], "sysSkuName": sku["sysSkuName"],
            "orderQty": qty, "unitPriceExclTax": 10, "unitWeight": weight,
        })
        total_qty += qty
    res = need(client.post("/oms/manualOrder/item-stage/items", item_rows, params={"clientDraftId": draft_id}), "append-items")
    rows = (res.data or {}).get("rows") or []
    if len(rows) != len(item_rows):
        raise RuntimeError(f"追加明细返回行数异常: {res.data}")
    for idx, row in enumerate(rows):
        row_id = row.get("clientRowId")
        sku, qty, _ = items[idx]
        upd = client.put(
            f"/oms/manualOrder/item-stage/items/{row_id}?clientDraftId={draft_id}",
            {"orderQty": qty, "unitPriceExclTax": 10, "productTaxRate": 0},
        )
        need(upd, f"update-item-{sku['sysSku']}")

    summary = need(client.get("/oms/manualOrder/item-stage/summary", {"clientDraftId": draft_id}), "summary")
    stage_token = (summary.data or {}).get("stageToken")
    if not stage_token:
        raise RuntimeError("未拿到 stageToken")

    total_amount = 10 * total_qty
    body = {
        "basicInfo": {
            "manualOrderSource": "customer_order",
            "platformId": chain_mod.PLATFORM_ID,
            "storeCode": chain_mod.STORE_CODE, "storeId": chain_mod.STORE_ID,
            "externalOrderNo": external_no, "platformCurrency": "USD",
            "orderSalesman": "admin", "orderRemark": "T-18064 B2D装箱明细造单",
        },
        "customerInfo": {
            "receiverName": "T18064 Buyer", "buyerName": "T18064 Buyer",
            "receiverPhone": "13800138000", "receiverEmail": "t18064@example.com",
            "countryName": "United States", "countryCode": "US",
            "provinceName": "California", "provinceCode": "CA",
            "cityName": "Los Angeles", "postCode": "90001",
            "addressLines": "123 Main St",
        },
        "paymentInfo": {
            "settlementMethod": "immediate_pay", "totalAmount": total_amount,
            "freightAmount": 0, "goodsTotalTax": 0,
            "lines": [{"lineNo": 1, "payMethod": "bank_transfer", "paidAmount": total_amount,
                       "payCurrency": "USD", "payRatio": 100}],
        },
        "clientDraftId": draft_id,
        "stageToken": stage_token,
    }
    need(client.post("/oms/manualOrder", body), "create-order")
    for _ in range(30):
        time.sleep(1.5)
        found = find_order_by_external(external_no)
        if found:
            return {"external_no": external_no, "order_id": found[0], "order_no": found[1], "order_status": found[2]}
    raise RuntimeError(f"订单 {external_no} 45 秒内未落库")


def wait_or_generate_single_package(client: hc.HexinClient, ctx: dict) -> list[dict]:
    for _ in range(6):
        rows = chain_b2d._package_rows(ctx["order_id"])
        if rows:
            return chain_b2d._ready_packages(client, rows)
        time.sleep(1)
    items = fetch_all(
        "hexin_oms",
        "select id, order_qty, pending_ship_qty from oms_order_item where order_id=%s and del_flag='0' order by id",
        (ctx["order_id"],),
    )
    lines = [{"orderItemId": r[0], "planShipQty": int(r[2] or r[1])} for r in items]
    gen_body = {"orderId": ctx["order_id"], "packages": [lines], "warehouseId": chain_mod.WAREHOUSE_ID}
    res = client.post("/oms/order/generatePackage", gen_body)
    if not res.ok and "策略派单队列" in (res.msg or ""):
        rm = client.post("/oms/order/removePolicyQueue", {"ids": [ctx["order_id"]], "source": "MANUAL_ORDER_LIST"})
        need(rm, "remove-policy-queue")
        res = client.post("/oms/order/generatePackage", gen_body)
    need(res, "generate-package")
    for _ in range(15):
        rows = chain_b2d._package_rows(ctx["order_id"])
        if rows:
            return chain_b2d._ready_packages(client, rows)
        time.sleep(1)
    raise RuntimeError("包裹未生成")


def wait_status(out_nos: list[str], statuses: set[str], timeout: int = 40, stage: str = "wait") -> list[dict]:
    deadline = time.time() + timeout
    last = []
    while time.time() < deadline:
        last = fetch_all(
            "hexin_wms",
            "select o.out_no, o.out_status, p.id, p.packing_status "
            "from wms_order_out o join wms_picking_plan p on p.outbound_order_no=o.out_no and p.del_flag='0' "
            "where o.out_no = any(%s) and o.del_flag='0'",
            (out_nos,),
        )
        if last and all(r[1] in statuses for r in last):
            return last
        time.sleep(1.5)
    raise RuntimeError(f"[{stage}] 状态未达 {statuses}: {last}")


def create_order_to_wait_pick(client: hc.HexinClient, key: str, state: dict) -> dict:
    spec = BOX_PLAN[key]
    entry = state["orders"].setdefault(key, {})
    if not entry.get("external_no"):
        entry["external_no"] = f"T18064{key}{time.strftime('%H%M%S')}"
        save_state(state)
    ctx = entry.get("ctx") or {"external_no": entry["external_no"]}
    if not entry.get("wait_pick_done"):
        if not entry.get("order_id"):
            print(f"[{key}] 创建订单 {entry['external_no']} ...")
            ctx.update(create_order(client, entry["external_no"], spec["items"]))
            entry["ctx"] = ctx
            save_state(state)
        print(f"[{key}] 提交审批 {ctx['order_no']} ...")
        chain_mod.approve_order(client, ctx)
        print(f"[{key}] 包裹/物流/跟踪号/转仓 ...")
        ctx["packages"] = wait_or_generate_single_package(client, ctx)
        chain_b2d.select_logistics(client, ctx)
        chain_mod.fill_tracking(client, ctx)
        chain_mod.transfer(client, ctx)
        chain_b2d.assert_wait_pick(ctx)
        entry["ctx"] = ctx
        entry["out_nos"] = [p["out_no"] for p in ctx["packages"]]
        entry["wait_pick_done"] = True
        save_state(state)
        print(f"[{key}] 到待拣货: {entry['out_nos']}")
    return entry


def pick_to_wait_check(client: hc.HexinClient, key: str, state: dict) -> dict:
    entry = state["orders"][key]
    if entry.get("wait_check_plan_ids"):
        return entry
    ctx = entry["ctx"]
    if not entry.get("picking_done"):
        print(f"[{key}] 绑定拣货员并打印拣货单 ...")
        chain_mod.bind_and_print(client, ctx)
        print(f"[{key}] 按单拣货 savePick: {ctx.get('picking_order_nos')}")
        chain_mod.complete_pick(client, ctx)
        entry["picking_done"] = True
        save_state(state)
    rows = wait_status(entry["out_nos"], {"WAIT_CHECK"}, stage=f"{key}-pick")
    entry["wait_check_plan_ids"] = [int(r[2]) for r in rows]
    entry["out_nos"] = [r[0] for r in rows]
    save_state(state)
    print(f"[{key}] 到待核单(核单装箱): out={entry['out_nos']} plan={entry['wait_check_plan_ids']} packing={[r[3] for r in rows]}")
    return entry


def ensure_box_spec(client: hc.HexinClient, name: str, l: float, w: float, h: float) -> str:
    res = need(client.get("/wms/b2dPacking/boxSpecs", {"pageNum": 1, "pageSize": 100}), "box-specs")
    for row in (res.raw or {}).get("rows") or []:
        if row.get("specName") == name:
            return str(row["id"])
    created = need(client.post("/wms/b2dPacking/boxSpec",
                               {"specName": name, "lengthCm": l, "widthCm": w, "heightCm": h}), "save-box-spec")
    data = created.data or {}
    spec_id = data.get("id") or data.get("boxSpecId")
    if not spec_id:
        raise RuntimeError(f"箱规创建响应无 id: {created.raw}")
    return str(spec_id)


def pack_batch(client: hc.HexinClient, keys: list[str], state: dict, batch_label: str) -> dict:
    entries = [state["orders"][k] for k in keys]
    session_plans = [pid for e in entries for pid in e["wait_check_plan_ids"]]
    packs = state.setdefault("pack_batches", {})
    bp = packs.setdefault(batch_label, {})
    if bp.get("sealed"):
        return bp
    if not bp.get("started"):
        print(f"[{batch_label}] 开始装箱 plans={session_plans} keys={keys}")
        need(client.post("/wms/b2dPacking/start", {"planIds": session_plans}), "start-packing")
        wb = need(client.post("/wms/b2dPacking/workbench", {"planIds": session_plans}), "workbench")
        task = wb.data or {}
        bp["packBatchNo"] = task.get("packBatchNo")
        bp["boxNoPrefix"] = task.get("boxNoPrefix")
        bp["started"] = True
        save_state(state)
        print(f"[{batch_label}] 批次号={bp.get('packBatchNo')} 箱号前缀={bp.get('boxNoPrefix')}")
    if not bp.get("specs"):
        bp["specs"] = {
            "small": ensure_box_spec(client, SPEC_SMALL_NAME, 30, 20, 15),
            "big": ensure_box_spec(client, SPEC_BIG_NAME, 40, 30, 20),
        }
        save_state(state)
    for key in keys:
        entry = state["orders"][key]
        for box_idx, box in enumerate(BOX_PLAN[key]["boxes"]):
            if box_idx < len(entry.get("boxes_created", [])):
                continue
            out_no = entry["out_nos"][0]
            payload = {
                "planIds": session_plans,
                "boxNoSuffix": box["suffix"],
                "boxSpecId": bp["specs"][box["spec"]],
                "weightKg": box["weight"],
                "createOnly": True,
                "items": [{"outboundOrderNo": out_no, "skuCode": sku, "qty": qty} for sku, qty in box["items"]],
            }
            res = need(client.post("/wms/b2dPacking/createBox", payload), f"create-box-{key}-{box['suffix']}")
            task = res.data or {}
            boxes = task.get("boxes") or []
            created = next((b for b in boxes if str(b.get("boxNo", "")).endswith(box["suffix"])), None)
            entry.setdefault("boxes_created", []).append(created or {"boxNoSuffix": box["suffix"]})
            save_state(state)
            print(f"[{batch_label}] {key} 新建箱 {box['suffix']} -> {(created or {}).get('boxNo')} items={box['items']}")
    if not bp.get("sealed"):
        print(f"[{batch_label}] 封箱 plans={session_plans}")
        need(client.post("/wms/b2dPacking/seal", {"planIds": session_plans}), "seal")
        bp["sealed"] = True
        save_state(state)
    for key in keys:
        entry = state["orders"][key]
        rows = fetch_all(
            "hexin_wms",
            "select o.out_status, o.pack_batch_no, p.id, p.packing_status from wms_order_out o "
            "join wms_picking_plan p on p.outbound_order_no=o.out_no and p.del_flag='0' "
            "where o.out_no=%s and o.del_flag='0'",
            (entry["out_nos"][0],),
        )
        entry["sealed_state"] = rows[0] if rows else None
        print(f"[{batch_label}] {key} 封箱后状态: {rows}")
    save_state(state)
    return bp


def transfer_c_to_wait_send(client: hc.HexinClient, state: dict) -> None:
    entry = state["orders"]["C"]
    if entry.get("wait_send_done"):
        return
    plan_ids = entry["wait_check_plan_ids"]
    print(f"[C] 已封箱转待发货 plans={plan_ids}")
    need(client.post("/wms/b2dPacking/sealedToWaitSend", {"planIds": plan_ids, "channel": "B2D"}), "sealed-to-wait-send")
    rows = wait_status(entry["out_nos"], {"WAIT_SEND"}, timeout=60, stage="C-wait-send")
    entry["wait_send_state"] = rows[0]
    entry["wait_send_done"] = True
    save_state(state)
    print(f"[C] 转待发货后状态: {rows}")


def summary(state: dict) -> None:
    print("\n===== T-18064 造单结果 =====")
    for key in sorted(state.get("orders", {})):
        entry = state["orders"][key]
        out_nos = entry.get("out_nos") or []
        for out_no in out_nos:
            row = fetch_all(
                "hexin_wms",
                "select o.out_no, o.out_status, o.pack_batch_no, p.id, p.packing_status, "
                "(select count(distinct pk.id) from wms_packing pk join wms_packing_item pi on pi.packing_id=pk.id "
                " and pi.del_flag='0' where pk.del_flag='0' and pi.outbound_order_no=o.out_no) "
                "from wms_order_out o join wms_picking_plan p on p.outbound_order_no=o.out_no and p.del_flag='0' "
                "where o.out_no=%s and o.del_flag='0'",
                (out_no,),
            )
            print(f"{key} {BOX_PLAN[key]['label']}: out={out_no} plan={row[0][3]} status={row[0][1]} "
                  f"packing={row[0][4]} batch={row[0][2]} boxes={row[0][5]}")
        for out_no in out_nos:
            boxes = fetch_all(
                "hexin_wms",
                "select pk.box_no, pk.box_status, pk.weight_kg, coalesce(bs.spec_name,''), "
                "coalesce(string_agg(pi.sku_code||'×'||pi.qty, ', ' order by pi.id),'') "
                "from wms_packing pk left join wms_box_spec bs on bs.id=pk.box_spec_id "
                "join wms_packing_item pi on pi.packing_id=pk.id and pi.del_flag='0' "
                "where pk.del_flag='0' and pi.outbound_order_no=%s group by pk.id, pk.box_no, pk.box_status, "
                "pk.weight_kg, bs.spec_name order by pk.box_no",
                (out_no,),
            )
            for b in boxes:
                print(f"    箱 {b[0]} [{b[1]}] 箱规={b[3]} 重量={b[2]}kg SKU={b[4]}")
    save_state(state)


def main() -> None:
    state = load_state()
    state.setdefault("orders", {})
    client = new_client()
    for key in ("A", "B", "C"):
        create_order_to_wait_pick(client, key, state)
    for key in ("A", "B", "C"):
        pick_to_wait_check(client, key, state)
    pack_batch(client, ["A", "B"], state, "batch1")
    pack_batch(client, ["C"], state, "batch2")
    transfer_c_to_wait_send(client, state)
    summary(state)


if __name__ == "__main__":
    main()
