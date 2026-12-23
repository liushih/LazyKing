"""T-18022 浏览器实操：入口与开窗前置校验。"""

from __future__ import annotations

import json
import re
import sys
import time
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
DIALOG = '[data-testid="batch-inner-processing-dialog"]'


def _write(name: str, data) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _collect_messages(page, wait_ms: int = 2500) -> list[str]:
    seen = []
    deadline = time.time() + wait_ms / 1000.0
    while time.time() < deadline:
        for t in page.locator(".el-message").all_inner_texts():
            if t not in seen:
                seen.append(t)
        page.wait_for_timeout(200)
    return seen


def run(ctx) -> None:
    scenario = str(ctx.vars.get("scenario") or "")
    if scenario == "unselected":
        unselected_guard(ctx)
    elif scenario == "mixed":
        mixed_guard(ctx)
    else:
        raise AssertionError(f"未知 scenario: {scenario}")


def unselected_guard(ctx) -> None:
    page = ctx.page
    page.goto(f"{ctx.vars['BASE_URL']}/oms/orderFulfillment/order", wait_until="domcontentloaded")
    page.wait_for_url(re.compile(r"/oms/orderFulfillment/order"), timeout=60000)
    data = {}
    try:
        with page.expect_response(lambda r: "/oms/order/list" in r.url and r.status == 200, timeout=30000):
            page.locator(".query-actions .query-btn-primary").click()
    except Exception:
        pass
    page.wait_for_timeout(800)
    btn = page.locator(".toolbar-batch-dropdown .toolbar-action-btn, .toolbar-batch-dropdown button").first
    btn.wait_for(state="visible", timeout=15000)
    btn.click()
    page.wait_for_timeout(400)
    item = page.locator('[data-testid="batch-create-inner"]:visible').first
    item.wait_for(state="visible", timeout=5000)
    data["item_class"] = item.get_attribute("class") or ""
    item.click()
    data["messages"] = _collect_messages(page)
    data["dialog_visible"] = page.locator(DIALOG).count()
    _write("guard_unselected.json", data)
    if "请先勾选订单" not in " ".join(data["messages"]):
        raise AssertionError(f"未出现请先勾选订单提示: {data}")


def mixed_guard(ctx) -> None:
    ex.search_order(ctx)
    ex.select_rows(ctx)
    ex.open_batch_menu(ctx)
    ex.click_batch_inner(ctx)
    page = ctx.page
    msgs = _collect_messages(page, 2000)
    data = {
        "messages": msgs,
        "dialog_visible": page.locator(DIALOG).count(),
    }
    _write("guard_mixed.json", data)
    if data["dialog_visible"] != 0 or "仅支持 Shopify、Hxcart 平台订单" not in " ".join(msgs):
        raise AssertionError(f"混选平台校验不符合预期: {data}")
