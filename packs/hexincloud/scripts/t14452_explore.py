"""14452 探索：提货单页表格结构、可提货筛选控件与行文案。"""

from __future__ import annotations

import json
from pathlib import Path


def dump_page(ctx):
    page = ctx.page
    page.locator("#deliveryOrderTablePanel").wait_for(state="visible", timeout=60000)
    page.locator("#deliveryOrderTablePanel tbody tr").first.wait_for(state="visible", timeout=60000)

    headers = [th.inner_text().strip() for th in page.locator("#deliveryOrderTablePanel thead th").all()]
    rows = []
    for tr in page.locator("#deliveryOrderTablePanel tbody tr").all()[:5]:
        cells = []
        for td in tr.locator("td").all():
            cells.append({
                "class": td.get_attribute("class") or "",
                "text": td.inner_text().strip()[:120],
            })
        rows.append(cells)

    filter_html = page.locator('label[data-query-field-key="deliveryStatus"]').first.inner_html()[:2000]
    buttons = [b.inner_text().strip() for b in page.locator("#deliveryOrderTablePanel button").all() if b.inner_text().strip()]

    result = {"headers": headers, "rows": rows, "filter": filter_html, "buttons": buttons}
    out = Path(ctx.workspace_dir) / "browser" / "probes" / "t14452-explore.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"dump -> {out}")
    print(json.dumps({"headers": headers, "buttons": buttons, "row0": rows[0] if rows else []}, ensure_ascii=False)[:2000])
    return {}
