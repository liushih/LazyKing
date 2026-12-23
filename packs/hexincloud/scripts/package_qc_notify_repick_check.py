"""T-16603 补拣完成按拣货数自动建单（notifyRepick）。"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import sys as _sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))

from _project_paths import query_script, repo_root, toolkit_python

ROOT = repo_root()
PY = toolkit_python()
QUERY = query_script()
CLIENT_ID = "e5cd7e4891bf95d1d19206ce24a7b32e"

PICKING_ID = os.environ.get("QC_REPICK_PICKING_ID", "905004418745909290")
OUTBOUND_ID = os.environ.get("QC_REPICK_OUTBOUND_ID", "905004410281840675")
OUTBOUND_NO = os.environ.get("QC_REPICK_OUTBOUND_NO", "WOS26110201001")
SKU = os.environ.get("QC_REPICK_SKU", "SY220002-GY1-4XL-2")
WAREHOUSE_ID = os.environ.get("QC_REPICK_WAREHOUSE_ID", "565")


def _sql(statement: str) -> list[str]:
    cmd = [str(PY), str(QUERY), "--env", "dev",
           "--db", "hexin_oms", "--sql", statement]
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    return [line for line in out.splitlines() if line and "行，影响" not in line]


def _post(ctx, picks: list[dict]) -> dict:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    url = (f"{base}/dev-api/oms/packageQc/notifyRepick?pickingId={PICKING_ID}"
           f"&sourceType=order&outboundId={OUTBOUND_ID}")
    result = page.evaluate(
        """async ([url, body, clientId]) => {
            const token = localStorage.getItem('Admin-Token');
            const response = await fetch(url, {
                method: 'POST',
                headers: {
                    'Authorization': 'Bearer ' + token,
                    'clientid': clientId,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify(body)
            });
            return {status: response.status, body: await response.text()};
        }""",
        [url, picks, CLIENT_ID],
    )
    if result["status"] != 200:
        raise AssertionError(f"notifyRepick HTTP {result['status']}：{result['body'][:300]}")
    return json.loads(result["body"])


def check_notify_repick(ctx) -> None:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    page.goto(f"{base}/purchase/qc/packageQc")
    page.locator(".delivery-status-tab").first.wait_for(state="visible", timeout=30000)

    created = _post(ctx, [{"sku": SKU, "qty": 1}])
    if created.get("code") != 200 or not created.get("data"):
        raise AssertionError(f"补拣建单失败：{json.dumps(created, ensure_ascii=False)[:400]}")
    qc_id = created["data"]

    rows = _sql(
        "select i.qc_order_no, i.status, i.related_picking_order_no, i.inspection_category, "
        "i.qc_execution, coalesce(i.sample_rate::text, '<null>'), coalesce(i.qc_remark, '<null>'), "
        "i.warehouse_id, g.sku, g.inspect_qty, g.ship_qty, p.outbound_no, p.outbound_type "
        "from oms_qc_inspection i "
        "left join oms_qc_inspection_goods g on g.inspection_id = i.id "
        "left join oms_package_qc_package p on p.inspection_id = i.id "
        f"where i.id = {qc_id}"
    )
    if not rows:
        raise AssertionError(f"补拣建单后查不到质检单 {qc_id}")
    fields = rows[0].split("\t")
    (qc_no, status, picking_key, category, execution, rate, remark,
     warehouse_id, sku, inspect_qty, ship_qty, outbound_no, outbound_type) = fields[:13]
    expected = _sql(
        "select qc_execution, coalesce(sample_rate::text, '<null>'), coalesce(remark, '<null>') "
        f"from oms_package_qc_requirement where outbound_order_id = {OUTBOUND_ID} "
        "and inspection_category = 'pkg_normal' limit 1"
    )[0].split("\t")
    problems = []
    if status != "pkg_to_assign":
        problems.append(f"状态 {status}")
    if picking_key != f"order:{PICKING_ID}":
        problems.append(f"拣货键 {picking_key}")
    if category != "pkg_normal":
        problems.append(f"检验类型 {category}")
    if [execution, rate, remark] != expected:
        problems.append(f"要求未抄写：{execution}/{rate}/{remark}，期望 {expected}")
    if warehouse_id != WAREHOUSE_ID:
        problems.append(f"仓库 {warehouse_id}")
    if sku != SKU or inspect_qty != "1" or ship_qty != "1":
        problems.append(f"商品行 {sku}/{inspect_qty}/{ship_qty}")
    if outbound_no != OUTBOUND_NO or outbound_type != "B2C":
        problems.append(f"出库映射 {outbound_no}/{outbound_type}")
    if problems:
        raise AssertionError(f"补拣建单字段不符（{qc_no}）：" + "；".join(problems))

    duplicate = _post(ctx, [{"sku": SKU, "qty": 1}])
    if duplicate.get("code") == 200:
        raise AssertionError("同一拣货单重复通知没有被拒绝")
    dup_msg = duplicate.get("msg") or ""
    if "已通知质检" not in dup_msg and "不允许重复提交" not in dup_msg:
        raise AssertionError(f"重复通知提示不符：{dup_msg}")

    before = _sql("select count(*) from oms_qc_inspection where del_flag = '0'")[0]
    empty = _post(ctx, [{"sku": SKU, "qty": 0}])
    after = _sql("select count(*) from oms_qc_inspection where del_flag = '0'")[0]
    if empty.get("code") != 200 or empty.get("data") is not None:
        raise AssertionError(f"没有拣货数时应不建单：{json.dumps(empty, ensure_ascii=False)[:300]}")
    if before != after:
        raise AssertionError(f"没有拣货数却建了单：{before} → {after}")
