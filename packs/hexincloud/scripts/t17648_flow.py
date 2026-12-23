"""T-17648 dev 验证：B2C 组包单核单后驳回回待核单，核单占用应释放。

用法：
  python t17648_flow.py prepare   # 造单到待推送封箱（PACKING_OUT + WAIT_PUSH_SEAL）
  python t17648_flow.py inspect   # 查看当前计划/出库单核单字段
  python t17648_flow.py reject    # 驳回，回待核单
  python t17648_flow.py verify    # 校验驳回后 cker/ck 起止时间已清空、数量重量保留
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
os.environ["HEXIN_DB_PREFIX"] = "DEV"

import chain as ch  # noqa: E402
import chain_b2c as b2c  # noqa: E402
import hexin_client as hc  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import execute, fetch_all  # noqa: E402
from _project_paths import workspace_scripts_dir

STATE_FILE = workspace_scripts_dir() / "t17648_state.json"

GROUP_STORE_ID = 19027
GROUP_STORE_CODE = "FG-AMZ-US-A17"
GROUP_PLATFORM_ID = 1
GROUP_CUSTOMS = "0110"
GROUP_TYPE_ID = 277

ENV = {
    "base_url": "http://192.168.66.11/dev-api",
    "db_prefix": "DEV",
    "sku_id": 260687,
    "sku": "MT230039-BK1-5XL",
    "sku_name": "无缝细肩带背心（MT2200702件装组合套装）",
    "warehouse_id": 565,
}


def _apply() -> None:
    b2c._apply_env({"env": ENV})
    b2c.STORE_ID, b2c.STORE_CODE, b2c.PLATFORM_ID = GROUP_STORE_ID, GROUP_STORE_CODE, GROUP_PLATFORM_ID


def _state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def _save(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def _api(client: HexinClient, method: str, path: str, **kw):
    resp = client.session.request(
        method, f"{hc.BASE_URL}{path}", headers=client._headers(), timeout=120, **kw)
    data = resp.json()
    if data.get("code") != 200:
        raise RuntimeError(f"{path}: {data.get('msg')}")
    return data.get("data")


def _to_group_customs(client: HexinClient, pkg: dict) -> None:
    pid = pkg["id"]
    flag = fetch_all(
        "hexin_oms",
        "select logistics_order_flag, logistics_type_id from oms_package where id=%s", (pid,))[0]
    if flag[0] == "Y":
        _api(client, "POST", f"/oms/package/interceptPackage/{pid}")
    try:
        _api(client, "POST", "/oms/package/clearShippingWarehouse", json=[pid])
    except RuntimeError:
        pass
    _api(client, "POST", "/oms/package/setCustomsMode", json=[pid],
         params={"customsMode": GROUP_CUSTOMS})
    _api(client, "POST", "/oms/package/selectShippingWarehouse",
         json={"id": pid, "warehouseId": b2c.WAREHOUSE_ID, "warehouseName": str(b2c.WAREHOUSE_ID)})


def _select_group_logistics(client: HexinClient, ctx: dict) -> None:
    for pkg in ctx["packages"]:
        row = fetch_all(
            "hexin_oms",
            "select warehouse_id, customs_mode, platform_id, country_code, store_id, revenue_company_id "
            "from oms_package where id=%s", (pkg["id"],))[0]
        attrs_rows = fetch_all(
            "hexin_oms",
            "select distinct sys_sku_logistics_attr from oms_package_sku where package_id=%s",
            (pkg["id"],))
        attrs = ",".join(sorted({a.strip() for (a,) in attrs_rows if a and a.strip()}))
        w, customs, platform_id, country, store_id, company_id = row
        resp = client.session.get(
            f"{hc.BASE_URL}/masterdata/logisticsType/match",
            params={"warehouseId": str(w), "customsClearanceModel": customs,
                    "sysSkuLogisticsAttrs": attrs, "platformId": str(platform_id),
                    "countryCode": country, "storeId": str(store_id),
                    "revenueCompanyId": str(company_id), "pageNum": 1, "pageSize": 200},
            headers=client._headers(), timeout=60)
        groups = [r for r in (resp.json().get("rows") or [])
                  if str(r.get("isGroupPackage", "")).upper() == "Y"]
        if not groups:
            raise RuntimeError("匹配不到组包线（检查平台/报关模式 0110/仓库）")
        target = next((r for r in groups if r["id"] == GROUP_TYPE_ID), groups[0])
        ch._post(client, "logistics", "/oms/package/selectLogisticsMethod", {
            "id": pkg["id"], "logisticsTypeId": target["id"],
            "logisticsMethod": target["typeName"], "fetchTrackingNo": False})
        pkg["logistics_type_id"] = target["id"]
        ch._post(client, "tracking", "/oms/package/fillTrackingNo",
                 {"id": pkg["id"], "trackingNo": ctx["external_no"]})
        _ensure_label(pkg["id"])


def _ensure_label(package_id: int) -> None:
    """dev 物流网关无 provider，补一条面单附件记录，让转仓文档门槛通过（仅测试数据）。"""
    if fetch_all(
        "hexin_resource",
        "select oss_id from sys_oss where biz_id=%s and biz_type='package_shipping_label' and del_flag='0'",
        (package_id,),
    ):
        return
    oss_id = int(time.time() * 1_000_000) + package_id % 1000
    execute(
        "hexin_resource",
        "insert into sys_oss (oss_id, file_name, original_name, file_suffix, url, service, "
        "source_flag, version, create_time, update_time, del_flag, biz_id, biz_type) "
        "values (%s, %s, %s, %s, %s, 'minio', 'OMS_PACKAGE', 0, now(), now(), '0', %s, %s)",
        (
            oss_id,
            "2026/12/02/1eb43ad688254259bc0f25731cef4253.jpg",
            f"T17648_label_{package_id}.jpg",
            ".jpg",
            "http://192.168.66.10:9000/oms/2026/12/02/1eb43ad688254259bc0f25731cef4253.jpg",
            package_id,
            "package_shipping_label",
        ),
    )
    print(f"[data] 已补面单附件 package={package_id} oss={oss_id}", flush=True)


def cmd_prepare() -> None:
    _apply()
    client = HexinClient()
    client.login(force=True)
    external_no = "T17648" + time.strftime("%m%d%H%M%S")
    ctx = {"external_no": external_no}
    stage = lambda name: print(f"[stage] {name}", flush=True)

    stage("创建订单")
    ctx.update(b2c.create_order(client, external_no))
    stage("提交审批")
    ch.approve_order(client, ctx)
    stage("等待包裹")
    ctx["packages"] = b2c.wait_or_generate_packages(client, ctx)
    stage("改报关模式 0110 + 清空发货仓")
    for pkg in ctx["packages"]:
        _to_group_customs(client, pkg)
    stage("选择组包线")
    _select_group_logistics(client, ctx)
    stage("转仓")
    ch.transfer(client, ctx)
    stage("绑定拣货员并打印")
    ch.bind_and_print(client, ctx)
    stage("完成拣货")
    ch.complete_pick(client, ctx)
    stage("核单称重")
    ch.scan_and_check(client, ctx)

    out_nos = [p["out_no"] for p in ctx["packages"]]
    stage("等待到待推送封箱")
    orders = []
    for _ in range(30):
        orders = fetch_all(
            "hexin_wms",
            "select out_no, out_status, pack_sub_status from wms_order_out "
            "where out_no = any(%s) and del_flag='0'", (out_nos,))
        if orders and all(r[1] == "PACKING_OUT" and r[2] == "WAIT_PUSH_SEAL" for r in orders):
            break
        time.sleep(2)
    if not orders or not all(r[1] == "PACKING_OUT" and r[2] == "WAIT_PUSH_SEAL" for r in orders):
        raise RuntimeError(f"未到待推送封箱: {orders}")

    plans = _plan_rows(out_nos)
    state = {
        "external_no": external_no,
        "order_id": ctx["order_id"],
        "order_no": ctx.get("order_no"),
        "out_nos": out_nos,
        "packages": ctx["packages"],
        "orders": orders,
        "plans": plans,
    }
    _save(state)
    print(json.dumps(state, ensure_ascii=False, indent=2, default=str))


def _plan_rows(out_nos: list[str]) -> list[dict]:
    rows = fetch_all(
        "hexin_wms",
        "select p.id, p.outbound_order_no, p.cker_id, p.ck_start_time, p.ck_end_time, "
        "p.ck_weight, p.update_by, p.update_time "
        "from wms_picking_plan p where p.outbound_order_no = any(%s) and p.del_flag='0'",
        (out_nos,))
    return [dict(zip(
        ["id", "outbound_order_no", "cker_id", "ck_start_time", "ck_end_time",
         "ck_weight", "update_by", "update_time"], row)) for row in rows]


def _detail_rows(out_nos: list[str]) -> list[dict]:
    rows = fetch_all(
        "hexin_wms",
        "select outbound_order_no, picking_order_no, picking_sku, operation_qty, ck_qty "
        "from wms_picking_detail where outbound_order_no = any(%s) and del_flag='0'",
        (out_nos,))
    return [dict(zip(["outbound_order_no", "picking_order_no", "picking_sku",
                      "operation_qty", "ck_qty"], row)) for row in rows]


def cmd_inspect() -> None:
    state = _state()
    out_nos = state["out_nos"]
    print(json.dumps({
        "out_nos": out_nos,
        "orders": fetch_all(
            "hexin_wms",
            "select out_no, out_status, pack_sub_status from wms_order_out "
            "where out_no = any(%s) and del_flag='0'", (out_nos,)),
        "plans": _plan_rows(out_nos),
        "details": _detail_rows(out_nos),
    }, ensure_ascii=False, indent=2, default=str))


def cmd_reject() -> None:
    _apply()
    state = _state()
    plan_ids = [p["id"] for p in state["plans"]]
    client = HexinClient()
    client.login(force=True)
    res = client.post("/wms/firstLegGroupPack/rejectPackage", {"planIds": plan_ids})
    print(f"reject code={res.code} msg={res.msg} data={res.data}")


def cmd_verify() -> None:
    state = _state()
    before_plans = {p["id"]: p for p in state.get("plans", [])}
    out_nos = state["out_nos"]
    orders = fetch_all(
        "hexin_wms",
        "select out_no, out_status, pack_sub_status from wms_order_out "
        "where out_no = any(%s) and del_flag='0'", (out_nos,))
    plans = _plan_rows(out_nos)
    details = _detail_rows(out_nos)
    print(json.dumps({"orders": orders, "plans": plans, "details": details},
                     ensure_ascii=False, indent=2, default=str))

    problems = []
    for order in orders:
        if order[1] != "WAIT_CHECK":
            problems.append(f"{order[0]} out_status={order[1]}，期望 WAIT_CHECK")
    for plan in plans:
        if plan["cker_id"] is not None:
            problems.append(f"plan {plan['id']} cker_id={plan['cker_id']}，期望 NULL")
        if plan["ck_start_time"] is not None:
            problems.append(f"plan {plan['id']} ck_start_time 未清空")
        if plan["ck_end_time"] is not None:
            problems.append(f"plan {plan['id']} ck_end_time 未清空")
    for detail in details:
        if not detail["ck_qty"] or float(detail["ck_qty"]) <= 0:
            problems.append(f"detail {detail['picking_order_no']} ck_qty={detail['ck_qty']}，期望保留")
    print("\nRESULT:", "PASS" if not problems else "FAIL")
    for p in problems:
        print(" -", p)


def cmd_recover() -> None:
    rows = fetch_all(
        "hexin_wms",
        "select p.outbound_order_no from wms_picking_plan p "
        "join wms_order_out o on o.out_no = p.outbound_order_no and o.del_flag='0' "
        "where p.external_order_no is not null and position('T17648' in p.external_order_no)=1 "
        "and p.del_flag='0' and o.out_status='PACKING_OUT' and o.pack_sub_status='WAIT_PUSH_SEAL' "
        "order by p.create_time desc",
    )
    out_nos = [r[0] for r in rows]
    if not out_nos:
        raise RuntimeError("没有找到待推送封箱的 T17648 单据")
    # 只取同一单（最新的 external_order_no）的计划
    ext = fetch_all(
        "hexin_wms",
        "select external_order_no from wms_picking_plan where outbound_order_no=%s and del_flag='0' limit 1",
        (out_nos[0],),
    )[0][0]
    out_nos = [
        r[0] for r in fetch_all(
            "hexin_wms",
            "select outbound_order_no from wms_picking_plan "
            "where external_order_no=%s and del_flag='0'", (ext,))
    ]
    orders = fetch_all(
        "hexin_wms",
        "select out_no, out_status, pack_sub_status from wms_order_out "
        "where out_no = any(%s) and del_flag='0'", (out_nos,))
    state = {
        "external_no": ext,
        "out_nos": out_nos,
        "orders": orders,
        "plans": _plan_rows(out_nos),
    }
    _save(state)
    print(json.dumps(state, ensure_ascii=False, indent=2, default=str))


def cmd_simulate_legacy() -> None:
    """模拟修复前的历史异常态：待核单行同时有核单人与上次核单结束时间。"""
    state = _state()
    for plan in state["plans"]:
        execute(
            "hexin_wms",
            "update wms_picking_plan set cker_id=1, ck_start_time=now() - interval '10 minutes', "
            "ck_end_time=now() - interval '5 minutes', update_by=1, update_time=now() where id=%s",
            (plan["id"],),
        )
    print("simulated legacy state:", json.dumps(_plan_rows(state["out_nos"]), ensure_ascii=False, default=str))


def cmd_clear_simulated() -> None:
    state = _state()
    for plan in state["plans"]:
        execute(
            "hexin_wms",
            "update wms_picking_plan set cker_id=null, ck_start_time=null, ck_end_time=null, "
            "update_time=now() where id=%s",
            (plan["id"],),
        )
    print("cleared:", json.dumps(_plan_rows(state["out_nos"]), ensure_ascii=False, default=str))


def cmd_recheck() -> None:
    """重新核单，把单据从待核单送回待推送封箱，供演示驳回。"""
    _apply()
    state = _state()
    out_no = state["out_nos"][0]
    row = fetch_all(
        "hexin_wms",
        "select p.package_no, p.warehouse_id, p.logistics_type_id "
        "from wms_picking_plan p where p.outbound_order_no=%s and p.del_flag='0'", (out_no,))[0]
    package_no, warehouse_id, logistics_type_id = row
    client = HexinClient()
    client.login(force=True)
    res = client.post("/wms/checkTask/scanPackage", {
        "packageNo": package_no, "warehouseId": warehouse_id,
        "logisticsTypeId": logistics_type_id})
    if not res.ok:
        raise RuntimeError(f"核单扫描失败: {res.msg}")
    res = client.post("/wms/checkTask/submitWeight/package", {
        "packageNo": package_no, "ckWeight": 1, "outboundOrderNo": out_no})
    if not res.ok:
        raise RuntimeError(f"核单称重失败: {res.msg}")
    for _ in range(25):
        orders = fetch_all(
            "hexin_wms",
            "select out_no, out_status, pack_sub_status from wms_order_out "
            "where out_no=%s and del_flag='0'", (out_no,))
        if orders and orders[0][1] == "PACKING_OUT" and orders[0][2] == "WAIT_PUSH_SEAL":
            print(json.dumps({"orders": orders, "plans": _plan_rows([out_no])},
                             ensure_ascii=False, default=str))
            return
        time.sleep(2)
    raise RuntimeError(f"未回到待推送封箱: {orders}")


def cmd_reset_wait_check() -> None:
    """把单据重置为待核单且无占用，作为演示起点。"""
    _apply()
    state = _state()
    out_no = state["out_nos"][0]
    orders = fetch_all(
        "hexin_wms",
        "select out_status, pack_sub_status from wms_order_out where out_no=%s and del_flag='0'",
        (out_no,))
    if orders and orders[0][1] == "WAIT_PUSH_SEAL":
        plan_ids = [p["id"] for p in state["plans"]]
        client = HexinClient()
        client.login(force=True)
        res = client.post("/wms/firstLegGroupPack/rejectPackage", {"planIds": plan_ids})
        if not res.ok:
            raise RuntimeError(f"重置驳回失败: {res.msg}")
    execute(
        "hexin_wms",
        "update wms_picking_plan set cker_id=null, ck_start_time=null, ck_end_time=null, "
        "update_time=now() where outbound_order_no=%s and del_flag='0'",
        (out_no,))
    for _ in range(20):
        orders = fetch_all(
            "hexin_wms",
            "select out_status, pack_sub_status from wms_order_out where out_no=%s and del_flag='0'",
            (out_no,))
        if orders and orders[0][0] == "WAIT_CHECK":
            print(json.dumps({"orders": orders, "plans": _plan_rows([out_no])},
                             ensure_ascii=False, default=str))
            return
        time.sleep(1)
    raise RuntimeError(f"未回到待核单: {orders}")


def cmd_prepare_wait_check() -> None:
    """按正常业务流程造一张新 B2C 组包单，停在待核单（不核单）。"""
    _apply()
    client = HexinClient()
    client.login(force=True)
    external_no = "T17648" + time.strftime("%m%d%H%M%S")
    ctx = {"external_no": external_no}
    stage = lambda name: print(f"[stage] {name}", flush=True)

    stage("创建订单")
    ctx.update(b2c.create_order(client, external_no))
    stage("提交审批")
    ch.approve_order(client, ctx)
    stage("等待包裹")
    ctx["packages"] = b2c.wait_or_generate_packages(client, ctx)
    stage("改报关模式 0110 + 清空发货仓")
    for pkg in ctx["packages"]:
        _to_group_customs(client, pkg)
    stage("选择组包线")
    _select_group_logistics(client, ctx)
    stage("转仓")
    ch.transfer(client, ctx)
    stage("绑定拣货员并打印")
    ch.bind_and_print(client, ctx)
    stage("完成拣货")
    ch.complete_pick(client, ctx)

    out_nos = [p["out_no"] for p in ctx["packages"]]
    orders = []
    for _ in range(30):
        orders = fetch_all(
            "hexin_wms",
            "select out_no, out_status, pack_sub_status from wms_order_out "
            "where out_no = any(%s) and del_flag='0'", (out_nos,))
        if orders and all(r[1] == "WAIT_CHECK" for r in orders):
            break
        time.sleep(2)
    if not orders or not all(r[1] == "WAIT_CHECK" for r in orders):
        raise RuntimeError(f"未到待核单: {orders}")

    plans = _plan_rows(out_nos)
    state = {
        "external_no": external_no,
        "order_id": ctx["order_id"],
        "order_no": ctx.get("order_no"),
        "out_nos": out_nos,
        "packages": ctx["packages"],
        "orders": orders,
        "plans": plans,
    }
    _save(state)
    print(json.dumps(state, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "inspect"
    {"prepare": cmd_prepare, "inspect": cmd_inspect,
     "prepare_wait_check": cmd_prepare_wait_check,
     "reject": cmd_reject, "verify": cmd_verify,
     "recover": cmd_recover,
     "recheck": cmd_recheck,
     "reset_wait_check": cmd_reset_wait_check,
     "simulate_legacy": cmd_simulate_legacy,
     "clear_simulated": cmd_clear_simulated}[action]()
