"""演示造数（前段）：B2C 3 件 → 建包 → 转仓 → savePick 完成拣货 → 通知质检，停在「待分配」。"""

from __future__ import annotations

import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain_b2c  # noqa: E402
import package_qc_factory  # noqa: E402
import package_qc_demo_prep  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import execute, fetch_all  # noqa: E402


def main() -> None:
    package_qc_factory._apply_globals()
    chain_b2c.STORE_ID = 19373
    chain_b2c.STORE_CODE = "PL-TTS-US-001"
    chain_b2c.PLATFORM_ID = 30
    client = HexinClient()
    external_no = "DEMO" + datetime.now().strftime("%m%d%H%M%S")

    ctx = {"external_no": external_no}
    ctx.update(chain_b2c.create_order(client, external_no))
    order_id = ctx["order_id"]
    qty = int(os.getenv("QC_DEMO_QTY", "3"))
    execute("hexin_oms",
            "update oms_order_item set order_qty=%s, pending_ship_qty=%s where order_id=%s",
            (qty, qty, order_id))
    execute("hexin_oms", "update oms_order set total_amount = total_amount * %s where id=%s", (qty, order_id))
    client.post(f"/oms/manualOrder/{order_id}/submitApproval")
    client.post("/oms/manualOrder/approve", {"id": order_id, "passFlag": True})
    for _ in range(20):
        if fetch_all("hexin_oms", "select order_status from oms_order where id=%s", (order_id,))[0][0] == "wait_review":
            break
        time.sleep(1)

    package_no = package_qc_demo_prep._ensure_package(client, order_id, ctx["order_no"])
    pkg = fetch_all("hexin_oms", "select id, package_no from oms_package where package_no=%s", (package_no,))[0]
    ctx["packages"] = [{"id": pkg[0], "package_no": pkg[1]}]

    out = package_qc_factory._after_packages(
        client, ctx, "full_inspection", None, "CPJC 演示：B2C 3 件拣 3 件检 1 件疵品",
        transfer=True, pick=False, do_notify=False,
    )
    out_no = out["packages"][0]["out_no"]

    for _ in range(30):
        rows = fetch_all("hexin_wms",
                         "select picking_order_no from wms_picking_order "
                         "where picking_status in ('WAIT_PICK','PICKING') and del_flag='0' "
                         "and picking_order_no in (select picking_order_no from wms_picking_plan "
                         "    where outbound_order_no=%s and del_flag='0' and picking_order_no is not null)",
                         (out_no,))
        if rows:
            break
        time.sleep(2)
    pick_no = rows[0][0]
    details = fetch_all("hexin_wms",
                        "select id, operation_qty from wms_picking_detail "
                        "where picking_order_no=%s and del_flag='0'", (pick_no,))
    client.post("/wms/pickList/savePick",
                {"pickingOrderNo": pick_no, "requestId": str(uuid.uuid4()),
                 "forceComplete": True,
                 "lines": [{"detailId": d[0], "thisPickQty": int(d[1])} for d in details]})

    outbound_id = fetch_all("hexin_wms", "select id from wms_order_out where out_no=%s", (out_no,))[0][0]
    n = client.post("/oms/packageQc/notify", params={"outboundId": outbound_id})
    qc_id = n.data
    for _ in range(20):
        row = fetch_all("hexin_oms", "select qc_order_no, status from oms_qc_inspection where id=%s", (qc_id,))[0]
        if row[1] == "pkg_to_assign":
            break
        time.sleep(1)
    print("QC_ID", qc_id)
    print("QC_NO", row[0])
    print("STATUS", row[1])
    print("OUT_NO", out_no)
    print("PKG", package_no)


if __name__ == "__main__":
    main()
