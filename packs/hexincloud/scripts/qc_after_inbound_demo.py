"""加工入库质检演示：订单数量、无疵品写 0、疵品进出确认关联。"""

from __future__ import annotations


def _row_with(page, text):
    row = page.locator("table tbody tr").filter(has_text=text).first
    row.wait_for(state="visible", timeout=30000)
    return row


def filter_qc(ctx) -> None:
    page = ctx.page
    qc_no = ctx.vars["qc_no"]
    expand = page.get_by_role("button", name="展开", exact=True).first
    try:
        if expand.is_visible():
            expand.click()
    except Exception:
        pass
    page.get_by_role("textbox", name="质检单号", exact=True).fill(qc_no)
    with page.expect_response(lambda r: "/oms/packageQc/list" in r.url, timeout=30000):
        page.locator(".query-btn-primary").last.click()
    _row_with(page, qc_no)


def assert_row_defect_qty(ctx) -> None:
    page = ctx.page
    qc_no = ctx.vars["qc_no"]
    expected = str(ctx.vars.get("defect_qty") or "0")
    row = _row_with(page, qc_no)
    headers = [h.strip() for h in page.locator("table").first.locator("thead th").all_inner_texts()]
    if "疵品数量" not in headers:
        tables = page.locator("table")
        for i in range(tables.count()):
            texts = [h.strip() for h in tables.nth(i).locator("thead th").all_inner_texts()]
            if "疵品数量" in texts:
                headers = texts
                row = tables.nth(i).locator("tbody tr").filter(has_text=qc_no).first
                row.wait_for(state="visible", timeout=30000)
                break
    if "疵品数量" not in headers:
        raise AssertionError("列表未找到「疵品数量」列")
    cell = row.locator("td").nth(headers.index("疵品数量")).inner_text().strip()
    if cell != expected:
        raise AssertionError(f"疵品数量期望「{expected}」，实际「{cell}」")


def open_detail(ctx) -> None:
    page = ctx.page
    qc_no = ctx.vars["qc_no"]
    qc_id = ctx.vars["qc_id"]
    expected = str(ctx.vars.get("order_qty") or "").strip()
    with page.expect_response(lambda r: f"/oms/packageQc/{qc_id}" in r.url, timeout=30000):
        page.goto(f"{ctx.vars['BASE_URL']}/purchase/packageQcChild/detail?id={qc_id}&qcOrderNo={qc_no}")
    item = page.locator(".el-form-item").filter(has_text="订单数量").first
    item.wait_for(state="visible", timeout=30000)
    from playwright.sync_api import expect
    expect(item.locator(".el-form-item__content").first).to_have_text(expected, timeout=30000)


def assert_defect_row(ctx) -> None:
    page = ctx.page
    expected = str(ctx.vars.get("defect_qty") or "").strip()
    card = page.locator("section.detail-card:visible").filter(
        has=page.locator(".detail-card-title", has_text="疵品行")).first
    card.wait_for(state="visible", timeout=30000)
    headers = [h.strip() for h in card.locator("thead th").all_inner_texts()]
    if "疵品数" not in headers:
        raise AssertionError(f"疵品行未找到「疵品数」列：{headers}")
    cells = card.locator("tbody tr td").all_inner_texts()
    values = [c.strip() for c in cells]
    if expected and expected not in values:
        raise AssertionError(f"疵品行未出现疵品数「{expected}」：{values}")


def open_defect_confirm(ctx) -> None:
    page = ctx.page
    confirm_no = ctx.vars["confirm_no"]
    link = page.get_by_role("button", name=confirm_no, exact=True).first
    link.wait_for(state="visible", timeout=30000)
    link.click()
    _row_with(page, confirm_no)
    page.wait_for_load_state("domcontentloaded")


def assert_row_status(ctx) -> None:
    page = ctx.page
    qc_no = ctx.vars["qc_no"]
    expected = str(ctx.vars.get("expect_status") or "待仓储确认")
    tables = page.locator("table")
    row = None
    headers: list[str] = []
    for i in range(tables.count()):
        texts = [h.strip() for h in tables.nth(i).locator("thead th").all_inner_texts()]
        if "状态" in texts:
            candidate = tables.nth(i).locator("tbody tr").filter(has_text=qc_no).first
            if candidate.count():
                headers, row = texts, candidate
                break
    if row is None:
        raise AssertionError(f"列表未找到质检单 {qc_no}")
    cell = row.locator("td").nth(headers.index("状态")).inner_text().strip()
    if expected not in cell:
        raise AssertionError(f"状态期望包含「{expected}」，实际「{cell}」")
