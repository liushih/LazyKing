"""包裹质检行操作「分配」弹窗验收。

无头模式只打开弹窗并断言，不提交；watch/headed 且 submit=true 时完成分配。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


def _shot(ctx, out_dir: Path, name: str) -> str:
    path = out_dir / f"{name}.png"
    ctx.page.screenshot(path=str(path), full_page=False)
    return str(path)


def _as_submit(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _request_items(body: Any) -> list[dict[str, Any]]:
    rows = body if isinstance(body, list) else [body]
    if not rows or not all(isinstance(item, dict) for item in rows):
        raise AssertionError(f"分配接口请求体不是对象或对象数组：{body!r}")
    return rows


def run(ctx) -> dict:
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    qc_no = str(ctx.vars["qc_no"]).strip()
    inspector = str(ctx.vars.get("inspector") or "程序猿").strip()
    submit = _as_submit(ctx.vars.get("submit", "false"))
    mode = "watch" if ctx.watch.enabled else "headless"

    stamp = time.strftime("%Y%m%d-%H%M%S")
    artifact_dir = Path(ctx.workspace_dir) / "browser" / "artifacts" / f"package-qc-assign-modal-demo-{stamp}"
    report_dir = Path(ctx.workspace_dir) / "browser" / "reports"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)

    assign_requests: list[Any] = []

    def on_request(request: Any) -> None:
        if "/oms/packageQc/batchAssign" in request.url:
            try:
                assign_requests.append(request.post_data_json)
            except Exception:
                assign_requests.append(request.post_data)

    page.on("request", on_request)
    result: dict[str, Any] = {
        "mode": mode,
        "submit": submit,
        "qc_no": qc_no,
        "artifact_dir": str(artifact_dir),
        "assertions": [],
        "screenshots": {},
    }

    def checked(name: str, condition: bool, detail: str = "") -> None:
        if not condition:
            raise AssertionError(detail or name)
        result["assertions"].append(name)

    try:
        # 明确从「待分配」页签进入，避免列表默认页签或筛选状态影响。
        pending_tab = page.locator(
            ".delivery-status-tabs .delivery-status-tab",
            has_text="待分配",
        ).first
        ctx.watch.highlight(pending_tab, "待分配页签")
        with page.expect_response(
            lambda response: "/oms/packageQc/list" in response.url,
            timeout=30000,
        ):
            ctx.watch.click(pending_tab)
        checked("切换到待分配页签", pending_tab.get_attribute("aria-selected") == "true")

        row = page.locator("table.package-qc-table tbody tr").filter(has_text=qc_no).first
        ctx.watch.highlight(row, "目标质检单")
        row.wait_for(state="visible", timeout=30000)
        checked("找到演示质检单行", qc_no in row.inner_text())

        ctx.watch.pace("打开行操作菜单")
        more_button = row.get_by_role("button", name="更多", exact=True)
        ctx.watch.click(more_button)
        menu = page.locator(
            "#erp-row-action-menu-root .erp-row-action-menu-portal.row-action-menu:visible"
        ).first
        menu.wait_for(state="visible", timeout=10000)
        assign_button = menu.get_by_role("button", name="分配", exact=True).first
        assign_button.wait_for(state="visible", timeout=10000)
        checked("行菜单包含分配动作", assign_button.is_visible())
        result["screenshots"]["row_action_menu"] = _shot(ctx, artifact_dir, "00-row-action-menu")

        ctx.watch.pace("点击行菜单分配")
        ctx.watch.click(assign_button)
        modal = page.locator(
            "section.standard-modal.form-modal",
            has=page.locator("#packageQcAssignTitle"),
        ).first
        modal.wait_for(state="visible", timeout=15000)

        title = modal.locator("#packageQcAssignTitle")
        modal_text = modal.inner_text()
        checked("仍在包裹质检列表页", "/purchase/qc/packageQc" in page.url, page.url)
        checked("打开的是分配弹窗", title.is_visible() and title.inner_text().strip() == "分配")
        checked("弹窗包含质检员", "质检员" in modal_text)
        for forbidden in ("抽检", "全检", "抽检比例"):
            checked(f"弹窗不包含 {forbidden}", forbidden not in modal_text, modal_text)

        ctx.watch.pace("选择质检员")
        ctx.watch.click(modal.locator(".el-select").first)
        dropdown = page.locator(".el-select-dropdown:visible").last
        dropdown.locator(".el-select-dropdown__item:visible").first.wait_for(
            state="visible", timeout=10000
        )
        option = dropdown.locator(".el-select-dropdown__item:visible").filter(
            has_text=inspector
        ).first
        option.wait_for(state="visible", timeout=10000)
        ctx.watch.click(option)

        ctx.watch.pace("查看分配弹窗")
        result["screenshots"]["assign_modal"] = _shot(ctx, artifact_dir, "01-assign-modal")

        if not submit:
            result["title"] = title.inner_text()
            checked("预检未发起分配请求", len(assign_requests) == 0, repr(assign_requests))
            ctx.watch.click(modal.get_by_role("button", name="取消", exact=True))
            modal.wait_for(state="detached", timeout=10000)
        else:
            ctx.watch.pace("提交分配")
            submit_button = modal.get_by_role("button", name="分配", exact=True).last
            with page.expect_response(
                lambda response: "/oms/packageQc/batchAssign" in response.url,
                timeout=60000,
            ) as response_info:
                ctx.watch.click(submit_button)

            response = response_info.value
            checked("分配接口 HTTP 成功", response.ok, str(response.status))
            response_body = response.json()
            checked(
                "分配接口业务成功",
                response_body.get("code") in (0, 200),
                json.dumps(response_body, ensure_ascii=False)[:500],
            )
            checked("实际发起一次分配请求", len(assign_requests) == 1, repr(assign_requests))
            items = _request_items(assign_requests[0])
            for item in items:
                checked("请求体不含 qcExecution", "qcExecution" not in item, repr(item))
                checked("请求体不含 sampleRate", "sampleRate" not in item, repr(item))
                checked("请求体包含 inspectorId", bool(item.get("inspectorId")), repr(item))
            result["request_body"] = assign_requests[0]
            result["response_body"] = response_body

            success = page.locator(
                "section.standard-modal.form-modal",
                has=page.locator("#packageQcBatchResultTitle"),
            ).first
            success.wait_for(state="visible", timeout=20000)
            success_text = success.inner_text()
            checked("显示分配成功弹窗", success.locator("#packageQcBatchResultTitle").is_visible())
            checked("成功数量为 1 张", "成功 1 张" in success_text, success_text)
            checked("成功弹窗包含演示单号", qc_no in success_text, success_text)
            result["screenshots"]["assign_success"] = _shot(
                ctx, artifact_dir, "02-assign-success"
            )

            ctx.watch.pace("关闭成功弹窗")
            ctx.watch.click(success.get_by_role("button", name="知道了", exact=True))
            success.wait_for(state="detached", timeout=10000)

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
            checked("切换到待执行页签", execute_tab.get_attribute("aria-selected") == "true")
            execute_row = page.locator("table.package-qc-table tbody tr").filter(
                has_text=qc_no
            ).first
            execute_row.wait_for(state="visible", timeout=30000)
            checked("待执行列表出现演示单", qc_no in execute_row.inner_text())
            result["screenshots"]["execute_list"] = _shot(
                ctx, artifact_dir, "03-execute-list"
            )

        report_path = report_dir / f"package-qc-assign-modal-demo-{stamp}.json"
        result["report_path"] = str(report_path)
        report_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return result
    finally:
        page.remove_listener("request", on_request)

