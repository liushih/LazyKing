"""探测 dev 包裹可用 B2D 物流方式并逐个试选，打印真实报错。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain
from hexin_client import HexinClient, BASE_URL
from probe_step import fetch_all

PKG_ID = 916614506032058399


def main() -> None:
    row = fetch_all(
        "hexin_oms",
        "select id, package_no, warehouse_id, customs_mode, platform_id, country_code, "
        "store_id, revenue_company_id, shipping_method from oms_package where id=%s",
        (PKG_ID,),
    )
    print("包裹", row)
    attrs = fetch_all(
        "hexin_oms",
        "select distinct sys_sku_logistics_attr from oms_package_sku where package_id=%s",
        (PKG_ID,),
    )
    print("物流属性", attrs)
    c = HexinClient()
    c.login()
    r = c.session.get(
        f"{BASE_URL}/masterdata/logisticsType/match",
        params={
            "warehouseId": str(row[0][2]), "customsClearanceModel": row[0][3],
            "sysSkuLogisticsAttrs": ",".join(sorted({a.strip() for (a,) in attrs if a and a.strip()})),
            "platformId": str(row[0][4]), "countryCode": row[0][5],
            "storeId": str(row[0][6]), "revenueCompanyId": str(row[0][7]),
            "pageNum": 1, "pageSize": 200,
        },
        headers=c._headers(), timeout=60,
    )
    rows = r.json().get("rows") or []
    print("匹配到", len(rows), "条")
    for item in rows:
        print("  ", item.get("id"), item.get("typeName"), "isB2d=", item.get("isB2d"),
              "isGroup=", item.get("isGroupPackage"))
    for item in rows:
        res = c.post("/oms/package/selectLogisticsMethod", {
            "id": PKG_ID, "logisticsTypeId": item["id"],
            "logisticsMethod": item.get("typeName"), "fetchTrackingNo": False,
        })
        print("试选", item.get("id"), item.get("typeName"), "->", res.ok, repr(res.msg),
              json.dumps(res.data, ensure_ascii=False, default=str)[:200])
        if res.ok:
            break
    print("包后", fetch_all("hexin_oms",
                        "select shipping_method, logistics_type_id from oms_package where id=%s",
                        (PKG_ID,)))


if __name__ == "__main__":
    main()
