"""T-16603 回归：把某仓库某 SKU 的可售库存通过正常转仓占用掉，制造库存不足场景。

只做「生成包裹 → 选物流 → 转仓」，不通知质检、不拣货；每个包裹占 1 件。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain  # noqa: E402
import package_qc_factory as f  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import execute, fetch_all  # noqa: E402


def candidates(sku: str, limit: int) -> list[tuple[int, int]]:
    return fetch_all(
        "hexin_oms",
        "select o.id, i.id from oms_order o join oms_order_item i on i.order_id=o.id and i.del_flag='0' "
        "where o.order_status='wait_review' and o.del_flag='0' and o.fulfillment_type='self_ship' "
        "and i.sys_sku=%s and (select count(*) from oms_order_item x where x.order_id=o.id and x.del_flag='0')=1 "
        "order by o.create_time desc limit %s",
        (sku, limit),
    )


def run(sku: str, count: int, warehouse_id: int) -> dict:
    f._apply_globals()
    client = HexinClient()
    rows = candidates(sku, count)
    if len(rows) < count:
        raise chain.ChainError("drain", f"{sku} 只有 {len(rows)} 张可用订单，不足 {count}")
    done = []
    for order_id, item_id in rows:
        execute("hexin_oms",
                "update oms_order set fulfillment_type='b_to_c' where id=%s and order_status='wait_review'",
                (order_id,))
        res = client.post("/oms/order/generatePackage", {
            "orderId": order_id, "dispatchType": "manual",
            "packages": [[{"orderItemId": item_id, "planShipQty": 1}]],
            "warehouseId": warehouse_id,
        })
        if not res.ok:
            raise chain.ChainError("drain-package", res.msg or str(res))
        pkgs = fetch_all(
            "hexin_oms",
            "select id, package_no, coalesce(customs_mode,'') from oms_package "
            "where order_id=%s and del_flag='0' order by create_time desc limit 1",
            (order_id,),
        )
        if not pkgs:
            raise chain.ChainError("drain-package", f"订单 {order_id} 包裹未生成")
        package_id, package_no, customs = pkgs[0]
        if customs != "9610":
            client.post("/oms/package/setCustomsMode", [package_id], params={"customsMode": "9610"})
        ctx = {"external_no": str(order_id), "packages": [{"id": package_id, "package_no": package_no}]}
        f._select_logistics(client, ctx)
        chain.transfer(client, ctx)
        done.append({"order_id": order_id, "package_id": package_id, "package_no": package_no})
    return {"sku": sku, "warehouse_id": warehouse_id, "drained": done}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sku", required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--warehouse-id", type=int, default=565)
    args = parser.parse_args()
    print(json.dumps(run(args.sku, args.count, args.warehouse_id),
                     ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
