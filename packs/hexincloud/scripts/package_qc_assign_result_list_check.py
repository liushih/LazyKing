"""只读验证：已分配的包裹质检单出现在「待执行」页签。"""

from __future__ import annotations

import json
import time
from pathlib import Path


def run(ctx) -> dict:
    page = ctx.page
    qc_no = str(ctx.vars["qc_no"]).strip()
    artifact_dir = Path(ctx.workspace_dir) / "browser" / "artifacts" / "package-qc-assign-modal-final"
    artifact_dir.mkdir(parents=True, exist_ok=True)

    execute_tab = page.locator(
        ".delivery-status-tabs .delivery-status-tab",
        has_text="待执行",
    ).first
    ctx.watch.highlight(execute_tab, "待执行页签")
    with page.expect_response(
        lambda response: "/oms/packageQc/list" in response.url,
        timeout=30000,
    ):
        ctx.watch.click(execute_tab)

    if execute_tab.get_attribute("aria-selected") != "true":
        raise AssertionError("未切换到待执行页签")

    row = page.locator("table.package-qc-table tbody tr").filter(has_text=qc_no).first
    row.wait_for(state="visible", timeout=30000)
    ctx.watch.highlight(row, "已分配质检单")

    screenshot = artifact_dir / "03-execute-list.png"
    page.screenshot(path=str(screenshot), full_page=False)

    result = {
        "qc_no": qc_no,
        "selected_tab": "待执行",
        "row_text": row.inner_text(),
        "screenshot": str(screenshot),
    }
    result_path = artifact_dir / "result.json"
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    result["result_path"] = str(result_path)
    return result

