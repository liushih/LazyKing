"""演示造数：B2C 3 件 → 生成包裹 → 转仓 → savePick 完成拣货 → 通知质检 → 分配 → 提交 1 件疵品 → 绑定供应商。

复用 package_qc_demo_prep._ensure_package 的造包裹经验（先移出策略派单队列再手工建包），
拣货用 savePick，因为 dev 的 completePick 仍在报 Dubbo 目录错误。
"""

from __future__ import annotations

import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain  # noqa: E402
import chain_b2c  # noqa: E402
import package_qc_factory  # noqa: E402
import package_qc_demo_prep  # noqa: E402
import qc_chain  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import execute, fetch_all  # noqa: E402

SUPPLIER_ID = 5471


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
    execute("hexin_oms",
            "update oms_order_item set order_qty=%s, pending_ship_qty=%s where order_id=%s",
            (3, 3, order_id))
    execute("hexin_oms", "update oms_order set total_amount = total_amount * 3 where id=%s", (order_id,))
    # 审批：提交审批 → 审批通过，状态进入待审单
    r = client.post(f"/oms/manualOrder/{order_id}/submitApproval")
    print("submitApproval", r.code, r.msg)
    r = client.post("/oms/manualOrder/approve", {"id": order_id, "passFlag": True})
    print("approve", r.code, r.msg)
    for _ in range(20):
        st = fetch_all("hexin_oms", "select order_status from oms_order where id=%s", (order_id,))[0][0]
        if st == "wait_review":
            break
        time.sleep(1)
    print("order_status", st)

    package_no = package_qc_demo_prep._ensure_package(client, order_id, ctx["order_no"])
    print("package", package_no)
    pkg = fetch_all("hexin_oms", "select id, package_no from oms_package where package_no=%s", (package_no,))[0]
    ctx["packages"] = [{"id": pkg[0], "package_no": pkg[1]}]

    out = package_qc_factory._after_packages(
        client, ctx, "full_inspection", None, "CPJC 演示：B2C 3 件拣 3 件检 1 件疵品",
        transfer=True, pick=False, do_notify=False,
    )
    package = out["packages"][0]
    out_no = package["out_no"]
    print("out_no", out_no)

    for _ in range(30):
        rows = fetch_all("hexin_wms",
                         "select id, picking_order_no from wms_picking_order "
                         "where picking_status in ('WAIT_PICK','PICKING') and del_flag='0' "
                         "and picking_order_no in (select picking_order_no from wms_picking_plan "
                         "    where outbound_order_no=%s and del_flag='0' and picking_order_no is not null)",
                         (out_no,))
        if rows:
            break
        time.sleep(2)
    pick_id, pick_no = rows[0]
    details = fetch_all("hexin_wms",
                        "select id, operation_qty from wms_picking_detail "
                        "where picking_order_no=%s and del_flag='0'", (pick_no,))
    lines = [{"detailId": d[0], "thisPickQty": int(d[1])} for d in details]
    res = client.post("/wms/pickList/savePick",
                      {"pickingOrderNo": pick_no, "requestId": str(uuid.uuid4()),
                       "forceComplete": True, "lines": lines})
    print("savePick", res.code, res.msg)

    outbound_id = fetch_all("hexin_wms", "select id from wms_order_out where out_no=%s", (out_no,))[0][0]
    n = client.post("/oms/packageQc/notify", params={"outboundId": outbound_id})
    print("notify", n.code, n.data)
    qc = n.data
    for _ in range(20):
        if fetch_all("hexin_oms", "select status from oms_qc_inspection where id=%s", (qc,))[0][0] == "pkg_to_assign":
            break
        time.sleep(1)
    qc_chain.cmd_assign(client, SimpleNamespace(qc=qc))
    qc_chain.cmd_fail(client, SimpleNamespace(qc=qc, defect_qty=1, category="other"))
    qc_chain.cmd_bind(client, SimpleNamespace(qc=qc, supplier=SUPPLIER_ID))

    row = fetch_all("hexin_oms",
                    "select qc_order_no, status, related_defect_confirm_no, related_defect_confirm_id "
                    "from oms_qc_inspection where id=%s", (qc,))[0]
    print("QC_ID", qc)
    print("QC_NO", row[0])
    print("STATUS", row[1])
    print("CPJC", row[2])
    print("OUT_NO", out_no)
    print("PKG", package_no)


if __name__ == "__main__":
    main()
