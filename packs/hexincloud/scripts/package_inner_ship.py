def fill_outbound_no(ctx):
    """填写出库单号。查询区展开后字段可能在视口外，按字段键定位。"""
    page = ctx.page
    field = page.locator("[data-query-field-key='outboundOrderNo'] textarea")
    field.first.wait_for(state="attached", timeout=15000)
    field.first.fill(ctx.vars["out_no"], force=True)


def check_row(ctx):
    """勾选目标行。表头复选框是粘性的，会挡住第一行，强制勾选。"""
    page = ctx.page
    box = page.locator("table tbody tr").filter(has_text=ctx.vars["out_no"]).locator("input.standard-checkbox").first
    box.check(force=True)


def open_delivery_menu(ctx):
    """先展开仓储菜单，再进入提货单管理。"""
    page = ctx.page
    mask = page.locator(".loading-mask")
    if mask.count():
        mask.first.wait_for(state="hidden", timeout=20000)
    page.get_by_role("button", name="仓储").click()
    item = page.get_by_text("提货单管理", exact=True)
    item.wait_for(state="visible", timeout=10000)
    item.click()
    page.get_by_role("button", name="生成提货单").wait_for(state="visible", timeout=20000)


def fill_delivery_outbound_no(ctx):
    """提货单列表按出库单号筛选。字段在折叠区时先展开。"""
    page = ctx.page
    field = page.locator("[data-query-field-key='outboundOrderNo'] textarea, [data-query-field-key='outboundOrderNo'] input").first
    if not field.is_visible():
        page.get_by_role("button", name="展开", exact=True).click()
        field.wait_for(state="visible", timeout=10000)
    field.fill(OUT_NO)


def open_shipped_tab(ctx):
    """切到已发货页签。"""
    page = ctx.page
    page.locator(".delivery-status-tab", has_text="已发货").click()
    _wait_list_idle(page)


def assert_shipped_row(ctx):
    """已发货列表能看到这张出库单。"""
    row = _delivery_row(ctx.page)
    text = row.inner_text()
    if "已发货" not in text and "SHIPPED" not in text:
        raise RuntimeError("已发货页签没有这张单的已发货状态：" + text[:300])


OUT_NO = "WOS26112601027"


def _wait_list_idle(page):
    mask = page.locator(".loading-mask")
    if mask.count():
        mask.first.wait_for(state="hidden", timeout=20000)


def _delivery_row(page):
    row = page.locator("table.delivery-order-table tbody tr").filter(has_text=OUT_NO).first
    row.wait_for(state="visible", timeout=15000)
    return row


def _toolbar_enabled(page, label):
    page.wait_for_function(
        """(name) => [...document.querySelectorAll('button')].some((item) => {
          if (!item.textContent || item.textContent.trim() !== name) return false;
          const visible = item.offsetParent !== null || item.getClientRects().length > 0;
          return visible && !item.disabled;
        })""",
        arg=label,
        timeout=15000,
    )


def check_delivery_row(ctx):
    """勾选目标提货单。表头是粘性的，强制点复选框。"""
    row = _delivery_row(ctx.page)
    row.locator("input.standard-checkbox").first.click(force=True)


def upload_delivery_attachment(ctx):
    """待上传单补一张附件，状态变为已上传。"""
    page = ctx.page
    row = _delivery_row(page)
    row.get_by_role("button", name="上传", exact=True).click()
    dialog = page.locator(".delivery-order-upload-dialog")
    dialog.wait_for(state="visible", timeout=10000)
    dialog.locator("input[type='file']").set_input_files(_png_path())
    dialog.get_by_role("button", name="确定", exact=True).click()
    page.get_by_text("附件上传成功", exact=False).last.wait_for(timeout=20000)
    _wait_list_idle(page)


def confirm_batch_ship(ctx):
    """勾选已上传单，确认转已发货，并等到进度结束。"""
    page = ctx.page
    check_delivery_row(ctx)
    _toolbar_enabled(page, "转已发货")
    page.get_by_role("button", name="转已发货", exact=True).click()
    dialog = page.locator(".user-task-progress-dialog")
    dialog.get_by_text("转已发货确认", exact=True).wait_for(state="visible", timeout=20000)
    confirm = dialog.locator("button.query-btn-primary", has_text="确定")
    confirm.wait_for(state="visible", timeout=10000)
    if confirm.is_disabled():
        raise RuntimeError("转已发货预览不允许确认：" + dialog.inner_text()[:500])
    confirm.click()
    close = dialog.get_by_role("button", name="关闭", exact=True)
    close.wait_for(timeout=90000)
    close.click()
    dialog.wait_for(state="hidden", timeout=10000)
    page.locator(".delivery-status-tab", has_text="已发货").click()
    _wait_list_idle(page)
    assert_shipped_row(ctx)


def _png_path():
    import base64
    import pathlib

    path = pathlib.Path(__file__).with_name("_delivery_upload.png")
    if not path.exists():
        path.write_bytes(base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        ))
    return str(path)

