"""T-18162 补做链路：等计划原料补占后，在原计划再转仓并走完加工入库上架。

用法：
  set HEXIN_DB_PREFIX=TEST
  python t18162_remake.py --qty 2
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

from _project_paths import workspace_scripts_dir  # noqa: E402

import hexin_client as hc  # noqa: E402
import t18162_prepare as prep  # noqa: E402
from probe_step import PROBE_PNG, fetch_all  # noqa: E402


def wait_refill(plan_id: int, need: int, timeout: int = 900) -> tuple:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        rows = fetch_all(
            "hexin_wms",
            "select occupied_qty, lack_qty, audit_lack_qty from wms_processing_plan_line "
            "where plan_id=%s and del_flag='0'",
            (plan_id,),
        )
        last = rows
        if rows:
            occupied, lack, audit = (int(rows[0][0] or 0), int(rows[0][1] or 0), int(rows[0][2] or 0))
            if occupied >= need and lack == 0 and audit == 0:
                return rows[0]
        time.sleep(5)
    raise RuntimeError(f"等待计划原料补占超时，最后状态：{last}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--qty", type=int, default=2)
    ap.add_argument("--wait", type=int, default=900)
    args = ap.parse_args()

    hc.BASE_URL = prep.TEST_API
    hc.TOKEN_FILE = hc.TOKEN_DIR / ".token_test.json"
    client = hc.HexinClient()
    client.login(force=False)

    state_path = workspace_scripts_dir() / "t18162_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    plan_id = int(state["plan_id"])
    sku = state["sku"]
    qty = args.qty
    print("等待原料补占...")
    print("补占后计划行:", wait_refill(plan_id, qty, timeout=args.wait))

    transfer = prep._check(client.post("/wms/processingPlan/transfer", {
        "planId": plan_id, "requestNo": str(uuid.uuid4()), "factoryId": prep.FACTORY_ID,
        "customizerId": prep.USER_ID, "lines": [{"sku": sku, "qty": qty}],
    }), "补做转仓")
    out_id = int(transfer["outboundId"])
    out_no = transfer["outboundNo"]
    print("补做加工出库:", out_id, out_no)

    prep._check(client.post("/wms/processingOutbound/bindPicker", {"ids": [out_id], "pickerId": prep.USER_ID}), "补做加工出库绑定拣货员")
    prep._check(client.post("/wms/processingOutbound/confirmA4", {"ids": [out_id], "mode": "piece_picking", "previewPickerId": prep.USER_ID}), "补做加工出库确认A4")

    def _pick_rows():
        raw = client.get("/wms/pickList/list", {"pageNum": 1, "pageSize": 5, "outboundOrderNo": out_no}).raw or {}
        return raw.get("rows") or []

    rows = prep._wait(_pick_rows, timeout=45, desc="补做加工出库拣货单未生成")
    pick_no = rows[0]["pickingOrderNo"]
    tasks = prep._check(client.get("/wms/pickList/listPickTasks", {"pickingOrderNo": pick_no}), "补做拣货任务")
    prep._check(client.post("/wms/pickList/savePick", {
        "pickingOrderNo": pick_no, "requestId": str(uuid.uuid4()),
        "lines": [{"detailId": int(t["detailId"]), "thisPickQty": int(t["remainQty"])} for t in tasks],
    }), "补做实拣")
    for path, payload in (
        ("/wms/processingOutbound/openPacking", {"ids": [out_id], "packerId": prep.USER_ID, "packingMode": "ORDER"}),
        ("/wms/processingOutbound/completePacking", [out_id]),
        ("/wms/processingOutbound/toWaitSend", [out_id]),
    ):
        prep._check(client.post(path, payload), path.rsplit("/", 1)[-1])
    delivery = prep._wait(lambda: fetch_all(
        "hexin_wms",
        "select d.id, d.delivery_no from wms_delivery_order d "
        "join wms_processing_outbound_ext e on e.delivery_no=d.delivery_no and e.del_flag='0' "
        "where e.out_id=%s and d.del_flag='0' order by d.id desc limit 1", (out_id,)),
        timeout=30, desc="补做提货单未生成")
    delivery_id, delivery_no = int(delivery[0][0]), delivery[0][1]
    print("补做提货单:", delivery_id, delivery_no)
    res = client.post_multipart(
        "/wms/deliveryOrder/uploadAttachment",
        files={"file": ("t18162-remake.png", PROBE_PNG, "image/png")},
        params={"deliveryOrderId": delivery_id},
    )
    if not res.ok:
        raise RuntimeError(f"[补做上传提货单附件] {res.msg}")
    prep._check(client.post(f"/wms/deliveryOrder/processShip?id={delivery_id}", {}), "补做提货单转已发货")

    orders = fetch_all(
        "hexin_wms",
        "select id, order_no, status from wms_processing_order where out_no=%s and del_flag='0' order by id desc limit 1",
        (out_no,),
    )
    order_id = int(orders[0][0])
    order_no = orders[0][1]
    print("补做加工单:", order_id, order_no, orders[0][2])

    prep._check(client.post("/wms/processingOrder/submit", [{"orderId": order_id, "handlerId": prep.USER_ID, "lines": []}]), "补做提交加工")
    prep._check(client.post("/wms/processingOrder/return", [{"orderId": order_id, "handlerId": prep.USER_ID, "lines": [{"sku": sku, "qty": qty}]}]), "补做回货")
    inbound_ids = prep._check(client.post("/wms/processingInbound/save", {
        "outboundId": out_id, "processingOrderId": order_id, "submit": True, "remark": "T-18162 补做",
        "lines": [{"sku": sku, "finishQty": qty, "finishDefectQty": 0, "returnQty": 0, "returnDefectQty": 0}],
    }), "补做加工入库")
    in_id = int(inbound_ids[0] if isinstance(inbound_ids, list) else inbound_ids)
    prep._check(client.post("/wms/processingInbound/audit", [in_id]), "补做入库审核")
    prep._check(client.post("/wms/processingInbound/putawayAll", [in_id]), "补做上架")
    prep._check(client.post("/wms/processingOrder/finish", [order_id]), "补做加工完成")

    plan_row = prep._wait(
        lambda: fetch_all("hexin_wms", "select id,plan_no,status from wms_processing_plan where id=%s", (plan_id,))
        and fetch_all("hexin_wms", "select id,plan_no,status from wms_processing_plan where id=%s", (plan_id,))[0][2] == "FINISHED"
        and fetch_all("hexin_wms", "select id,plan_no,status from wms_processing_plan where id=%s", (plan_id,)),
        timeout=60, desc="补做后计划未回到已完成")
    line = fetch_all(
        "hexin_wms",
        "select sku, processed_sku, plan_qty, finished_qty, transferred_qty, outbound_qty, occupied_qty, lack_qty, audit_lack_qty "
        "from wms_processing_plan_line where plan_id=%s and del_flag='0'", (plan_id,),
    )
    print("补做后计划:", plan_row)
    print("补做后计划行:", line)

    state.update({
        "remake_qty": qty,
        "remake_out_id": out_id, "remake_out_no": out_no,
        "remake_process_order_id": order_id, "remake_process_order_no": order_no,
        "remake_in_id": in_id, "remake_pick_order_no": pick_no,
        "finished_qty": int(line[0][3] or 0),
    })
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("STATE:", json.dumps(state, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
