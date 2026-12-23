"""T-18022：批量核对候选订单在列表是否可见。"""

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


def check_entry(ctx) -> None:
    page = ctx.page
    e = ex._entry(ctx)
    order_nos = ex._split(ctx.vars.get("order_nos"))
    page.goto(e["url"], wait_until="domcontentloaded")
    page.wait_for_url(re.compile(re.escape(e["url"].split(ctx.vars["BASE_URL"])[1])), timeout=60000)
    field = page.locator(f'label[data-query-field-key="orderNo"] {e["field"]}')
    field.wait_for(state="visible", timeout=90000)
    with page.expect_response(lambda r: e["list_api"] in r.url and r.status == 200, timeout=30000):
        field.fill("\n".join(order_nos))
        page.locator(".query-actions .query-btn-primary").click()
    page.wait_for_timeout(1000)
    rows = page.locator(f"{e['table']} tbody tr").all_inner_texts()
    visible = [n for n in order_nos if any(n in r for r in rows)]
    data = {
        "entry": e["name"],
        "queried": order_nos,
        "visible": visible,
        "rows": [r.replace("\n", " | ")[:300] for r in rows],
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / f"visible_{e['name']}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if str(ctx.vars.get("require_any") or "") == "Y" and not visible:
        raise AssertionError(f"{e['name']} 无可见候选订单")


def run(ctx) -> None:
    check_entry(ctx)
