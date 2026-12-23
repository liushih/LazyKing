"""T-16991 入库单列表：海外仓调拨入库不支持本地审核/上架，且无行菜单。"""


def run(ctx):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    in_no = str(ctx.vars["in_no"])

    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")

    search = page.get_by_placeholder("请输入入库单号")
    ctx.watch.fill(search, in_no)
    search.press("Enter")

    row = page.locator("table tbody tr").filter(has_text=in_no).first
    row.wait_for(state="visible", timeout=20000)
    ctx.watch.check(row.locator("input.standard-checkbox"))
    assert row.locator("input.standard-checkbox").is_checked(), "海外仓入库单未勾选"
    assert page.get_by_role("button", name="批量审核", exact=True).is_disabled(), "批量审核应禁用"
    assert page.get_by_role("button", name="一键上架", exact=True).is_disabled(), "一键上架应禁用"
    assert row.locator(".row-action-more").count() == 0, "海外仓入库单不应有行菜单"
    return {"in_no": in_no}
