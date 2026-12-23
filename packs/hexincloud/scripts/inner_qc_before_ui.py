"""库内加工前质检回归：核对通知质检建出来的单是加工前质检且带来源单号。"""

from __future__ import annotations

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


def _sql(statement: str) -> list[list[str]]:
    env = os.environ.get("QC_ENV", "dev")
    cmd = [str(PY), str(QUERY), "--env", env,
           "--db", "hexin_oms", "--sql", statement]
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    return [line.split("\t") for line in out.splitlines() if line and "行，影响" not in line]


def assert_before_qc(ctx) -> None:
    out_no = os.environ.get("QC_OUT_NO") or ctx.vars["outbound_no"]
    rows = _sql(
        "select i.qc_order_no, i.status, i.inspection_category, "
        "coalesce(i.source_doc_no,'<null>'), i.qc_execution, coalesce(i.qc_remark,'<null>') "
        "from oms_qc_inspection i join oms_package_qc_package p on p.inspection_id = i.id "
        f"where p.outbound_no = '{out_no}' and i.del_flag = '0' "
        "order by i.create_time desc limit 1"
    )
    if not rows:
        raise AssertionError(f"通知质检后没有按出库 {out_no} 建单")
    qc_no, status, category, source_doc_no, execution, remark = rows[0]
    problems = []
    if category != "pkg_before":
        problems.append(f"检验类型 {category!r}，期望 pkg_before")
    if source_doc_no != out_no:
        problems.append(f"来源单号 {source_doc_no!r}，期望 {out_no!r}")
    if status != "pkg_to_assign":
        problems.append(f"状态 {status!r}，期望 pkg_to_assign")
    if execution != "full_inspection":
        problems.append(f"全检/抽检 {execution!r}")
    if remark != ctx.vars.get("expect_remark", "库内前检回归"):
        problems.append(f"备注 {remark!r}")
    if problems:
        raise AssertionError(f"建单字段不符（{qc_no}）：" + "；".join(problems))
    ctx.vars["qc_no"] = qc_no
