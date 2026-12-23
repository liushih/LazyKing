"""T-16651 申请退还弹窗校验，并按「需要质检」退 1 件。"""


def submit_one(ctx):
    page = ctx.page
    page.get_by_role("button", name="申请退还", exact=True).click()
    dialog = page.locator("section.standard-modal")
    dialog.wait_for(timeout=10000)
    body = dialog.inner_text()
    for required in ("本次退还数量", "库内疵品仓", "物流方式", "物流单号", "需要"):
        if required not in body:
            raise AssertionError(f"退还弹窗缺少「{required}」")
    if "良品数量" in body or "疵品数量" in body:
        raise AssertionError("退还弹窗仍按良品/疵品分列")
    qty = dialog.locator(".el-input__inner").last
    confirm = page.get_by_role("button", name="确认申请退还", exact=True)

    qty.fill("0")
    confirm.click()
    if "总退还数量不能为 0" not in dialog.inner_text():
        raise AssertionError("合计为 0 时未提示「总退还数量不能为 0」")

    qty.fill("9")
    confirm.click()
    if "退还数量不能超过可核销量" not in dialog.inner_text():
        raise AssertionError("超量时未提示「退还数量不能超过可核销量」")

    qty.fill("1")
    with page.expect_response(lambda r: "requisition" in r.url and r.request.method == "POST" and r.status == 200, timeout=20000):
        confirm.click()
    page.get_by_text("操作成功").wait_for(timeout=10000)
    return {"returned_qty": "1"}
