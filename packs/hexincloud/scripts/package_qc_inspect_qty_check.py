"""加工来源包裹质检需检数校验：抽检按 ceil(ship_qty*rate/100)，全检等于发货数。

用法（后端部署本次修复后）：
  python -I scripts/package_qc_inspect_qty_check.py
按加工出库/加工单/加工入库各取最近一条质检单，逐行核对 inspect_qty。
"""

from __future__ import annotations

import math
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

SOURCES = ("process_out", "process_order", "process_in")


def _sql(statement: str) -> list[list[str]]:
    cmd = [str(PY), str(QUERY), "--env", "dev",
           "--db", "hexin_oms", "--sql", statement]
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    rows: list[list[str]] = []
    for line in out.splitlines():
        if not line or "行，影响" in line:
            continue
        rows.append(line.split("\t"))
    return rows


def expected_inspect_qty(ship_qty: int, execution: str, rate: int | None) -> int:
    if execution != "sampling":
        return ship_qty
    return math.ceil(ship_qty * ((rate or 0) / 100))


def check(ctx=None) -> None:
    failures: list[str] = []
    for source in SOURCES:
        inspections = _sql(
            "select i.id, i.qc_order_no, i.qc_execution, coalesce(i.sample_rate, 0) "
            "from oms_qc_inspection i "
            f"where i.source_doc_type = '{source}' and i.qc_execution is not null "
            "order by i.create_time desc limit 1"
        )
        if not inspections:
            failures.append(f"{source}: 没有质检单")
            continue
        qc_id, qc_no, execution, rate_text = inspections[0][:4]
        rate = int(rate_text) if rate_text.isdigit() else None
        goods = _sql(
            "select sku, coalesce(ship_qty, 0), coalesce(inspect_qty, 0) "
            f"from oms_qc_inspection_goods where inspection_id = {qc_id}"
        )
        if not goods:
            failures.append(f"{source} {qc_no}: 没有商品行")
            continue
        for sku, ship_text, inspect_text in goods:
            ship_qty, inspect_qty = int(ship_text), int(inspect_text)
            expected = expected_inspect_qty(ship_qty, execution, rate)
            print(f"{source}\t{qc_no}\t{sku}\tship={ship_qty}\t{execution}\trate={rate}\t"
                  f"inspect={inspect_qty}\texpected={expected}")
            if inspect_qty != expected:
                failures.append(
                    f"{source} {qc_no} SKU {sku}: inspect_qty={inspect_qty}，期望 {expected}")
    if failures:
        raise AssertionError("；".join(failures))


if __name__ == "__main__":
    check()
