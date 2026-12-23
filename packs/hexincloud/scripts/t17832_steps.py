"""T-17832 疵品调拨入库上架回归步骤。"""


def check_row_checkbox(ctx):
    """勾选当前 in_no 行的复选框；吸顶表头会拦截坐标点击，改用 DOM click。"""
    in_no = ctx.vars["in_no"]
    page = ctx.page
    row = page.locator("table tbody tr").filter(has_text=in_no).first
    row.wait_for(state="visible", timeout=15000)
    checkbox = row.locator("input.standard-checkbox").first
    if checkbox.is_checked():
        return
    checkbox.evaluate("el => el.click()")
    page.wait_for_function("el => el.checked", arg=checkbox.element_handle(), timeout=5000)
