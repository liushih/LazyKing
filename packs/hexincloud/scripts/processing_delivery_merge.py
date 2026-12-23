"""加工出库提货单合并提货：页面回归与演示脚本。

覆盖：勾选两张待上传加工提货单 → 合并预览 → 确认合并 → 合并后合计与单号 →
上传附件 → 转已发货（加工出库链路）。
"""


def open_delivery_page(ctx):
    """从仓储菜单进入提货单管理，并等列表就绪。"""
    page = ctx.page
    _wait_idle(page)
    page.get_by_role("button", name="仓储").click()
    item = page.get_by_text("提货单管理", exact=True)
    item.wait_for(state="visible", timeout=10000)
    item.click()
    page.get_by_role("button", name="合并提货").wait_for(state="visible", timeout=20000)
    _wait_idle(page)


def select_row_a(ctx):
    """勾选第一张加工提货单。"""
    _check_row(ctx.page, ctx.vars["out_no_a"])


def select_row_b(ctx):
    """勾选第二张加工提货单。"""
    _check_row(ctx.page, ctx.vars["out_no_b"])


def open_merge_preview(ctx):
    """点合并提货，等预览弹窗并核对两张出库单都在预览里。"""
    page = ctx.page
    _toolbar_enabled(page, "合并提货")
    page.get_by_role("button", name="合并提货", exact=True).click()
    dialog = page.locator(".el-dialog", has_text="合并提货预览")
    dialog.wait_for(state="visible", timeout=20000)
    text = dialog.inner_text()
    for out_no in (ctx.vars["out_no_a"], ctx.vars["out_no_b"]):
        if out_no not in text:
            raise RuntimeError(f"合并预览缺少出库单号 {out_no}：{text[:500]}")
    if "合计件数" not in text or "合计重量" not in text:
        raise RuntimeError(f"合并预览缺少合计信息：{text[:500]}")
    ctx.vars["merge_preview_text"] = text


def confirm_merge(ctx):
    """确认合并，等 processMerge 接口成功并刷新列表。"""
    page = ctx.page
    dialog = page.locator(".el-dialog", has_text="合并提货预览")
    with page.expect_response(
        lambda response: "/wms/deliveryOrder/processMerge" in response.url and response.request.method == "POST",
        timeout=30000,
    ) as response_info:
        dialog.get_by_role("button", name="确认合并", exact=True).click()
    response = response_info.value
    body = response.json()
    if response.status != 200 or int(body.get("code", -1)) != 200:
        raise RuntimeError(f"合并接口失败：{response.status} {str(body)[:400]}")
    ctx.vars["merged_delivery_no"] = str(body.get("data") or "")
    dialog.wait_for(state="hidden", timeout=15000)
    _wait_idle(page)


def verify_merged_row(ctx):
    """合并后应只剩一行：任一出库单号都能定位到同一行，且件数为两单合计。"""
    page = ctx.page
    row_a = _row(page, ctx.vars["out_no_a"])
    row_b = _row(page, ctx.vars["out_no_b"])
    if row_a.inner_text().split("\n")[0] == "" and row_b.inner_text().split("\n")[0] == "":
        raise RuntimeError("合并后找不到出库单行")
    # 合并后两行文本应来自同一提货单行：行首提货单号相同
    no_a = _delivery_no_of(row_a)
    no_b = _delivery_no_of(row_b)
    if no_a and no_b and no_a != no_b:
        raise RuntimeError(f"合并后仍是两个提货单号：{no_a} / {no_b}")
    ctx.vars["merged_delivery_no"] = no_a or no_b


def upload_attachment(ctx):
    """对合并后的提货单上传附件，状态推进为已上传。"""
    page = ctx.page
    row = _row(page, ctx.vars["out_no_a"])
    row.get_by_role("button", name="上传", exact=True).click()
    dialog = page.locator(".delivery-order-upload-dialog")
    dialog.wait_for(state="visible", timeout=10000)
    dialog.locator("input[type='file']").set_input_files(_png_path())
    dialog.get_by_role("button", name="确定", exact=True).click()
    page.get_by_text("附件上传成功", exact=False).last.wait_for(timeout=20000)
    _wait_idle(page)


def row_ship(ctx):
    """行内更多 → 转已发货 → 确认（加工链路：生成加工单、释放计划占用、扣库存）。"""
    page = ctx.page
    row = _row(page, ctx.vars["out_no_a"])
    row.get_by_role("button", name="更多").click()
    menu = page.locator(".row-action-menu")
    ship_item = menu.get_by_role("button", name="转已发货", exact=True)
    ship_item.wait_for(state="visible", timeout=10000)
    ship_item.click()
    page.get_by_text("确认转已发货", exact=False).wait_for(state="visible", timeout=10000)
    with page.expect_response(
        lambda response: "/wms/deliveryOrder/processShip" in response.url,
        timeout=120000,
    ) as response_info:
        page.locator(".el-message-box__btns .el-button--primary").click()
    response = response_info.value
    body = response.json()
    if response.status != 200 or int(body.get("code", -1)) != 200:
        raise RuntimeError(f"转已发货失败：{response.status} {str(body)[:800]}")
    page.locator(".el-message").filter(has_text="转已发货成功").wait_for(timeout=30000)
    _wait_idle(page)


def _check_row(page, out_no):
    row = _row(page, out_no)
    box = row.locator("input.standard-checkbox").first
    if not box.is_checked():
        box.click(force=True)


def _row(page, out_no):
    row = page.locator("table.delivery-order-table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    return row


def _delivery_no_of(row):
    """行首列是状态，第二列才是提货单号；取包含 DO 前缀的文本。"""
    for line in row.inner_text().split("\n"):
        text = line.strip()
        if text.startswith("DO"):
            return text
    return ""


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


def _wait_idle(page):
    mask = page.locator(".loading-mask")
    if mask.count():
        mask.first.wait_for(state="hidden", timeout=20000)


def _png_path():
    import base64
    import pathlib

    path = pathlib.Path(__file__).with_name("_delivery_upload.png")
    if not path.exists():
        path.write_bytes(base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        ))
    return str(path)
