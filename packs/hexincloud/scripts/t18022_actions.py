"""T-18022 浏览器实操：打开弹窗、填写、提交与结果采集。"""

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
RESULT = '[data-testid="batch-inner-result-dialog"]'


def _write(name: str, data) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _field(root, label: str):
    regex = re.compile(f"^{re.escape(label)}$")
    return root.locator("label.filter-field").filter(has=root.page.locator(".filter-label-text", has_text=regex)).first


def _pick_select(page, root, label: str, option_text: str, exact: bool = True) -> None:
    f = _field(root, label)
    f.locator(".el-select").first.click()
    page.wait_for_timeout(350)
    dropdown = page.locator(".el-select-dropdown:visible").last
    dropdown.wait_for(state="visible", timeout=5000)
    items = dropdown.locator(".el-select-dropdown__item")
    target = items.filter(has_text=re.compile(f"^{re.escape(option_text)}$")) if exact else items.filter(has_text=option_text)
    target.first.click()
    page.wait_for_timeout(250)


def open_dialog(ctx) -> None:
    ex.search_order(ctx)
    ex.select_rows(ctx)
    ex.open_batch_menu(ctx)
    ex.click_batch_inner(ctx)
    page = ctx.page
    page.locator(DIALOG).wait_for(state="visible", timeout=20000)


def fill_common(ctx) -> None:
    page = ctx.page
    v = ctx.vars
    dlg = page.locator(DIALOG)
    warehouse = v.get("warehouse") or "厦门普货仓"
    plan_type = v.get("type") or "印LOGO"
    _pick_select(page, dlg, "仓库", warehouse)
    _pick_select(page, dlg, "加工类型", plan_type)
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    if v.get("customizer"):
        _pick_select(page, dlg, "定制员", v["customizer"])
    brand = v.get("brand_flag") or "N"
    _pick_select(page, dlg, "客户品牌", "是" if brand == "Y" else "否")
    if brand == "Y":
        brand_input = _field(dlg, "品牌文字").locator("input").first
        brand_input.fill(v.get("brand_text") or "T18022测试品牌")
    if v.get("remark"):
        _field(dlg, "加工备注").locator("input").first.fill(v["remark"])
    for stage, pane_title, label in (("before", "加工前质检", "加工前质检"), ("after", "加工后质检", "加工后质检")):
        req = v.get(f"qc_{stage}_required") or "N"
        if req != "Y":
            continue
        pane = dlg.locator(".erp-modal-split__pane").filter(has_text=pane_title).first
        pane.locator(".qc-switch").first.click()
        page.wait_for_timeout(300)
        page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(
            has_text=re.compile("^需要$")
        ).first.click()
        page.wait_for_timeout(300)
        method = v.get(f"qc_{stage}_method") or "full_inspection"
        _pick_select(page, pane, "质检方式", "抽检" if method == "sampling" else "全检")
        page.keyboard.press("Escape")
        if stage == "after":
            after_type = v.get("qc_after_type") or "产品质检"
            _pick_select(page, pane, "质检类型", after_type)
            page.keyboard.press("Escape")
        if method == "sampling":
            rate = _field(pane, "抽检比例").locator("input").first
            rate.fill(str(v.get(f"qc_{stage}_rate") or "50"))
        if v.get(f"qc_{stage}_remark"):
            _field(pane, "质检备注").locator("input").first.fill(v[f"qc_{stage}_remark"])
    page.wait_for_timeout(300)
    _write("dialog_filled.json", {"dialog_text": dlg.inner_text()})


def upload_attachment(ctx) -> None:
    page = ctx.page
    dlg = page.locator(DIALOG)
    path = ctx.vars.get("attachment_path")
    if not path:
        _write("dialog_uploaded.json", {"skipped": True})
        return
    inp = dlg.locator('input[type="file"]').first
    inp.set_input_files(path)
    # 等附件计数或文件名出现
    deadline = time.time() + 30
    name = Path(path).name
    while time.time() < deadline:
        text = dlg.inner_text()
        if name in text or "上传失败" in text or "只支持" in text or "不能超过" in text:
            break
        page.wait_for_timeout(400)
    page.wait_for_timeout(500)
    _write("dialog_uploaded.json", {
        "messages": page.locator(".el-message").all_inner_texts(),
        "dialog_text": dlg.inner_text(),
    })


def submit_and_capture(ctx) -> None:
    page = ctx.page
    dlg = page.locator(DIALOG)
    requests = []
    responses = []

    def on_request(req):
        if "/oms/order/processingPlan" in req.url and req.method == "POST":
            try:
                body = req.post_data_json
            except Exception:
                body = req.post_data
            requests.append({"url": req.url, "body": body})

    def on_response(resp):
        if "/oms/order/processingPlan" in resp.url and resp.request.method == "POST":
            try:
                body = resp.json()
            except Exception:
                body = None
            responses.append({"url": resp.url, "status": resp.status, "body": body})
        if "/oms/order/list" in resp.url or "/oms/manualOrder/list" in resp.url:
            responses.append({"url": resp.url, "status": resp.status, "list_refresh": True})

    page.on("request", on_request)
    page.on("response", on_response)
    submit_btn = dlg.locator('[data-testid="batch-submit-audit"]')
    submit_btn.wait_for(state="visible", timeout=10000)
    submit_btn.click()
    # 等结果弹窗或错误消息
    deadline = time.time() + 120
    result = None
    while time.time() < deadline:
        if page.locator(RESULT).count():
            result = page.locator(RESULT).first.inner_text()
            break
        page.wait_for_timeout(500)
    if result is None:
        _write("submit_result.json", {
            "error": "未出现结果弹窗",
            "messages": page.locator(".el-message").all_inner_texts(),
            "dialog_visible": page.locator(DIALOG).count(),
            "requests": requests,
            "responses": responses,
        })
        raise AssertionError(f"提交后未出现结果弹窗: {page.locator('.el-message').all_inner_texts()}")
    # 等 batchLog 请求完成（fire-and-forget）
    page.wait_for_timeout(1500)
    messages = page.locator(".el-message").all_inner_texts()
    data = {
        "result_text": result,
        "messages": messages,
        "requests": requests,
        "responses": responses,
    }
    _write("submit_result.json", data)


def click_result_close(ctx) -> None:
    page = ctx.page
    res = page.locator(RESULT).first
    res.locator("button", has_text="关闭").first.click()
    page.wait_for_timeout(1500)
    _write("after_result_close.json", {
        "result_visible": page.locator(RESULT).count(),
        "dialog_visible": page.locator(DIALOG).count(),
        "messages": page.locator(".el-message").all_inner_texts(),
        "rows": page.locator("table.order-table tbody tr, table.manual-order-table tbody tr").all_inner_texts()[:5],
    })
