"""探索：把订单列表页表格行文本落盘，确认 admin 在 test 能看到哪些订单。"""

from __future__ import annotations

import json
from pathlib import Path
import sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir


def dump_rows(ctx) -> None:
    page = ctx.page
    page.wait_for_selector(".el-table__body-wrapper tbody tr", timeout=45000)
    rows = page.locator(".el-table__body-wrapper tbody tr").all()
    texts = []
    for row in rows[:10]:
        try:
            texts.append(row.inner_text().replace("\n", " | ")[:160])
        except Exception:
            continue
    out = workspace_dir() / "browser" / "probes" / "order_rows_test.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(texts, ensure_ascii=False, indent=2), encoding="utf-8")
    if not texts:
        raise AssertionError("订单列表没有可见行")
