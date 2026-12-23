"""T-16991 包裹签收页：海外仓目的禁用、国内目的可签收。"""

from datetime import datetime, timedelta


def run(ctx):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    overseas = str(ctx.vars["overseas_out_no"])
    domestic = str(ctx.vars["domestic_out_no"])
    receive_time = (datetime.now() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")

    page.goto(f"{base}/transferPackageReceiveChild/index", wait_until="domcontentloaded")

    _query(page, overseas)
    row = page.locator("table tbody tr").filter(has_text=overseas).first
    row.wait_for(state="visible", timeout=20000)
    ctx.watch.check(row.locator("input.standard-checkbox"))
    sign = page.get_by_role("button", name="签收", exact=True)
    assert row.locator("input.standard-checkbox").is_checked(), "海外仓目的包裹未勾选"
    assert sign.is_disabled(), "海外仓目的包裹签收按钮应禁用"

    _query(page, domestic)
    row = page.locator("table tbody tr").filter(has_text=domestic).first
    row.wait_for(state="visible", timeout=20000)
    ctx.watch.check(row.locator("input.standard-checkbox"))
    sign = page.get_by_role("button", name="签收", exact=True)
    assert sign.is_enabled(), "国内目的包裹签收按钮应可用"
    ctx.watch.click(sign)

    dialog = page.locator(".standard-modal[role='dialog']").filter(has_text="签收时间")
    dialog.wait_for(state="visible", timeout=10000)
    date_input = dialog.get_by_placeholder("请选择签收时间")
    ctx.watch.fill(date_input, receive_time)
    date_input.press("Enter")
    ctx.watch.click(dialog.get_by_role("button", name="确定", exact=True))
    page.get_by_text("签收成功", exact=False).last.wait_for(timeout=20000)
    dialog.wait_for(state="hidden", timeout=10000)
    return {"domestic_out_no": domestic, "receive_time": receive_time}


def _query(page, out_no):
    field = page.locator('label.filter-field[data-query-field-key="outNo"] input.filter-control')
    field.fill(out_no)
    field.press("Enter")
