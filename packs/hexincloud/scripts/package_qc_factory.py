"""T-16603 包裹质检回归数据工厂。

走真实业务链：手工单创建 → 审批 → 生成包裹 → 保存质检要求 → 选物流 → 转仓
→ 拣货完成（出库待核单）→ 通知质检。

用法：
  python package_qc_factory.py make --kind b2c --execution full_inspection [--rate 50]
  python package_qc_factory.py notify --outbound-id 123
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain  # noqa: E402
import chain_b2c  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all  # noqa: E402

SKU_ID = 333125
SKU = "SY220002-BU3p-S-2"
SKU_NAME = "塑身连衣裙"
WAREHOUSE_ID = int(os.getenv("QC_WAREHOUSE_ID", "384"))


def _apply_globals() -> None:
    for mod in (chain, chain_b2c):
        for name, value in (
            ("SKU_ID", SKU_ID), ("SKU", SKU), ("SKU_NAME", SKU_NAME),
            ("WAREHOUSE_ID", WAREHOUSE_ID),
        ):
            if hasattr(mod, name):
                setattr(mod, name, value)
    chain_b2c.STORE_ID = 19373
    chain_b2c.STORE_CODE = "PL-TTS-US-001"
    chain_b2c.PLATFORM_ID = 30


def _wait_plan_ids(out_nos: list[str], timeout: int = 60) -> list[int]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        rows = fetch_all(
            "hexin_wms",
            "select id from wms_picking_plan where outbound_order_no = any(%s) and del_flag='0'",
            (out_nos,),
        )
        if rows:
            return [row[0] for row in rows]
        time.sleep(2)
    raise chain.ChainError("plan", "转仓后 60 秒内未生成拣货计划")


def make_from_order(order_id: int, execution: str, rate: int | None, remark: str,
                    transfer: bool = True, pick: bool = True, do_notify: bool = True,
                    force_b_to_c: bool = True) -> dict:
    """用已有待审核订单生成包裹，走后续质检链。"""
    _apply_globals()
    client = HexinClient()
    items = fetch_all(
        "hexin_oms",
        "select id, order_qty, pending_ship_qty from oms_order_item "
        "where order_id=%s and del_flag='0'",
        (order_id,),
    )
    if not items:
        raise chain.ChainError("package", f"订单 {order_id} 没有商品行")
    pkgs = [[{"orderItemId": row[0], "planShipQty": int(row[2] or row[1])}] for row in items]
    # 测试数据准备：待审核订单改为 B2C 直发，生成包裹后 shipping_method=b_to_c
    fulfillment = fetch_all(
        "hexin_oms", "select coalesce(fulfillment_type,'') from oms_order where id=%s", (order_id,))
    if force_b_to_c and fulfillment and fulfillment[0][0] != "b_to_c":
        from probe_step import execute
        execute("hexin_oms",
                "update oms_order set fulfillment_type='b_to_c' where id=%s "
                "and order_status='wait_review'", (order_id,))
    rows = fetch_all(
        "hexin_oms",
        "select id, package_no, coalesce(customs_mode, '') from oms_package "
        "where order_id=%s and del_flag='0' order by create_time desc",
        (order_id,),
    )
    if not rows:
        res = client.post("/oms/order/generatePackage", {
            "orderId": order_id, "dispatchType": "manual", "packages": pkgs,
            "warehouseId": WAREHOUSE_ID,
        })
        if not res.ok:
            raise chain.ChainError("package", res.msg or str(res))
        rows = fetch_all(
            "hexin_oms",
            "select id, package_no, coalesce(customs_mode, '') from oms_package "
            "where order_id=%s and del_flag='0' order by create_time desc",
            (order_id,),
        )
    if not rows:
        raise chain.ChainError("package", "生成包裹后查不到包裹")
    for package_id, _, customs in rows:
        if not customs:
            res = client.post("/oms/package/setCustomsMode", [package_id],
                              params={"customsMode": "9610"})
            if not res.ok:
                raise chain.ChainError("customs", res.msg or str(res))
    ctx = {"order_id": order_id, "packages": [{"id": r[0], "package_no": r[1]} for r in rows]}
    return _after_packages(client, ctx, execution, rate, remark, transfer, pick, do_notify)


def make(kind: str, execution: str, rate: int | None, remark: str,
         transfer: bool = True, pick: bool = True, do_notify: bool = True) -> dict:
    _apply_globals()
    client = HexinClient()
    external_no = "QC" + datetime.now().strftime("%m%d%H%M%S")
    ctx = {"external_no": external_no}

    ctx.update(chain_b2c.create_order(client, external_no))
    chain.approve_order(client, ctx)
    ctx["packages"] = chain_b2c.wait_or_generate_packages(client, ctx)

    return _after_packages(client, ctx, execution, rate, remark, transfer, pick, do_notify)


def _logistics_candidates(client, package_id: int) -> list[dict]:
    row = fetch_all(
        "hexin_oms",
        "select warehouse_id, customs_mode, platform_id, country_code, store_id, revenue_company_id "
        "from oms_package where id=%s",
        (package_id,),
    )[0]
    warehouse_id, customs, platform_id, country, store_id, company_id = row
    attrs_rows = fetch_all(
        "hexin_oms",
        "select distinct sys_sku_logistics_attr from oms_package_sku where package_id=%s",
        (package_id,),
    )
    attrs = ",".join(sorted({a.strip() for (a,) in attrs_rows if a and a.strip()}))
    from hexin_client import BASE_URL
    resp = client.session.get(
        f"{BASE_URL}/masterdata/logisticsType/match",
        params={
            "warehouseId": str(warehouse_id), "customsClearanceModel": customs,
            "sysSkuLogisticsAttrs": attrs, "platformId": str(platform_id),
            "countryCode": country, "storeId": str(store_id),
            "revenueCompanyId": str(company_id), "pageNum": 1, "pageSize": 200,
        },
        headers=client._headers(), timeout=60,
    )
    rows = resp.json().get("rows") or []
    return [r for r in rows
            if str(r.get("isB2d", "")).upper() != "Y"
            and str(r.get("isGroupPackage", "")).upper() != "Y"]


def _select_logistics(client, ctx) -> None:
    for pkg in ctx["packages"]:
        last = None
        for target in _logistics_candidates(client, pkg["id"]):
            res = client.post("/oms/package/selectLogisticsMethod", {
                "id": pkg["id"],
                "logisticsTypeId": target["id"],
                "logisticsMethod": target["typeName"],
                "fetchTrackingNo": False,
            })
            if res.ok:
                pkg["logistics_type_id"] = target["id"]
                client.post("/oms/package/fillTrackingNo",
                            {"id": pkg["id"], "trackingNo": ctx["external_no"]})
                break
            last = res.msg
        else:
            raise chain.ChainError("logistics", f"没有可用 B2C 物流方式：{last}")


def _after_packages(client, ctx, execution, rate, remark, transfer, pick, do_notify):
    ctx.setdefault("external_no", str(ctx.get("order_id") or ctx["packages"][0]["package_no"]))
    for pkg in ctx["packages"]:
        body = {
            "packageId": pkg["id"],
            "needQc": True,
            "inspectionCategory": "pkg_normal",
            "execution": execution,
            "remark": remark,
            "transferred": False,
            "shortage": False,
        }
        if execution == "sampling":
            body["rate"] = rate
        res = client.post("/oms/packageQc/requirement", body)
        if not res.ok:
            raise chain.ChainError("requirement", res.msg or str(res))

    result = {
        "external_no": ctx.get("external_no"),
        "order_id": ctx.get("order_id"),
        "order_no": ctx.get("order_no"),
        "packages": [],
    }
    if not transfer:
        result["packages"] = [
            {"package_id": p["id"], "package_no": p["package_no"]} for p in ctx["packages"]
        ]
        return result

    _select_logistics(client, ctx)
    chain.transfer(client, ctx)

    out_nos = [p["out_no"] for p in ctx["packages"]]
    plan_ids = _wait_plan_ids(out_nos)
    chain.bind_and_print(client, ctx)
    if pick:
        chain.complete_pick(client, ctx)

    requirement_rows = fetch_all(
        "hexin_oms",
        "select package_id, outbound_order_id, inspection_category, qc_execution, sample_rate, remark "
        "from oms_package_qc_requirement where package_id = any(%s)",
        ([p["id"] for p in ctx["packages"]],),
    )
    by_pkg = {row[0]: row for row in requirement_rows}
    for pkg in ctx["packages"]:
        req = by_pkg.get(pkg["id"])
        outbound_id = req[1] if req else None
        item = {
            "package_id": pkg["id"],
            "package_no": pkg["package_no"],
            "out_no": pkg["out_no"],
            "outbound_id": outbound_id,
            "plan_ids": plan_ids,
        }
        if do_notify and outbound_id:
            res = client.post("/oms/packageQc/notify", params={"outboundId": outbound_id})
            if not res.ok:
                raise chain.ChainError("notify", res.msg or str(res))
            item["qc_id"] = res.data
            qc_rows = fetch_all(
                "hexin_oms",
                "select qc_order_no, status from oms_qc_inspection where id=%s",
                (res.data,),
            )
            item["qc_no"] = qc_rows[0][0] if qc_rows else None
        result["packages"].append(item)
    return result


def notify(outbound_id: int) -> dict:
    client = HexinClient()
    res = client.post("/oms/packageQc/notify", params={"outboundId": outbound_id})
    if not res.ok:
        raise chain.ChainError("notify", res.msg or str(res))
    rows = fetch_all(
        "hexin_oms",
        "select qc_order_no, status from oms_qc_inspection where id=%s",
        (res.data,),
    )
    return {"qc_id": res.data, "qc_no": rows[0][0] if rows else None,
            "status": rows[0][1] if rows else None}


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make")
    m.add_argument("--kind", default="b2c")
    m.add_argument("--order-id", type=int, default=None)
    m.add_argument("--execution", default="full_inspection")
    m.add_argument("--rate", type=int, default=None)
    m.add_argument("--remark", default="T-16603 回归造数")
    m.add_argument("--no-transfer", action="store_true")
    m.add_argument("--no-pick", action="store_true")
    m.add_argument("--no-notify", action="store_true")
    m.add_argument("--keep-fulfillment", action="store_true",
                   help="保留订单原发货方式（不改成 b_to_c），用于验证 self_ship 链路")
    n = sub.add_parser("notify")
    n.add_argument("--outbound-id", type=int, required=True)
    args = parser.parse_args()

    if args.cmd == "make":
        if args.order_id:
            out = make_from_order(args.order_id, args.execution, args.rate, args.remark,
                                  transfer=not args.no_transfer, pick=not args.no_pick,
                                  do_notify=not args.no_notify,
                                  force_b_to_c=not args.keep_fulfillment)
        else:
            out = make(args.kind, args.execution, args.rate, args.remark,
                       transfer=not args.no_transfer, pick=not args.no_pick,
                       do_notify=not args.no_notify)
    else:
        out = notify(args.outbound_id)
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
