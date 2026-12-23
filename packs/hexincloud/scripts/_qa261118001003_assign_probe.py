"""QA261118001003 包裹质检分配弹窗完整浏览器回归。

验证批量分配、质检员必填校验、单条分配、请求体、成功提示及待执行列表字段。
不重置任何数据；QA261119001003 仅作为抽检 30% 不被改动的保护数据。
"""

from __future__ import annotations

import json
import time
import traceback
from pathlib import Path
from typing import Any


BATCH_IDS = ["910561927904768021", "910560891748102229"]
BATCH_NOS = ["QA261118001004", "QA261118001001"]
SINGLE_ID = "910053802516824112"
SINGLE_NO = "QA261116001009"
PRESERVED_NO = "QA261119001003"
INSPECTOR = "程序猿"
DOCUMENT_TEMPLATE = "衣服"


def _shot(ctx, out_dir: Path, name: str) -> str:
    path = out_dir / f"{name}.png"
    ctx.page.screenshot(path=str(path), full_page=False)
    return str(path)


def _request_body(request: Any) -> Any:
    try:
        return request.post_data_json
    except Exception:
        raw = request.post_data
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw


def _rows_from_body(body: Any) -> list[dict[str, Any]]:
    if not isinstance(body, list):
        raise AssertionError(f"batchAssign 请求体必须为数组，实际为：{body!r}")
    if not body or not all(isinstance(item, dict) for item in body):
        raise AssertionError(f"batchAssign 请求体数组内容非法：{body!r}")
    return body


def _wait_for_row(page: Any, qc_no: str):
    row = page.locator("table.package-qc-table tbody tr").filter(has_text=qc_no).first
    row.wait_for(state="visible", timeout=30000)
    return row


def _ensure_checked(row: Any) -> None:
    checkbox = row.locator("input.standard-checkbox").first
    checkbox.wait_for(state="visible", timeout=10000)
    if not checkbox.is_checked():
        checkbox.check()
    if not checkbox.is_checked():
        raise AssertionError(f"未成功勾选行：{row.inner_text()[:200]}")


def _select_inspector(page: Any, modal: Any, inspector: str) -> None:
    select = modal.locator(".el-select").first
    select.wait_for(state="visible", timeout=10000)
    select.click()
    dropdown = page.locator(".el-select-dropdown:visible").last
    option = dropdown.locator(".el-select-dropdown__item:visible").filter(
        has_text=inspector
    ).first
    option.wait_for(state="visible", timeout=15000)
    option.click()
    page.wait_for_timeout(300)


def _wait_success(page: Any, expected_count: int) -> tuple[Any, str]:
    success = page.locator(
        "section.standard-modal.form-modal",
        has=page.locator("#packageQcBatchResultTitle"),
    ).first
    success.wait_for(state="visible", timeout=20000)
    text = success.inner_text()
    if f"成功 {expected_count} 张" not in text:
        raise AssertionError(f"成功弹窗未显示“成功 {expected_count} 张”：{text}")
    return success, text


def _close_success(ctx, success: Any) -> None:
    ctx.watch.pace("关闭成功弹窗")
    button = success.get_by_role("button", name="知道了", exact=True)
    ctx.watch.click(button)
    success.wait_for(state="detached", timeout=10000)


def _validate_request_items(items: list[dict[str, Any]], expected_ids: list[str]) -> None:
    actual_ids = [str(item.get("id")) for item in items]
    if sorted(actual_ids) != sorted(expected_ids):
        raise AssertionError(f"请求 ID 不匹配：期望 {expected_ids}，实际 {actual_ids}")
    if len(actual_ids) != len(set(actual_ids)):
        raise AssertionError(f"请求 ID 重复：{actual_ids}")
    for item in items:
        if item.get("documentTemplate") != DOCUMENT_TEMPLATE:
            raise AssertionError(f"documentTemplate 不正确：{item!r}")
        if not item.get("inspectorId"):
            raise AssertionError(f"inspectorId 为空：{item!r}")
        for forbidden in ("qcExecution", "sampleRate"):
            if forbidden in item:
                raise AssertionError(f"请求体不应包含 {forbidden}：{item!r}")


def _switch_tab(page: Any, label: str) -> Any:
    tab = page.locator(
        ".delivery-status-tabs .delivery-status-tab",
        has_text=label,
    ).first
    tab.wait_for(state="visible", timeout=15000)
    if tab.get_attribute("aria-selected") != "true":
        with page.expect_response(
            lambda response: "/oms/packageQc/list" in response.url,
            timeout=30000,
        ):
            tab.click()
    page.wait_for_timeout(500)
    if tab.get_attribute("aria-selected") != "true":
        raise AssertionError(f"未切换到“{label}”页签")
    return tab


def run(ctx) -> dict:
    page = ctx.page
    stamp = time.strftime("%Y%m%d-%H%M%S")
    artifact_dir = (
        Path(ctx.workspace_dir)
        / "browser"
        / "artifacts"
        / f"qa261118001003-assign-dialog-{stamp}"
    )
    report_dir = Path(ctx.workspace_dir) / "browser" / "reports"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)
    report_path = report_dir / f"qa261118001003-assign-dialog-{stamp}.json"

    assign_requests: list[dict[str, Any]] = []

    def on_request(request: Any) -> None:
        if "/oms/packageQc/batchAssign" in request.url and request.method == "POST":
            assign_requests.append(
                {
                    "url": request.url,
                    "body": _request_body(request),
                }
            )

    page.on("request", on_request)
    result: dict[str, Any] = {
        "mode": "watch" if ctx.watch.enabled else "headless",
        "artifact_dir": str(artifact_dir),
        "report_path": str(report_path),
        "assertions": [],
        "screenshots": {},
        "assign_requests": [],
        "responses": [],
    }

    def checked(name: str, condition: bool, detail: str = "") -> None:
        if not condition:
            raise AssertionError(detail or name)
        result["assertions"].append(name)

    try:
        _switch_tab(page, "待分配")

        batch_rows = []
        for qc_no in BATCH_NOS:
            row = _wait_for_row(page, qc_no)
            checked(f"待分配列表存在 {qc_no}", qc_no in row.inner_text())
            _ensure_checked(row)
            batch_rows.append(row)
        result["screenshots"]["batch_selected"] = _shot(
            ctx, artifact_dir, "00-batch-selected"
        )

        batch_button = page.get_by_role("button", name="批量分配", exact=True).first
        batch_button.wait_for(state="visible", timeout=10000)
        ctx.watch.pace("打开批量分配弹窗")
        ctx.watch.click(batch_button)

        batch_modal = page.locator(
            "section.standard-modal.form-modal",
            has=page.locator("#packageQcAssignTitle"),
        ).first
        batch_modal.wait_for(state="visible", timeout=15000)
        batch_title = batch_modal.locator("#packageQcAssignTitle").inner_text().strip()
        batch_text = batch_modal.inner_text()
        checked("批量弹窗标题为批量分配", batch_title == "批量分配", batch_title)
        checked("批量弹窗包含质检员", "质检员" in batch_text, batch_text)
        checked("批量弹窗不包含抽检/全检", "抽检" not in batch_text and "全检" not in batch_text, batch_text)

        before_invalid = len(assign_requests)
        submit_button = batch_modal.get_by_role("button", name="分配", exact=True).last
        ctx.watch.pace("未选择质检员直接提交")
        ctx.watch.click(submit_button)
        error = batch_modal.locator("p.modal-field-error").filter(
            has_text="请选择质检员"
        ).first
        error.wait_for(state="visible", timeout=10000)
        checked("未选质检员显示必填错误", error.inner_text().strip() == "请选择质检员")
        checked("必填错误时弹窗保持打开", batch_modal.is_visible())
        page.wait_for_timeout(700)
        checked(
            "必填校验不发起 batchAssign 请求",
            len(assign_requests) == before_invalid,
            repr(assign_requests[before_invalid:]),
        )
        result["screenshots"]["required_validation"] = _shot(
            ctx, artifact_dir, "01-required-validation"
        )

        ctx.watch.pace("选择批量分配质检员")
        _select_inspector(page, batch_modal, INSPECTOR)
        checked("批量分配已选择质检员", INSPECTOR in batch_modal.inner_text())
        result["screenshots"]["batch_modal"] = _shot(
            ctx, artifact_dir, "02-batch-modal"
        )

        bulk_start = len(assign_requests)
        ctx.watch.pace("提交批量分配")
        with page.expect_response(
            lambda response: "/oms/packageQc/batchAssign" in response.url
            and response.request.method == "POST",
            timeout=60000,
        ) as response_info:
            ctx.watch.click(submit_button)
        bulk_response = response_info.value
        checked("批量分配 HTTP 成功", bulk_response.ok, str(bulk_response.status))
        bulk_response_body = bulk_response.json()
        checked(
            "批量分配业务成功",
            bulk_response_body.get("code") in (0, 200),
            json.dumps(bulk_response_body, ensure_ascii=False)[:800],
        )
        page.wait_for_timeout(700)
        checked(
            "批量分配只发起一次请求",
            len(assign_requests) - bulk_start == 1,
            repr(assign_requests[bulk_start:]),
        )
        bulk_request = assign_requests[bulk_start]["body"]
        bulk_items = _rows_from_body(bulk_request)
        checked("批量分配请求数组长度为 2", len(bulk_items) == 2, repr(bulk_items))
        _validate_request_items(bulk_items, BATCH_IDS)
        checked("批量请求字段符合约定", True)
        result["bulk_request"] = bulk_request
        result["bulk_response"] = bulk_response_body

        success, success_text = _wait_success(page, 2)
        for qc_no in BATCH_NOS:
            checked(f"批量成功弹窗包含 {qc_no}", qc_no in success_text, success_text)
        result["screenshots"]["bulk_success"] = _shot(
            ctx, artifact_dir, "03-bulk-success"
        )
        _close_success(ctx, success)

        single_row = _wait_for_row(page, SINGLE_NO)
        ctx.watch.highlight(single_row, "单条分配目标单")
        ctx.watch.pace("打开单条行操作菜单")
        more = single_row.get_by_role("button", name="更多", exact=True)
        ctx.watch.click(more)
        menu = page.locator(
            "#erp-row-action-menu-root .erp-row-action-menu-portal.row-action-menu:visible"
        ).first
        menu.wait_for(state="visible", timeout=10000)
        assign = menu.get_by_role("button", name="分配", exact=True).first
        assign.wait_for(state="visible", timeout=10000)
        ctx.watch.click(assign)

        single_modal = page.locator(
            "section.standard-modal.form-modal",
            has=page.locator("#packageQcAssignTitle"),
        ).first
        single_modal.wait_for(state="visible", timeout=15000)
        single_title = single_modal.locator("#packageQcAssignTitle").inner_text().strip()
        single_text = single_modal.inner_text()
        checked("单条弹窗标题为分配", single_title == "分配", single_title)
        checked("单条弹窗包含质检员", "质检员" in single_text, single_text)
        checked("单条弹窗不包含抽检/全检", "抽检" not in single_text and "全检" not in single_text, single_text)

        ctx.watch.pace("选择单条分配质检员")
        _select_inspector(page, single_modal, INSPECTOR)
        checked("单条分配已选择质检员", INSPECTOR in single_modal.inner_text())
        result["screenshots"]["single_modal"] = _shot(
            ctx, artifact_dir, "04-single-modal"
        )

        single_start = len(assign_requests)
        single_submit = single_modal.get_by_role("button", name="分配", exact=True).last
        ctx.watch.pace("提交单条分配")
        with page.expect_response(
            lambda response: "/oms/packageQc/batchAssign" in response.url
            and response.request.method == "POST",
            timeout=60000,
        ) as response_info:
            ctx.watch.click(single_submit)
        single_response = response_info.value
        checked("单条分配 HTTP 成功", single_response.ok, str(single_response.status))
        single_response_body = single_response.json()
        checked(
            "单条分配业务成功",
            single_response_body.get("code") in (0, 200),
            json.dumps(single_response_body, ensure_ascii=False)[:800],
        )
        page.wait_for_timeout(700)
        checked(
            "单条分配只发起一次请求",
            len(assign_requests) - single_start == 1,
            repr(assign_requests[single_start:]),
        )
        single_request = assign_requests[single_start]["body"]
        single_items = _rows_from_body(single_request)
        checked("单条分配请求数组长度为 1", len(single_items) == 1, repr(single_items))
        _validate_request_items(single_items, [SINGLE_ID])
        checked("单条请求字段符合约定", True)
        result["single_request"] = single_request
        result["single_response"] = single_response_body

        success, success_text = _wait_success(page, 1)
        checked("单条成功弹窗包含目标单号", SINGLE_NO in success_text, success_text)
        result["screenshots"]["single_success"] = _shot(
            ctx, artifact_dir, "05-single-success"
        )
        _close_success(ctx, success)

        _switch_tab(page, "待执行")
        expected_rows = [*BATCH_NOS, SINGLE_NO]
        result["execute_rows"] = {}
        for qc_no in expected_rows:
            row = _wait_for_row(page, qc_no)
            text = row.inner_text()
            ctx.watch.highlight(row, f"待执行 {qc_no}")
            result["execute_rows"][qc_no] = text
            checked(f"{qc_no} 已进入待执行", "待执行" in text, text)
            checked(f"{qc_no} 质检员为{INSPECTOR}", INSPECTOR in text, text)
            checked(f"{qc_no} 抽检比例为 100%", "100%" in text, text)

        preserved = _wait_for_row(page, PRESERVED_NO)
        preserved_text = preserved.inner_text()
        ctx.watch.highlight(preserved, "抽检 30% 保护数据")
        result["execute_rows"][PRESERVED_NO] = preserved_text
        checked("保护单仍在待执行", "待执行" in preserved_text, preserved_text)
        checked("保护单质检员仍为程序猿", INSPECTOR in preserved_text, preserved_text)
        checked("保护单抽检比例仍为 30%", "30%" in preserved_text, preserved_text)
        result["screenshots"]["execute_list"] = _shot(
            ctx, artifact_dir, "06-execute-list"
        )

        result["assign_requests"] = assign_requests
        result["status"] = "passed"
        return result
    except Exception as exc:
        result["status"] = "failed"
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["traceback"] = traceback.format_exc()
        try:
            result["screenshots"]["failure"] = _shot(
                ctx, artifact_dir, "99-failure"
            )
        except Exception:
            pass
        raise
    finally:
        page.remove_listener("request", on_request)
        result["assign_requests"] = assign_requests
        report_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
