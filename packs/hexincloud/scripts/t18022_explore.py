"""T-18022 浏览器实操辅助步骤。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import sys as _sys
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir

OUT_DIR = workspace_dir() / "browser" / "probes" / "t18022"


def _write(name: str, data) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _split(v) -> list[str]:
    if not v:
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in re.split(r"[,，\n]", str(v)) if x.strip()]


def _entry(ctx) -> str:
    entry = str(ctx.vars.get("entry") or "order")
    if entry == "manualOrder":
        return {"name": "manualOrder", "url": f"{ctx.vars['BASE_URL']}/oms/orderFulfillment/manualOrder",
                "list_api": "/oms/manualOrder/list", "table": "table.manual-order-table",
                "field": "textarea"}
    return {"name": "order", "url": f"{ctx.vars['BASE_URL']}/oms/orderFulfillment/order",
            "list_api": "/oms/order/list", "table": "table.order-table", "field": "textarea"}


def dump_state(ctx) -> None:
    page = ctx.page
    e = _entry(ctx)
    rows = page.locator(f"{e['table']} tbody tr").all()
    data = {
        "url": page.url,
        "rows": [r.inner_text().replace("\n", " | ")[:500] for r in rows[:30]],
        "messages": page.locator(".el-message").all_inner_texts(),
        "dialogs": page.locator("[role=dialog]").all_inner_texts(),
        "checkboxes": page.locator(f"{e['table']} tbody input.standard-checkbox").count(),
    }
    _write("state.json", data)


def search_order(ctx) -> None:
    page = ctx.page
    e = _entry(ctx)
    order_nos = _split(ctx.vars.get("order_nos"))
    page.goto(e["url"], wait_until="domcontentloaded")
    page.wait_for_url(re.compile(re.escape(e["url"].split(ctx.vars["BASE_URL"])[1])), timeout=60000)
    field = page.locator(f'label[data-query-field-key="orderNo"] {e["field"]}')
    field.wait_for(state="visible", timeout=90000)
    with page.expect_response(lambda r: e["list_api"] in r.url and r.status == 200, timeout=30000):
        field.fill("\n".join(order_nos))
        page.locator(".query-actions .query-btn-primary").click()
    page.wait_for_timeout(800)
    data = {
        "order_nos": order_nos,
        "rows": page.locator(f"{e['table']} tbody tr").all_inner_texts(),
        "messages": page.locator(".el-message").all_inner_texts(),
    }
    _write("search_order.json", data)


def select_rows(ctx) -> None:
    page = ctx.page
    e = _entry(ctx)
    order_nos = _split(ctx.vars.get("order_nos"))
    for no in order_nos:
        row = page.locator(f"{e['table']} tbody tr", has_text=no).first
        row.wait_for(state="visible", timeout=15000)
        cb = row.locator("input.standard-checkbox").first
        if not cb.is_checked():
            cb.check(force=True)
    page.wait_for_timeout(300)
    _write("select_rows.json", {
        "order_nos": order_nos,
        "selected": page.locator(f"{e['table']} tbody input.standard-checkbox:checked").count(),
    })


def open_batch_menu(ctx) -> None:
    page = ctx.page
    btn = page.locator(".toolbar-batch-dropdown .toolbar-action-btn, .toolbar-batch-dropdown button").first
    btn.wait_for(state="visible", timeout=15000)
    disabled = btn.is_disabled()
    title = btn.get_attribute("title")
    if disabled:
        _write("batch_menu.json", {"disabled": True, "title": title})
        return
    btn.click()
    page.wait_for_timeout(500)
    items = page.locator(".el-dropdown-menu__item:visible").all_inner_texts()
    _write("batch_menu.json", {"disabled": False, "title": title, "items": items})


def click_batch_inner(ctx) -> None:
    page = ctx.page
    item = page.locator('[data-testid="batch-create-inner"]:visible').first
    item.wait_for(state="visible", timeout=10000)
    cls = item.get_attribute("class") or ""
    item.click()
    page.wait_for_timeout(2500)
    dlg = page.locator('[data-testid="batch-inner-processing-dialog"]')
    _write("after_batch_click.json", {
        "item_class": cls,
        "messages": page.locator(".el-message").all_inner_texts(),
        "dialog_visible": dlg.count(),
        "dialog_text": dlg.inner_text() if dlg.count() else "",
    })
