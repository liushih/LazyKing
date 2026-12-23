"""T-16603 给包裹选择发货仓（占用库存）。直接调 OMS 接口，避免 JS 大整数精度问题。

用法：HEXIN_BASE_URL=http://192.168.66.11/dev-api python package_qc_select_warehouse.py <package_id> <warehouse_id> [warehouse_name]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hexin_client import HexinClient  # noqa: E402


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: package_qc_select_warehouse.py <package_id> <warehouse_id> [warehouse_name]")
        return 2
    package_id = int(sys.argv[1])
    warehouse_id = int(sys.argv[2])
    warehouse_name = sys.argv[3] if len(sys.argv) > 3 else None

    client = HexinClient()
    client.login()
    print("login ok", flush=True)
    preview = client.post("/oms/package/selectShippingWarehousePreview", {
        "packageId": package_id,
        "warehouseId": warehouse_id,
    })
    print("preview:", preview, flush=True)
    if not preview.ok:
        return 1
    detail = preview.data or {}
    if detail.get("noDetailMessage"):
        print("preview noDetailMessage:", detail.get("noDetailMessage"))
        return 1

    body = {"id": package_id, "warehouseId": warehouse_id}
    if warehouse_name:
        body["warehouseName"] = warehouse_name
    print("select start", flush=True)
    result = client.post("/oms/package/selectShippingWarehouse", body)
    print("select:", result, flush=True)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
