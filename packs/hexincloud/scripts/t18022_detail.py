"""T-18022 浏览器实操：订单/手工单详情包裹表列检查。"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import sys as _sys
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir

OUT_DIR = workspace_dir() / "browser" / "probes" / "t18022"


def _write(name: str, data) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def check_detail(ctx) -> None:
    page = ctx.page
    v = ctx.vars
    url = v.get("detail_url")
    if not url:
        kind = v.get("entry") or "order"
        ident = v.get("order_id")
        url = f"{ctx.vars['BASE_URL']}/omsManualOrderChild/detail?id={ident}" if kind == "manualOrder" else f"{ctx.vars['BASE_URL']}/oms/orderDetail?id={ident}"
    api_payloads = []

    def on_response(resp):
        u = resp.url
        if "/outboundPackages" in u or ("/oms/manualOrder/" in u and u.rstrip("/").endswith("/packages")):
            try:
                api_payloads.append({"url": u, "body": resp.json()})
            except Exception:
                api_payloads.append({"url": u, "body": None})

    page.on("response", on_response)
    page.goto(url, wait_until="domcontentloaded")
    deadline = time.time() + 40
    result = None
    while time.time() < deadline:
        tables = page.locator("table.detail-table").all()
        for tbl in tables:
            try:
                headers = [h.strip() for h in tbl.locator("thead th").all_inner_texts()]
            except Exception:
                continue
            if "包裹编号" in headers and "包裹状态" in headers:
                rows = []
                for tr in tbl.locator("tbody tr").all():
                    cells = [c.strip() for c in tr.locator("td").all_inner_texts()]
                    rows.append(cells)
                if any(len(r) > len(headers) - 2 for r in rows):
                    result = {"headers": headers, "rows": rows}
        if result and any(len(r) >= len(result["headers"]) - 1 for r in result["rows"]):
            page.wait_for_timeout(1500)
            break
        page.wait_for_timeout(600)
    if not result:
        raise AssertionError("未找到包裹及出库单信息表格")
    res_idx = {h: i for i, h in enumerate(result["headers"])}
    summary = []
    for row in result["rows"]:
        if len(row) != len(result["headers"]):
            continue
        summary.append({
            "packageNo": row[res_idx.get("包裹编号", 0)],
            "packageStatus": row[res_idx.get("包裹状态", 0)],
            "packageProcessing": row[res_idx.get("包裹加工", -1)] if "包裹加工" in res_idx else None,
            "processingPlanNo": row[res_idx.get("加工计划号", -1)] if "加工计划号" in res_idx else None,
        })
    data = {
        "url": page.url,
        "headers": result["headers"],
        "rows": result["rows"],
        "summary": summary,
        "api": api_payloads,
    }
    _write(v.get("out_file") or "detail_check.json", data)
