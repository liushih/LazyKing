"""T1 加工入库质检闭环：入库保存并提交 → 分配质检员 → 无疵品提交 → 校验列表/详情。

只在本文件内组合真实 UI 操作，复用 probe_step.fetch_all 查库拿单号。
"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from probe_step import fetch_all  # noqa: E402


def _base(ctx) -> str:
    return ctx.vars["BASE_URL"].rstrip("/")


def inbound_submit(ctx) -> dict:
    """加工入库：选已出库单 → 填完工良品 → 保存并提交，返回生成的质检单。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    sku = ctx.vars.get("sku")
    good_qty = str(ctx.vars.get("good_qty", "0"))

    page.goto(_base(ctx) + "/wms/processingInbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    page.get_by_role("button", name="新增入库", exact=True).click()
    modal = page.locator(".standard-modal:visible").first
    modal.wait_for(state="visible", timeout=20000)

    ctx.watch.click(modal.get_by_placeholder("请选择已出库且还有剩余未入数的出库单"))
    picker = page.locator(".el-dialog:visible, .standard-modal:visible").filter(has_text="选择加工出库单").last
    picker.wait_for(state="visible", timeout=20000)
    ctx.watch.fill(picker.get_by_placeholder("模糊搜索"), out_no)
    ctx.watch.click(picker.get_by_role("button", name="查询", exact=True))
    row = picker.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    ctx.watch.click(row.locator("input[type=radio]"))
    ctx.watch.click(picker.get_by_role("button", name="确定", exact=True))
    picker.wait_for(state="hidden", timeout=20000)

    line = modal.locator("table tbody tr").filter(has_text=sku).first if sku else modal.locator("table tbody tr").first
    line.wait_for(state="visible", timeout=20000)
    ctx.watch.fill(line.locator("input").nth(0), good_qty)

    with page.expect_response(lambda r: "/processingInbound/save" in r.url, timeout=60000) as info:
        ctx.watch.click(page.get_by_role("button", name="保存并提交", exact=True))
        confirm = page.locator(".el-message-box:visible")
        try:
            confirm.wait_for(state="visible", timeout=3000)
            page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary").click()
        except Exception:
            pass
    payload = info.value.json()
    if payload.get("code") not in (0, 200) or not payload.get("data"):
        raise AssertionError(f"加工入库保存失败：{payload}")
    data = payload["data"]
    in_id = int(data[0]) if isinstance(data, list) else int(data.get("inId") or data.get("id"))
    in_no = fetch_all("hexin_wms", "select in_no from wms_order_in where id=%s", (in_id,))[0][0]
    qc = fetch_all(
        "hexin_oms",
        "select id, qc_order_no, order_qty from oms_qc_inspection "
        "where source_doc_type='process_in' and source_doc_id=%s order by id desc limit 1",
        (in_id,),
    )
    if not qc:
        raise AssertionError(f"入库 {in_no} 未生成加工入库质检单")
    qc_id, qc_no, order_qty = int(qc[0][0]), qc[0][1], int(qc[0][2] or 0)
    if order_qty != int(good_qty):
        raise AssertionError(f"质检单订单数量期望 {good_qty}，实际 {order_qty}")
    return {"in_id": str(in_id), "in_no": in_no, "qc_id": str(qc_id), "qc_no": qc_no,
            "order_qty": str(order_qty)}


def _open_qc_list(ctx):
    page = ctx.page
    page.goto(_base(ctx) + "/purchase/qc/packageQc")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)


def _qc_row(page, qc_no):
    expand = page.get_by_role("button", name="展开", exact=True).first
    try:
        if expand.is_visible():
            expand.click()
    except Exception:
        pass
    box = page.get_by_role("textbox", name="质检单号", exact=True)
    box.fill(qc_no)
    with page.expect_response(lambda r: "/oms/packageQc/list" in r.url, timeout=30000):
        page.locator(".query-btn-primary").last.click()
    row = page.locator("table tbody tr").filter(has_text=qc_no).first
    row.wait_for(state="visible", timeout=30000)
    return row


def assign(ctx) -> dict:
    """待分配质检单：详情页选质检员并提交分配。"""
    page = ctx.page
    qc_no = ctx.vars["qc_no"]
    _open_qc_list(ctx)
    row = _qc_row(page, qc_no)
    row.get_by_role("button", name="详情", exact=True).click()
    page.locator(".el-form-item__label:has-text('质检部备注')").first.wait_for(state="visible", timeout=60000)
    page.get_by_text("请选择质检员", exact=True).first.click()
    page.locator(".el-select-dropdown__item:visible").first.wait_for(state="visible", timeout=8000)
    page.locator(".el-select-dropdown:visible").get_by_text("程序猿", exact=True).last.click()
    with page.expect_response(lambda r: "/oms/packageQc/assign" in r.url, timeout=60000) as info:
        page.locator(".package-qc-footer .query-btn-primary").click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise AssertionError(f"质检分配失败：{payload}")
    return {}


def submit_pass(ctx) -> dict:
    """质检执行页签：无疵品提交结果，返回提交响应的状态。"""
    page = ctx.page
    qc_no = ctx.vars["qc_no"]
    _open_qc_list(ctx)
    row = _qc_row(page, qc_no)
    row.get_by_role("button", name="详情", exact=True).click()
    page.get_by_role("tab", name="质检执行").click()
    button = page.get_by_role("button", name="提交结果", exact=True).first
    button.wait_for(state="visible", timeout=60000)
    with page.expect_response(lambda r: "/oms/packageQc/submit" in r.url, timeout=60000) as info:
        button.click()
        confirm = page.locator(".el-message-box:visible")
        try:
            confirm.wait_for(state="visible", timeout=3000)
            page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary").click()
        except Exception:
            pass
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise AssertionError(f"质检提交失败：{payload}")
    return {}


def verify_list_and_detail(ctx) -> dict:
    """列表「疵品数量」为 0，详情「订单数量」为本次入库数。"""
    from playwright.sync_api import expect

    page = ctx.page
    qc_no = ctx.vars["qc_no"]
    qc_id = ctx.vars["qc_id"]
    expected_defect = str(ctx.vars.get("defect_qty") or "0")
    expected_order = str(ctx.vars.get("order_qty") or "")
    _open_qc_list(ctx)
    row = _qc_row(page, qc_no)
    if "质检完成" not in row.inner_text():
        raise AssertionError(f"质检单 {qc_no} 状态不是质检完成：{row.inner_text()[:200]}")
    headers = [h.strip() for h in page.locator("table").first.locator("thead th").all_inner_texts()]
    if "疵品数量" not in headers:
        raise AssertionError("列表未找到「疵品数量」列")
    cell = row.locator("td").nth(headers.index("疵品数量")).inner_text().strip()
    if cell != expected_defect:
        raise AssertionError(f"疵品数量期望「{expected_defect}」，实际「{cell}」")

    with page.expect_response(lambda r: f"/oms/packageQc/{qc_id}" in r.url, timeout=30000):
        page.goto(f"{_base(ctx)}/purchase/packageQcChild/detail?id={qc_id}&qcOrderNo={qc_no}")
    item = page.locator(".el-form-item").filter(has_text="订单数量").first
    item.wait_for(state="visible", timeout=30000)
    expect(item.locator(".el-form-item__content").first).to_have_text(expected_order, timeout=30000)
    return {"list_defect_qty": expected_defect, "detail_order_qty": expected_order}
