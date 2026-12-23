"""T-16651 入库详情、质检详情抬头、质检类型筛选项。"""


def _field_value(scope, label: str) -> str:
    field = scope.locator(".detail-field").filter(has_text=label).first
    return field.locator(".detail-value").inner_text().strip()


def inbound_detail(ctx):
    page = ctx.page
    in_no = ctx.vars["in_no"]
    qc_no = ctx.vars["qc_no"]
    logistics_name = ctx.vars["logistics_name"]
    tracking_no = ctx.vars["tracking_no"]
    page.get_by_placeholder("请输入入库单号").fill(in_no)
    page.keyboard.press("Enter")
    in_button = page.get_by_role("button", name=in_no, exact=True)
    in_button.wait_for()
    row = page.locator("tr").filter(has=in_button)
    row.get_by_role("button", name=qc_no, exact=True).wait_for()
    in_button.click()
    dialog = page.locator("section.order-in-detail-modal")
    dialog.get_by_text("是否质检", exact=True).wait_for()
    dialog.get_by_text(logistics_name, exact=True).wait_for(timeout=8000)
    body = dialog.inner_text()
    for required in ("是否质检", "需要", "库内疵品仓", qc_no, "已上架", tracking_no, logistics_name):
        if required not in body:
            raise AssertionError(f"入库详情缺少「{required}」")
    if _field_value(dialog, "物流方式") != logistics_name:
        raise AssertionError(f"物流方式应显示名称，当前是「{_field_value(dialog, '物流方式')}」")
    if body.count("库内疵品仓") < 2:
        raise AssertionError("入库详情没有带出库内疵品仓名称")
    if "(质检中)" in body:
        raise AssertionError("质检已完成的入库详情仍显示质检中")
    dialog.get_by_role("button", name=qc_no, exact=True).click()
    page.wait_for_url("**/purchase/otherInboundQcDetail**", timeout=8000)
    qc_block = page.locator("section.detail-block").filter(has_text="质检类型")
    qc_block.get_by_text("领用退还入库", exact=True).wait_for()
    if "/purchase/inspectionDetail" in page.url:
        raise AssertionError("质检单号仍打开采购入库质检")


def qc_header(ctx):
    page = ctx.page
    page.get_by_text("库内疵品仓", exact=True).wait_for()
    body = page.locator("body").inner_text()
    if "领用退还入库" not in body:
        shown = "样品入库" if "样品入库" in body else "未找到类型文案"
        raise AssertionError(f"质检详情类型应显示领用退还入库，当前是{shown}")
    if "库内疵品仓" not in body:
        raise AssertionError("质检详情没有疵品调入仓库")


def qc_type_filter(ctx):
    page = ctx.page
    field = page.locator(".filter-field").filter(has_text="质检类型")
    field.locator(".el-select").click()
    option = page.locator(".el-select-dropdown__item").filter(has_text="领用退还入库")
    option.first.wait_for(timeout=8000)
    if option.count() < 1:
        raise AssertionError("其他入库质检的质检类型筛选项没有领用退还入库")
