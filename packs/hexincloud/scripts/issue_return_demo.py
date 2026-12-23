"""可见演示：领用退还质检相关页面和弹窗从头滚到尾，不提交新单。"""


def _pause(page, ms: int = 900) -> None:
    page.wait_for_timeout(ms)


def _wheel(page, locator, ticks: int = 8) -> None:
    box = locator.bounding_box()
    if not box:
        return
    page.mouse.move(box["x"] + min(box["width"] / 2, 480), box["y"] + 80)
    for _ in range(ticks):
        page.mouse.wheel(0, 320)
        _pause(page, 450)


def walk(ctx):
    page = ctx.page
    in_no = ctx.vars["in_no"]
    qc_no = ctx.vars["qc_no"]

    content = page.locator(".requisition-content")
    content.wait_for()
    _pause(page, 1200)
    _wheel(page, content, 6)

    for tab in ("出库与交接", "退还入库", "操作记录", "申请与余额"):
        page.get_by_text(tab, exact=True).click()
        _pause(page, 1000)
        _wheel(page, content, 3)

    return_btn = page.get_by_role("button", name="申请退还", exact=True)
    if return_btn.count() and return_btn.is_visible():
        return_btn.click()
        dialog = page.locator("section.standard-modal")
        dialog.wait_for()
        _pause(page, 800)
        _wheel(page, dialog, 4)
        _pause(page, 1200)
        dialog.locator("button.standard-modal-close").click()
        dialog.wait_for(state="hidden")

    page.goto(f"{ctx.vars['BASE_URL']}/wms/inbound/orderIn", wait_until="domcontentloaded")
    page.get_by_placeholder("请输入入库单号").fill(in_no)
    page.keyboard.press("Enter")
    in_button = page.get_by_role("button", name=in_no, exact=True)
    in_button.wait_for()
    _pause(page, 800)
    in_button.click()
    inbound = page.locator("section.order-in-detail-modal")
    inbound.get_by_text("是否质检", exact=True).wait_for()
    inbound.get_by_text(ctx.vars["logistics_name"], exact=True).wait_for(timeout=8000)
    _pause(page, 800)
    _wheel(page, inbound, 8)
    _pause(page, 800)
    inbound.get_by_role("button", name=qc_no, exact=True).click()
    page.wait_for_url("**/purchase/otherInboundQcDetail**")
    page.locator("section.detail-block").filter(has_text="质检类型").get_by_text("领用退还入库", exact=True).wait_for()
    _pause(page, 800)
    _wheel(page, page.locator("body"), 8)
    _pause(page, 1500)
