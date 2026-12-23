"""T-18022 浏览器实操：弹窗交互辅助与探索。"""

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
DIALOG = '[data-testid="batch-inner-processing-dialog"]'


def _write(name: str, data) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _field(dlg, label: str):
    return dlg.locator("label.filter-field").filter(
        has=dlg.page.locator(".filter-label-text", has_text=re.compile(f"^{re.escape(label)}$"))
    ).first


def probe_dialog(ctx) -> None:
    page = ctx.page
    dlg = page.locator(DIALOG)
    dlg.wait_for(state="visible", timeout=15000)
    labels = dlg.locator(".filter-label-text").all_inner_texts()
    data = {
        "labels": labels,
        "selects": dlg.locator(".el-select").count(),
        "inputs": [i.get_attribute("placeholder") for i in dlg.locator("input,textarea").all()],
        "testids": [e.get_attribute("data-testid") for e in dlg.locator("[data-testid]").all()],
        "buttons": dlg.locator("button").all_inner_texts(),
    }
    for label in ("仓库", "加工类型", "定制员"):
        try:
            f = _field(dlg, label)
            f.locator(".el-select").first.click()
            page.wait_for_timeout(500)
            opts = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").all_inner_texts()
            data[f"options_{label}"] = opts[:15]
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
        except Exception as exc:
            data[f"options_{label}"] = f"ERR:{exc}"
    _write("dialog_probe.json", data)
    options = page.evaluate(
        """async () => {
            const token = localStorage.getItem('Admin-Token');
            const res = await fetch('/dev-api/oms/order/processingPlan/options', {headers: {Authorization: 'Bearer ' + token, clientid: 'e5cd7e4891bf95d1d19206ce24a7b32e'}});
            return await res.json();
        }"""
    )
    _write("options_api.json", options)
