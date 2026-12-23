"""拣货列表弹窗探测：完成拣货任务 / 拣货 两种弹窗的字段，不提交。"""
from pathlib import Path


def _open(page, ctx):
    page.goto(ctx.vars["BASE_URL"] + "/wms/outboundOps/pickingList")
    page.wait_for_load_state("domcontentloaded")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=60000)


def _filter(page, key):
    try:
        with page.expect_response(lambda r: "/wms/pickList/list" in r.url, timeout=4000):
            page.get_by_role("tab", name="全部", exact=True).click()
    except Exception:
        pass
    expand = page.get_by_role("button", name="展开", exact=True).first
    try:
        if expand.is_visible():
            expand.click()
    except Exception:
        pass
    page.get_by_placeholder("请输入拣货单号").fill(key)
    with page.expect_response(lambda r: "/wms/pickList/list" in r.url, timeout=20000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=key).first
    row.wait_for(state="visible", timeout=20000)
    return row


def dump_complete(ctx):
    page = ctx.page
    _open(page, ctx)
    row = _filter(page, ctx.vars["pick_no"])
    row.locator("input.standard-checkbox").first.check()
    page.get_by_role("button", name="完成拣货任务", exact=True).first.click()
    dlg = page.locator(".el-dialog.picking-complete-dialog:visible")
    dlg.wait_for(state="visible", timeout=20000)
    print("complete dialog html:", dlg.evaluate("e => e.outerHTML.slice(0, 6000)"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    return {}


def dump_pick(ctx):
    page = ctx.page
    if "/outboundOps/pickingList" not in page.url:
        _open(page, ctx)
    row = _filter(page, ctx.vars["pick_no"])
    row.get_by_role("button", name="更多", exact=True).first.click()
    item = page.locator(".row-action-menu:visible").get_by_role("button", name="拣货", exact=True).first
    item.wait_for(state="visible", timeout=10000)
    item.click()
    dlg = page.locator(".picking-task-dialog:visible")
    dlg.wait_for(state="visible", timeout=20000)
    print("pick dialog html:", dlg.evaluate("e => e.outerHTML.slice(0, 6000)"))
    page.keyboard.press("Escape")
    return {}


def dump_pick_loaded(ctx):
    """打开拣货弹窗但不保存：等明细加载后打印输入框与按钮状态。"""
    page = ctx.page
    _open(page, ctx)
    row = _filter(page, ctx.vars["pick_no"])
    row.get_by_role("button", name="更多", exact=True).first.click()
    item = page.locator(".row-action-menu:visible").get_by_role("button", name="拣货", exact=True).first
    item.wait_for(state="visible", timeout=10000)
    item.click()
    dlg = page.locator(".picking-task-dialog:visible")
    dlg.wait_for(state="visible", timeout=20000)
    dlg.locator(".el-loading-mask").wait_for(state="hidden", timeout=60000)
    inputs = dlg.locator("input.el-input__inner[type=number]")
    inputs.first.wait_for(state="visible", timeout=60000)
    print("inputs:", inputs.count(), [inputs.nth(i).input_value() for i in range(inputs.count())])
    print("summary:", dlg.locator(".picking-task-summary").first.inner_text().replace("\n", " | ")[:400])
    print("btns:", dlg.locator("button").evaluate_all("els => els.map(e => [e.innerText.trim(), e.disabled])"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    return {}
