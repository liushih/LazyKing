"""给指定仓库补库存：免费样品入库 → 审核 → 一键上架。

用法：python replenish_stock.py --sku MT210368-WH1-M/L --sys-sku-id 207101 --vendor 3475 --qty 2
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sku", required=True)
    parser.add_argument("--sys-sku-id", type=int, required=True)
    parser.add_argument("--vendor", type=int, required=True)
    parser.add_argument("--qty", type=int, required=True)
    parser.add_argument("--warehouse", type=int, default=565)
    args = parser.parse_args()

    c = HexinClient()
    c.login()
    res = c.post("/wms/orderIn/manual", {
        "inType2": "FREE_SAMPLE_INBOUND",
        "warehouseId": args.warehouse,
        "vendorId": args.vendor,
        "isQc": False,
        "remark": "演示补货",
        "details": [{"sku": args.sku, "sysSkuId": args.sys_sku_id, "inNum": args.qty}],
    })
    if not res.ok or not isinstance(res.data, dict):
        raise RuntimeError(f"[建补货入库] {res.msg}")
    in_id = int(res.data["id"])
    in_no = res.data["inNo"]
    r1 = c.put("/wms/orderIn/batchApprovePurchaseOrderIn", {"ids": [in_id], "message": "演示补货"})
    if not r1.ok:
        raise RuntimeError(f"[审核] {r1.msg}")
    r2 = c.put("/wms/orderIn/batchOneClickPutaway", [in_id])
    if not r2.ok:
        raise RuntimeError(f"[上架] {r2.msg}")
    stock = fetch_all(
        "hexin_wms",
        "select coalesce(sum(qty_available),0) from wms_inventory_summary "
        "where warehouse_id=%s and sku=%s and del_flag='0'",
        (args.warehouse, args.sku),
    )
    print(json.dumps({"in_id": in_id, "in_no": in_no, "available": str(stock[0][0])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
