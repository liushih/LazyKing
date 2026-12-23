"""T-16603 转仓后出库通知质检。核对建单字段来自转仓抄写的质检要求。"""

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

OUTBOUND_ID = os.environ.get("QC_NOTIFY_OUTBOUND_ID", "908694853238558738")
OUTBOUND_NO = os.environ.get("QC_NOTIFY_OUTBOUND_NO", "WOS26111201001")


def _sql(statement: str) -> list[str]:
    cmd = [str(PY), str(QUERY), "--env", "dev",
           "--db", "hexin_oms", "--sql", statement]
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    return [line for line in out.splitlines() if line and "行，影响" not in line]


def notify_from_transferred_outbound(ctx) -> None:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    page.goto(f"{base}/purchase/qc/packageQc")
    page.locator(".package-qc-table tbody tr").first.wait_for(state="visible", timeout=30000)

    result = page.evaluate(
        """async ([url, clientId]) => {
            const token = localStorage.getItem('Admin-Token');
            const response = await fetch(url, {
                method: 'POST',
                headers: {'Authorization': 'Bearer ' + token, 'clientid': clientId}
            });
            return {status: response.status, body: await response.text()};
        }""",
        [f"{base}/dev-api/oms/packageQc/notify?outboundId={OUTBOUND_ID}", CLIENT_ID],
    )
    if result["status"] != 200:
        raise AssertionError(f"通知质检接口 HTTP {result['status']}：{result['body'][:300]}")
    body = json.loads(result["body"])
    if body.get("code") != 200 or not body.get("data"):
        raise AssertionError(f"通知质检失败：{result['body'][:400]}")

    rows = _sql(
        "select i.qc_order_no, i.status, i.inspection_category, i.qc_execution, "
        "coalesce(i.sample_rate::text, '<null>'), coalesce(i.qc_remark, '<null>'), i.warehouse_id, "
        "coalesce(g.sys_sku_id::text, '<null>') "
        "from oms_qc_inspection i join oms_package_qc_package p on p.inspection_id = i.id "
        "left join oms_qc_inspection_goods g on g.inspection_id = i.id "
        f"where p.outbound_no = '{OUTBOUND_NO}' and i.del_flag = '0' "
        "order by i.create_time desc limit 1"
    )
    if not rows:
        raise AssertionError(f"通知质检后没有按出库 {OUTBOUND_NO} 建单")
    fields = rows[0].split("\t")
    qc_no, status, category, execution, rate, remark, warehouse_id, sys_sku = fields[:8]
    expected_remark = _sql(
        "select coalesce(remark, '<null>') from oms_package_qc_requirement "
        f"where outbound_order_id = {OUTBOUND_ID} and inspection_category = 'pkg_normal' limit 1"
    )[0]
    problems = []
    if category != "pkg_normal":
        problems.append(f"检验类型 {category!r}")
    if execution != "full_inspection":
        problems.append(f"抽检全检 {execution!r}")
    if rate != "<null>":
        problems.append(f"抽检比例 {rate!r}")
    if remark != expected_remark:
        problems.append(f"备注 {remark!r}，期望 {expected_remark!r}")
    if sys_sku == "<null>":
        problems.append("商品行没有系统 SKU")
    if problems:
        raise AssertionError(f"建单字段不符（{qc_no}）：" + "；".join(problems))
