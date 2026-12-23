"""从已发放的领用申请打开退还弹窗，选物流方式，退 1 件并需要质检。"""


def submit_return(ctx):
    page = ctx.page
    page.locator(".requisition-content").wait_for()
    page.get_by_role("button", name="申请退还", exact=True).click()
    dialog = page.locator("section.standard-modal")
    dialog.wait_for()
    page.wait_for_timeout(1200)
    dialog.locator(".modal-field").filter(has_text="物流方式").locator(".el-select__wrapper").click()
    option = page.locator(".requisition-return-logistics .el-select-dropdown__item").first
    option.wait_for(timeout=10000)
    logistics = option.inner_text().strip()
    option.click()
    page.wait_for_timeout(600)
    dialog.locator(".modal-field").filter(has_text="物流单号").locator("input").fill("DEMO-16651")
    dialog.locator("table .el-input__inner").last.fill("1")
    page.wait_for_timeout(800)
    with page.expect_response(lambda r: "requisition" in r.url and r.request.method == "POST" and r.status == 200, timeout=20000):
        page.get_by_role("button", name="确认申请退还", exact=True).click()
    page.get_by_text("操作成功").wait_for(timeout=10000)
    page.wait_for_timeout(1200)
    return {"logistics_picked": logistics}


def audit_and_putaway(ctx):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    in_no = str(ctx.vars["in_no"])
    _act(page, base, in_no, "批量审核", "是否确认批量审批通过")
    page.wait_for_timeout(800)
    _act(page, base, in_no, "一键上架", "是否确认对选中的入库单执行一键上架")
    page.wait_for_timeout(800)
    return {"putaway": in_no}


def _act(page, base, in_no, button, confirm):
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    page.get_by_placeholder("请输入入库单号").fill(in_no)
    page.keyboard.press("Enter")
    page.locator("table tbody tr").filter(has_text=in_no).first.locator("input.standard-checkbox").click()
    page.get_by_role("button", name=button, exact=True).click()
    page.locator(".el-message-box").get_by_text(confirm, exact=False).wait_for()
    page.wait_for_timeout(600)
    page.locator(".el-message-box").get_by_role("button", name="确定", exact=True).click()
    page.get_by_text("操作成功", exact=False).last.wait_for(timeout=20000)

