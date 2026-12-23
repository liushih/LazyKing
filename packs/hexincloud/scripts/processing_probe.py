"""T-16772 加工链路的夹具探查：仓库/工厂/加工类型/销售员/定制员/可用库存 SKU。

用法：
  python processing_probe.py fixtures
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hexin_client import HexinClient  # noqa: E402


def rows(res, keys=("rows", "data", "list")):
    if not res.ok:
        return {"error": res.msg, "code": res.code}
    data = res.data
    if isinstance(data, dict):
        for k in keys:
            if isinstance(data.get(k), list):
                return data[k]
        return data
    return data


def main() -> None:
    client = HexinClient()
    client.login()
    out: dict[str, object] = {}

    out["factory"] = rows(client.get("/wms/processingFactory/list", {"pageNum": 1, "pageSize": 5}))
    out["type"] = rows(client.get("/wms/processingType/list", {"pageNum": 1, "pageSize": 5}))
    out["warehouse"] = rows(client.get("/wms/warehouse/list", {"pageNum": 1, "pageSize": 5}))
    out["stock"] = rows(
        client.get(
            "/wms/inventory/list",
            {"pageNum": 1, "pageSize": 3, "warehouseId": 565, "sku": "SY220002-GY1-4XL-2"},
        )
    )
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str)[:6000])


if __name__ == "__main__":
    main()
