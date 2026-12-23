"""可见浏览器演示包裹质检“分配”弹窗修复，不提交分配。"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any


def _shot(ctx, out_dir: Path, name: str) -> str:
    path = out_dir / f"{name}.png"
    ctx.page.screenshot(path=str(path), full_page=False)
    return str(path)


def run(ctx) -> dict:
    page = ctx.page
    stamp = time.strftime("%Y%m%d-%H%M%S")
    artifact_dir = Path(ctx.workspace_dir) / "browser" / "artifacts" / f"package-qc-assign-dialog-demo-{stamp}"
    report_dir = Path(ctx.workspace_dir) / "browser" / "reports"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)

    requests: list[Any] = []
    page.on("request", lambda request: requests.append(request.post_data_json) if "/oms/packageQc/batchAssign" in request.url else None)

    result: dict[str, Any] = {
        "mode": "watch" if ctx.watch.enabled else "headless",
        "assertions": [],
        "screenshots": {},
        "submitted": False,
        "artifact_dir": str(artifact_dir),
    }

    def checked(name: str, condition: bool, detail: str = "") -> None:
        if not condition:
            raise AssertionError(detail or name)
        result["assertions"].append(name)

    try:
        pending_tab = page.locator(".delivery-status-tabs .delivery-status-tab", has_text="待分配").first
        pending_tab.wait_for(state="visible", timeout=15000)
        ctx.watch.highlight(pending_tab, "先进入「待分配」")
        for _ in range(2): ctx.watch.pace("切换待分配页签")
        if pending_tab.get_attribute("aria-selected") != "true":
            with page.expect_response(lambda response: "/oms/packageQc/list" in response.url, timeout=30000):
                ctx.watch.click(pending_tab)
        page.wait_for_timeout(600)

        rows = page.locator("table.package-qc-table tbody tr")
        rows.first.wait_for(state="visible", timeout=30000)
        candidate = None
        for index in range(rows.count()):
            row = rows.nth(index)
            text = row.inner_text()
            if "待分配" in text and row.get_by_role("button", name="更多", exact=True).count():
                candidate = row
                break
        if candidate is None:
            raise AssertionError("待分配列表没有可演示的质检单")

        row_text = candidate.inner_text()
        match = re.search(r"QA\d+", row_text)
        qc_no = match.group(0) if match else ""
        result["qc_no"] = qc_no
        checked("找到待分配质检单", bool(qc_no), row_text)
        ctx.watch.highlight(candidate, f"演示单据：{qc_no}")
        for _ in range(3): ctx.watch.pace("确认待分配单据")

        more = candidate.get_by_role("button", name="更多", exact=True)
        for _ in range(1): ctx.watch.pace("打开行操作菜单")
        ctx.watch.click(more)
        menu = page.locator("#erp-row-action-menu-root .erp-row-action-menu-portal.row-action-menu:visible").first
        menu.wait_for(state="visible", timeout=10000)
        assign = menu.get_by_role("button", name="分配", exact=True).first
        assign.wait_for(state="visible", timeout=10000)
        ctx.watch.highlight(assign, "点击「分配」")
        for _ in range(1): ctx.watch.pace("进入分配弹窗")
        ctx.watch.click(assign)

        modal = page.locator("section.standard-modal.form-modal", has=page.locator("#packageQcAssignTitle")).first
        modal.wait_for(state="visible", timeout=15000)
        modal_text = modal.inner_text()
        title = modal.locator("#packageQcAssignTitle").inner_text().strip()

        checked("弹窗标题为分配", title == "分配", title)
        checked("弹窗包含质检员", "质检员" in modal_text, modal_text)
        checked("弹窗不包含抽检", "抽检" not in modal_text, modal_text)
        checked("弹窗不包含全检", "全检" not in modal_text, modal_text)
        checked("弹窗不包含抽检比例", "抽检比例" not in modal_text, modal_text)

        ctx.watch.highlight(modal, "分配弹窗只保留「质检员」")
        for _ in range(6): ctx.watch.pace("展示修复后的弹窗")
        result["screenshots"]["modal"] = _shot(ctx, artifact_dir, "01-assign-modal")

        submit = modal.get_by_role("button", name="分配", exact=True).last
        for _ in range(2): ctx.watch.pace("演示未选质检员直接提交")
        ctx.watch.click(submit)
        page.wait_for_timeout(500)
        validation = modal.get_by_text("请选择质检员", exact=True).first
        validation.wait_for(state="visible", timeout=5000)
        checked("未选择质检员时显示必填提示", validation.is_visible())
        checked("必填校验时弹窗不关闭", modal.is_visible())
        checked("必填校验时没有发分配请求", len(requests) == 0, repr(requests))
        ctx.watch.highlight(validation, "必填校验：请选择质检员")
        for _ in range(5): ctx.watch.pace("展示必填校验")
        result["screenshots"]["validation"] = _shot(ctx, artifact_dir, "02-required-validation")

        for _ in range(2): ctx.watch.pace("演示选择质检员")
        select = modal.locator(".el-select").first
        ctx.watch.click(select)
        dropdown = page.locator(".el-select-dropdown:visible").last
        option = dropdown.locator(".el-select-dropdown__item:visible").filter(has_text="程序猿").first
        option.wait_for(state="visible", timeout=10000)
        ctx.watch.highlight(option, "选择质检员「程序猿」")
        ctx.watch.click(option)
        page.wait_for_timeout(400)
        checked("可选择质检员", "程序猿" in modal.inner_text(), modal.inner_text())
        for _ in range(6): ctx.watch.pace("演示完成，不提交、不改数据")
        result["screenshots"]["selected"] = _shot(ctx, artifact_dir, "03-inspector-selected")

        result["status"] = "passed"
        return result
    finally:
        report_path = report_dir / f"package-qc-assign-dialog-demo-{stamp}.json"
        result["request_count"] = len(requests)
        result["report_path"] = str(report_path)
        report_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

