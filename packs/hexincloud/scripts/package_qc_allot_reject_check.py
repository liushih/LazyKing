"""T-16603 包裹质检调拨需求单驳回。状态流转与库存回滚。"""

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

DEMAND_ID = os.environ.get("QC_ALLOT_DEMAND_ID", "908718331551473705")
DEMAND_NO = os.environ.get("QC_ALLOT_DEMAND_NO", "WT2611122004")


def _sql(db: str, statement: str) -> list[str]:
    cmd = [str(PY), str(QUERY), "--env", "dev",
           "--db", db, "--sql", statement]
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    return [line for line in out.splitlines() if line and "行，影响" not in line]


def reject_demand(ctx) -> None:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    page.goto(f"{base}/index")
    result = page.evaluate(
        """async ([url, clientId]) => {
            const token = localStorage.getItem('Admin-Token');
            const r = await fetch(url, {
                method: 'POST',
                headers: {
                    'Authorization': 'Bearer ' + token,
                    'clientid': clientId,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({opinion: '测试收尾驳回'})
            });
            return {status: r.status, body: await r.text()};
        }""",
        [f"{base}/dev-api/wms/transferDemand/{DEMAND_ID}/reject", CLIENT_ID],
    )
    if result["status"] != 200:
        raise AssertionError(f"驳回调拨需求 HTTP {result['status']}：{result['body'][:300]}")
    body = json.loads(result["body"])
    if body.get("code") != 200:
        raise AssertionError(f"驳回调拨需求失败：{result['body'][:400]}")

    rows = _sql("hexin_wms", f"select status, audit_opinion from wms_transfer_demand where demand_no = '{DEMAND_NO}'")
    if not rows:
        raise AssertionError(f"驳回后查不到调拨需求 {DEMAND_NO}")
    status, opinion = rows[0].split("\t")[:2]
    if status != "rejected":
        raise AssertionError(f"调拨需求状态是 {status!r}，期望 rejected")
    if "测试收尾驳回" not in opinion:
        raise AssertionError(f"驳回意见未写入：{opinion!r}")

    flows = _sql("hexin_workflow",
                 f"select flow_status from flow_instance where business_id = '{DEMAND_ID}' "
                 "order by create_time desc limit 1")
    if not flows:
        raise AssertionError(f"调拨需求 {DEMAND_NO} 没有审批流程实例")
    flow_status = flows[0].split("\t")[0]
    if flow_status != "termination":
        raise AssertionError(f"审批流程状态是 {flow_status!r}，期望 termination（驳回已终止流程）")
