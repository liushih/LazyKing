"""T-17583 B2C 驳回回归：查询面板展开与转仓时间筛选处理。"""

TRANSFER_FIELD = ".filter-field[data-query-field-key='transferTime']"


def prepare_transfer_filter(ctx):
    """确保高级筛选已展开，并清空转仓时间，使早期测试单能出现在列表中。"""
    page = ctx.page
    field = page.locator(TRANSFER_FIELD)
    try:
        field.wait_for(state="visible", timeout=1500)
    except Exception:
        expand = page.get_by_role("button", name="展开", exact=True)
        if expand.count() == 0:
            expand = page.get_by_text("展开", exact=True)
        ctx.watch.click(expand.last)
        field.wait_for(state="visible", timeout=15000)
    field.hover()
    close_icon = field.locator(".el-range__close-icon")
    if close_icon.count() > 0 and close_icon.first.is_visible():
        ctx.watch.click(close_icon.first)


def check_row_checkbox(ctx):
    """勾选当前 out_no 行的复选框；吸顶表头会拦截坐标点击，改用 DOM click。"""
    out_no = ctx.vars["out_no"]
    page = ctx.page
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=15000)
    checkbox = row.locator("input.standard-checkbox").first
    if checkbox.is_checked():
        return
    checkbox.evaluate("el => el.click()")
    page.wait_for_function("el => el.checked", arg=checkbox.element_handle(), timeout=5000)

