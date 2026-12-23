"""把当前页面的表格行和按钮文本落盘，供流程探索时读页面结构。"""

from __future__ import annotations

import json
from pathlib import Path


def dump(ctx):
    page = ctx.page
    rows = []
    for row in page.locator("table tbody tr").all():
        try:
            rows.append(row.inner_text(timeout=2000))
        except Exception:
            rows.append("")
    buttons = []
    for button in page.locator("button").all():
        try:
            text = button.inner_text(timeout=1000).strip()
        except Exception:
            continue
        if text:
            buttons.append(text)
    inputs = []
    for item in page.locator("input, textarea").all():
        try:
            inputs.append({
                "type": item.get_attribute("type", timeout=1000),
                "placeholder": item.get_attribute("placeholder", timeout=1000),
                "value": item.input_value(timeout=1000),
                "visible": item.is_visible(),
            })
        except Exception:
            continue
    selects = []
    for item in page.locator(".el-select").all():
        try:
            selects.append({
                "text": item.inner_text(timeout=1000).strip(),
                "visible": item.is_visible(),
            })
        except Exception:
            continue
    modal = ""
    try:
        modal = page.locator(".standard-modal:visible").inner_text(timeout=2000)
    except Exception:
        pass
    menus = []
    for menu in page.locator(".el-dropdown-menu, .el-popper").all():
        try:
            if menu.is_visible():
                menus.append(menu.inner_text(timeout=1000).strip())
        except Exception:
            continue
    try:
        page.screenshot(path=str(Path(ctx.workspace_dir) / "browser" / "probes" / "page.png"), full_page=False)
    except Exception:
        pass
    html_out = Path(ctx.workspace_dir) / "browser" / "probes" / "page.html"
    html_out.write_text(page.content(), encoding="utf-8")
    out = Path(ctx.workspace_dir) / "browser" / "probes" / "page-dump.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "url": page.url,
                "rows": rows,
                "buttons": buttons,
                "inputs": inputs,
                "selects": selects,
                "modal": modal,
                "menus": menus,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return {"row_count": len(rows)}
