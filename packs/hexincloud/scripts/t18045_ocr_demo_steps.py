"""T-18045 发票上传 OCR 自动识别演示步骤。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _project_paths import workspace_scripts_dir  # noqa: E402

import t18045_demo_steps as ds  # noqa: E402

STATE_FILE = workspace_scripts_dir() / "t18045_ocr_demo_state.json"


def run_ocr_demo(ctx):
    page = ctx.page
    st = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    no = st["statementNo"]
    ds.ensure_safe_watch(ctx)
    ctrl = getattr(ctx.watch, "_controller", None)
    if ctrl is not None and getattr(ctrl, "speed_index", 3) == 3:
        ctrl.speed_index = 1
    ds.wait_list_loaded(page)

    ds.pace(ctx, f"OCR 演示：打开对账单 {no} 详情")
    ds.search_by_keyword(ctx, no)
    bill_row = ds.row(page, no)
    bill_row.wait_for(state="visible", timeout=30000)
    ctx.watch.click(bill_row.locator(".erp-doc-no__link"))
    page.get_by_text("返回对账单列表").wait_for(state="visible", timeout=30000)
    header = page.locator(".erp-detail-header")
    header.wait_for(state="visible", timeout=15000)
    page.locator(".detail-table-wrap table tbody tr").first.wait_for(state="visible", timeout=30000)

    ds.pace(ctx, "切换到「对账发票」页签")
    ctx.watch.click(page.get_by_role("tab", name="对账发票"))
    page.locator(".statement-invoice-bar").wait_for(state="visible", timeout=15000)

    ds.pace(ctx, "点击「维护发票」打开上传弹窗")
    ctx.watch.click(page.locator(".statement-invoice-actions button").filter(has_text="维护发票"))
    inv_modal = page.locator(".statement-invoice-modal")
    inv_modal.wait_for(state="visible", timeout=15000)

    ds.pace(ctx, "选择真实增值税发票图片上传，等待华为云 OCR 自动识别")
    inv_modal.locator("input[type=file]").set_input_files(st["imagePath"])
    with page.expect_response(
        lambda r: "/oms/processingStatement/invoice/upload" in r.url and r.status == 200,
        timeout=180000,
    ) as resp_info:
        ctx.watch.click(inv_modal.locator(".statement-invoice-upload-actions .query-btn-primary"))
    body = resp_info.value.json()
    assert body.get("code") == 200, f"发票上传失败: {body}"

    inv_row = inv_modal.locator("table.statement-invoice-table tbody tr").filter(
        has_text=st["imageName"]).first
    inv_row.wait_for(state="visible", timeout=30000)
    row_text = inv_row.inner_text()
    assert st["expectedInvoiceNo"] in row_text, f"OCR 未识别出发票号: {row_text}"
    assert st["expectedTotalAmount"] in row_text, f"OCR 未识别出含税总额: {row_text}"
    assert "176.99" in row_text and "23.01" in row_text, f"OCR 金额字段异常: {row_text}"
    assert "识别正常" in row_text, f"OCR 状态非识别正常: {row_text}"

    ds.pace(ctx, "OCR 识别结果：发票号 62341429、含税 200.00、不含税 176.99、税额 23.01，状态「识别正常」")
    ds.pace(ctx, "展开 OCR 自动识别出的发票商品明细")
    with page.expect_response(
        lambda r: "/oms/processingStatement/invoice/details" in r.url and r.status == 200,
        timeout=15000,
    ):
        ctx.watch.click(inv_row.locator(".invoice-expand-btn"))
    item_row = inv_modal.locator(".invoice-item-row").filter(has_text="92号车用汽油").first
    item_row.wait_for(state="visible", timeout=15000)
    detail_text = inv_modal.inner_text()
    assert "92号车用汽油" in detail_text and "13%" in detail_text, f"OCR 发票明细异常: {detail_text[:400]}"

    ds.pace(ctx, "OCR 演示完成：发票号码、金额、税额、购销方及商品明细已自动识别")
    return {}
