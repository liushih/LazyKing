"""加工出库转已出库门禁回归：提货单附件未上传时行内入口必须禁用并提示。"""

from __future__ import annotations


def ship_gate_disabled(ctx):
    page = ctx.page
    out_no = ctx.vars["out_no"]
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOutbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
        page.locator("button.platform-status-tab").filter(has_text="待出库").first.click()
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    row.get_by_role("button", name="更多", exact=True).click()
    item = page.locator(".row-action-menu:visible").get_by_role("button", name="转至已出库", exact=True).first
    item.wait_for(state="visible", timeout=6000)
    disabled = item.is_disabled()
    title = ""
    if not disabled:
        page.keyboard.press("Escape")
        raise RuntimeError("提货单附件未上传时「转至已出库」仍可点击")
    trigger = page.locator(".row-action-menu:visible .erp-disabled-tip-trigger").first
    if trigger.count():
        trigger.hover()
        tooltip = page.locator(".el-popper:visible").filter(has_text="提货单附件未上传").first
        tooltip.wait_for(state="visible", timeout=6000)
        title = tooltip.inner_text().strip()
    page.keyboard.press("Escape")
    if "提货单附件未上传" not in title:
        raise RuntimeError("禁用提示文案缺失：%r" % title)
    return {"out_no": out_no, "disabled": disabled, "title": title}
