"""T-18022 探索：订单行操作与详情入口。"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
import t18022_explore as ex  # noqa: E402

import sys as _sys
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir

OUT_DIR = workspace_dir() / "browser" / "probes" / "t18022"


def _write(name: str, data) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def probe_row(ctx) -> None:
    page = ctx.page
    ex.search_order(ctx)
    no = str(ctx.vars["order_nos"]).split(",")[0].strip()
    row = page.locator("table.order-table tbody tr", has_text=no).first
    row.wait_for(state="visible", timeout=15000)
    html = row.inner_html()
    more = row.locator("button, .table-link, [role=button]").filter(has_text=re.compile("更多")).first
    items = []
    try:
        more.click()
        page.wait_for_timeout(800)
        items = page.locator(".el-dropdown-menu__item:visible").all_inner_texts()
    except Exception as exc:
        items = [f"ERR:{exc}"]
    _write("probe_row.json", {
        "row_html": html[:6000],
        "more_items": items,
        "buttons": row.locator("button").all_inner_texts(),
    })
