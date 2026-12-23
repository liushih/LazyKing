"""B-14875 包裹页批量操作「填写箱唛」入口显示校验。"""

from __future__ import annotations


def check_no_selection(ctx):
    btn = ctx.page.locator(".toolbar-batch-dropdown .toolbar-action-btn")
    btn.wait_for(state="visible", timeout=15000)
    checked = ctx.page.locator("table tbody input.standard-checkbox:checked").count()
    assert checked == 0, f"初始状态不应有勾选行，实际 {checked}"
    if not btn.is_disabled():
        raise AssertionError("未勾选包裹时「批量操作」按钮应处于禁用状态")
    visible_items = [
        i
        for i in range(ctx.page.get_by_text("填写箱唛", exact=True).count())
        if ctx.page.get_by_text("填写箱唛", exact=True).nth(i).is_visible()
    ]
    assert not visible_items, "未勾选包裹时页面不应出现可见的「填写箱唛」入口"
    return {}


def open_batch_dropdown(ctx):
    btn = ctx.page.locator(".toolbar-batch-dropdown .toolbar-action-btn")
    btn.wait_for(state="visible", timeout=15000)
    assert not btn.is_disabled(), "勾选包裹后「批量操作」按钮应可用"
    ctx.watch.click(btn)
    item = ctx.page.locator(".el-dropdown-menu:visible").get_by_text("填写箱唛", exact=True)
    item.wait_for(state="visible", timeout=10000)
    return {}
