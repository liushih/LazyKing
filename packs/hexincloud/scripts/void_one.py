"""作废一张待审核领用退还入库。"""


def void_one(ctx):
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    in_id = ctx.vars["in_id"]
    in_no = ctx.vars["in_no"]
    page.goto(f"{base}/wms/orderInChild/create?id={in_id}", wait_until="domcontentloaded")
    page.locator("form").get_by_text(in_no, exact=True).first.wait_for()
    page.get_by_role("button", name="作废", exact=True).click()
    box = page.locator(".el-message-box")
    box.wait_for()
    box.get_by_role("button", name="确定", exact=True).click()
    page.get_by_text("作废成功", exact=False).last.wait_for(timeout=12000)
    return {"voided": in_no}
