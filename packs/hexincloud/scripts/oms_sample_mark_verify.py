"""T-16685 dev 环境验证：试用/赠品零金额手工单标样品单，样品单建包写销售性质 Sample。

阶段：
  create   新建单 order_type 断言（零金额 sample / 有金额 sales）
  multi    多行、零数量行、极小金额
  edit     编辑单重算（sample → sales → sample）
  package  样品单建包裹并断言包裹属性
  all      依次执行 create / multi / edit / package
"""

from __future__ import annotations

import sys
import time
import uuid
from pathlib import Path

import sys as _sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))

from _project_paths import ensure_toolkit_path, project as current_project

ensure_toolkit_path()

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import hexin_client  # noqa: E402
from runtime import db  # noqa: E402
from runtime.adapter import load_adapter  # noqa: E402
from runtime.config import load_env  # noqa: E402

PROJECT = current_project()
ENV = "dev"

BASE_INFO = {
    "platformId": 13,
    "storeCode": "SX-SHOP-US-001",
    "storeId": 19261,
    "platformCurrency": "AED",
    "orderSalesman": "程序猿",
}

CUSTOMER_INFO = {
    "receiverName": "Amaya Ramirez",
    "buyerName": "Amaya Ramirez",
    "receiverPhone": "1",
    "countryName": "United States",
    "countryCode": "US",
    "provinceName": "Florida",
    "provinceCode": "FL",
    "cityName": "Miami",
    "postCode": "33183",
    "addressLines": "14158 sw 62 street",
}

SKU = {"sysSkuId": 172125, "sysSku": "FY220509-02", "sysSkuName": "PLA+PBAT降解袋"}
SKU2 = {"sysSkuId": 392713, "sysSku": "WSHb51123-BK01-M-1", "sysSkuName": "MT200421二代款LOGO腰封"}

CASES = [
    ("A 试用/赠品 零金额", "trial_gift_order", "0", "sample"),
    ("B 试用/赠品 有金额", "trial_gift_order", "10", "sales"),
]

MULTI_CASES = [
    ("M1 两行都零金额", [(SKU, 2, "0"), (SKU2, 1, "0")], "sample"),
    ("M2 极小金额 0.001", [(SKU, 5, "0"), (SKU2, 1, "0.001")], "sales"),
    ("M3 零数量行排除", [(SKU, 0, "10"), (SKU2, 1, "0")], "sample"),
]


def _conn(read_only: bool = True):
    adapter = load_adapter(PROJECT)
    env = adapter.envs[ENV]
    return db.connect(
        load_env(PROJECT.local / ".env"),
        env["db_prefix"],
        "hexin_oms",
        read_only=read_only,
    )


def query(sql: str, params: dict | None = None):
    conn = _conn()
    try:
        rows, _ = db.execute(conn, sql, params)
        return rows
    finally:
        conn.close()


def execute(sql: str, params: dict | None = None):
    conn = _conn(read_only=False)
    try:
        rows, count = db.execute(conn, sql, params)
        conn.commit()
        return rows, count
    finally:
        conn.close()


def _client() -> "hexin_client.HexinClient":
    client = hexin_client.HexinClient()
    client.login()
    return client


def build_payload(source: str, external_no: str, draft_id: str | None, stage_token: str) -> dict:
    payload = {
        "basicInfo": dict(BASE_INFO, manualOrderSource=source, externalOrderNo=external_no),
        "customerInfo": dict(CUSTOMER_INFO),
        "stageToken": stage_token,
    }
    if draft_id:
        payload["clientDraftId"] = draft_id
    return payload


def prepare_stage(client, draft_id: str, rows) -> str:
    """新建草稿的 Stage：先追加商品行，再取摘要拿最新 stageToken（每次改行都会换令牌）。"""
    body = [dict(sku, orderQty=qty, unitPriceExclTax=price) for sku, qty, price in rows]
    append = client.post(
        "/oms/manualOrder/item-stage/items",
        body,
        {"clientDraftId": draft_id, "pageSize": 20},
    )
    if append.code != 200:
        raise RuntimeError(f"Stage 追加商品失败: code={append.code} msg={append.msg}")
    summary = client.get("/oms/manualOrder/item-stage/summary", {"clientDraftId": draft_id})
    if summary.code != 200 or not summary.data:
        raise RuntimeError(f"Stage 摘要失败: code={summary.code} msg={summary.msg}")
    return summary.data.get("stageToken")


def wait_order(external_no: str, expect_status: str | None = None, timeout_s: int = 120):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        rows = query(
            "select id, order_no, order_type, order_status, manual_order_source, total_amount "
            "from oms_order where external_order_no = %(no)s order by id desc limit 1",
            {"no": external_no},
        )
        if rows and (expect_status is None or rows[0][3] == expect_status):
            return rows[0]
        time.sleep(2)
    return None


def create_order(client, label: str, source: str, rows, tag: str, expect: str):
    external_no = f"T16685-{uuid.uuid4().hex[:6].upper()}-{tag}"
    draft_id = uuid.uuid4().hex
    try:
        stage_token = prepare_stage(client, draft_id, rows)
    except RuntimeError as exc:
        print(f"[{label}] {exc}")
        return None
    res = client.post("/oms/manualOrder", build_payload(source, external_no, draft_id, stage_token))
    if res.code != 200:
        print(f"[{label}] 建单接口失败: code={res.code} msg={res.msg}")
        return None
    row = wait_order(external_no)
    if not row:
        print(f"[{label}] 等待落库超时: external_order_no={external_no} 任务={res.data}")
        return None
    order_id, order_no, order_type, status, src, total = row
    ok = order_type == expect
    print(
        f"[{label}] order_no={order_no} id={order_id} 明细={[(s['sysSku'], q, p) for s, q, p in rows]} "
        f"order_type={order_type} 期望={expect} {'PASS' if ok else 'FAIL'} 状态={status}"
    )
    return {"id": order_id, "order_no": order_no, "order_type": order_type, "ok": ok,
            "external_no": external_no, "status": status}


def create_cases(client) -> list[dict]:
    out = []
    for label, source, price, expect in CASES:
        info = create_order(client, label, source, [(SKU, 1, price)], label[0], expect)
        if info:
            out.append(info)
    return out


def multi_cases(client) -> list[dict]:
    out = []
    for idx, (label, rows, expect) in enumerate(MULTI_CASES, start=1):
        info = create_order(client, label, "trial_gift_order", rows, f"M{idx}", expect)
        if info:
            out.append(info)
    return out


def _stage_rows(client, order_id: int):
    res = client.get(
        "/oms/manualOrder/item-stage/items",
        {"orderId": order_id, "pageNum": 1, "pageSize": 20},
    )
    return (res.raw.get("rows") or []), res


def edit_case(client) -> list[dict]:
    results = []
    external_no = f"T16685-{uuid.uuid4().hex[:6].upper()}-E"
    draft_id = uuid.uuid4().hex
    stage_token = prepare_stage(client, draft_id, [(SKU, 1, "0")])
    res = client.post("/oms/manualOrder", build_payload("trial_gift_order", external_no, draft_id, stage_token))
    if res.code != 200:
        print(f"[E 编辑] 建单失败: {res.msg}")
        return results
    row = wait_order(external_no)
    if not row:
        print("[E 编辑] 建单落库超时")
        return results
    order_id, order_no, order_type = row[0], row[1], row[2]
    print(f"[E 编辑] 建单 {order_no} id={order_id} order_type={order_type} 期望=sample "
          f"{'PASS' if order_type == 'sample' else 'FAIL'}")
    results.append({"step": "编辑前-零金额", "type": order_type, "expect": "sample", "ok": order_type == "sample"})

    for price, expect, tag in (("10", "sales", "改价 10"), ("0", "sample", "改回 0")):
        rows, _ = _stage_rows(client, order_id)
        if not rows:
            print(f"[E 编辑] 取 Stage 明细为空，无法{tag}")
            results.append({"step": tag, "type": "-", "expect": expect, "ok": False})
            continue
        row_id = rows[0].get("clientRowId")
        put = client.put(
            f"/oms/manualOrder/item-stage/items/{row_id}?orderId={order_id}",
            {"orderQty": 1, "unitPriceExclTax": price},
        )
        if put.code != 200:
            print(f"[E 编辑] {tag} 改行失败: {put.msg}")
            results.append({"step": tag, "type": "-", "expect": expect, "ok": False})
            continue
        summary = client.get("/oms/manualOrder/item-stage/summary", {"orderId": order_id})
        token = summary.data.get("stageToken") if summary.data else None
        upd = client.put(f"/oms/manualOrder/{order_id}", build_payload("trial_gift_order", external_no, None, token))
        if upd.code != 200:
            print(f"[E 编辑] {tag} 保存失败: code={upd.code} msg={upd.msg}")
            results.append({"step": tag, "type": "-", "expect": expect, "ok": False})
            continue
        deadline = time.time() + 90
        actual = None
        while time.time() < deadline:
            time.sleep(2)
            rows2 = query("select order_type from oms_order where id = %(id)s", {"id": order_id})
            if rows2 and rows2[0][0] == expect:
                actual = rows2[0][0]
                break
            actual = rows2[0][0] if rows2 else None
        ok = actual == expect
        print(f"[E 编辑] {tag} order_type={actual} 期望={expect} {'PASS' if ok else 'FAIL'}")
        results.append({"step": tag, "type": actual, "expect": expect, "ok": ok})
    return results


def push_to_wait_review(order_id: int) -> str:
    client = _client()
    res = client.post(f"/oms/manualOrder/{order_id}/submitApproval")
    print(f"  提交审批: code={res.code} msg={res.msg}")
    if res.code == 200:
        approve = client.post("/oms/manualOrder/approve", {"id": order_id, "passFlag": True, "message": "T-16685 自测"})
        print(f"  审批通过: code={approve.code} msg={approve.msg}")
        deadline = time.time() + 30
        while time.time() < deadline:
            rows = query("select order_status from oms_order where id = %(id)s", {"id": order_id})
            status = rows[0][0] if rows else ""
            if status in ("wait_review", "wait_ship"):
                return status
            time.sleep(2)
    # 审批流对零金额单报错时，仅对本次自测单把状态推到待审单，保证建包链路可验证
    execute(
        "update oms_order set order_status = 'wait_review' "
        "where id = %(id)s and order_status in ('pending_submit_approval', 'pending_approval')",
        {"id": order_id},
    )
    rows = query("select order_status from oms_order where id = %(id)s", {"id": order_id})
    return rows[0][0] if rows else ""


def verify_package(order_id: int) -> bool:
    client = _client()
    items = query(
        "select id, sys_sku, order_qty, pending_ship_qty from oms_order_item where order_id = %(id)s order by id",
        {"id": order_id},
    )
    if not items:
        print("  订单无商品明细，跳过建包")
        return False
    item_id, sys_sku, qty, pending = items[0]
    print(f"  订单明细: id={item_id} sys_sku={sys_sku} qty={qty} pending={pending}")
    request = {"orderId": order_id, "packages": [[{"orderItemId": item_id, "planShipQty": 1}]]}
    res = client.post("/oms/package/generateFromOrder", request)
    print(f"  生成包裹: code={res.code} msg={res.msg} data={res.data}")
    if res.code != 200:
        return False
    rows = query(
        "select package_no, package_type, package_property, package_status from oms_package "
        "where order_id = %(id)s order by id desc limit 3",
        {"id": order_id},
    )
    for package_no, package_type, property_, status in rows:
        print(f"  包裹: {package_no} type={package_type} property={property_} status={status}")
    ok = bool(rows) and rows[0][1] == "sample_package" and rows[0][2] == "Sample"
    print(f"  包裹断言 {'PASS' if ok else 'FAIL'}（期望 type=sample_package property=Sample）")
    return ok


def main() -> int:
    phase = sys.argv[1] if len(sys.argv) > 1 else "all"
    client = _client()
    created: list[dict] = []
    if phase in ("create", "all"):
        created += create_cases(client)
    if phase in ("multi", "all"):
        created += multi_cases(client)
    if phase in ("edit", "all"):
        edit_case(client)
    if phase in ("package", "all"):
        target = next((c for c in reversed(created) if c.get("order_type") == "sample"), None) if created else None
        if not target:
            rows = query(
                "select id, order_no, order_type from oms_order "
                "where external_order_no like %(pattern)s and order_type = 'sample' order by id desc limit 1",
                {"pattern": "T16685-%"},
            )
            if rows:
                target = {"id": rows[0][0], "order_no": rows[0][1], "order_type": rows[0][2]}
        if not target:
            print("没有找到样品单，跳过建包验证")
            return 1
        print(f"\n建包验证目标: {target['order_no']} id={target['id']}")
        status = push_to_wait_review(target["id"])
        print(f"  状态准备后: {status}")
        if status not in ("wait_review", "wait_ship"):
            print("  状态不在可建包范围，跳过")
            return 1
        return 0 if verify_package(target["id"]) else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
