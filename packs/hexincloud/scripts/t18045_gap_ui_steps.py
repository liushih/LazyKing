"""T-18045 UI 漏测项补测步骤（Playwright）。"""

from __future__ import annotations

from pathlib import Path

LIST_TABLE = "#processing-statement-table"
ROW_ACTION_ROOT = "#erp-row-action-menu-root"
MSG_BOX = ".el-message-box:visible"


def info(ctx, msg):
    print(f"[UI-INFO] {msg}", flush=True)
    try:
        ctx.logger.info(msg)
    except Exception:
        pass


def row(page, no: str):
    return page.locator(f"{LIST_TABLE} table tbody tr").filter(has_text=no).first


def wait_list_loaded(page):
    page.locator(f"{LIST_TABLE} table tbody tr").first.wait_for(state="visible", timeout=30000)


def confirm_message_box(page, text_contains: str | None = None):
    box = page.locator(MSG_BOX).last
    box.wait_for(state="visible", timeout=15000)
    if text_contains:
        content = box.inner_text()
        assert text_contains in content, f"确认框文案不含「{text_contains}」: {content}"
    box.locator(".el-message-box__btns .el-button--primary").click()


def click_toolbar(page, text: str):
    page.locator(f"{LIST_TABLE} .toolbar-action-btn").filter(has_text=text).first.click()


def open_row_menu_action(page, no: str, action: str):
    r = row(page, no)
    r.wait_for(state="visible", timeout=30000)
    r.get_by_role("button", name="更多", exact=True).click()
    page.locator(f"{ROW_ACTION_ROOT} button").filter(has_text=action).first.wait_for(
        state="visible", timeout=10000)
    page.locator(f"{ROW_ACTION_ROOT} button").filter(has_text=action).first.click()


def run_filter_status(ctx):
    page = ctx.page
    wait_list_loaded(page)
    field = page.locator(".filter-field").filter(has_text="对账状态").first
    field.locator(".el-select").click()
    option = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(
        has_text="已关账").first
    option.wait_for(state="visible", timeout=10000)
    option.click()
    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    page.locator(".query-chip").filter(has_text="对账状态：已关账").wait_for(
        state="visible", timeout=15000)
    page.wait_for_timeout(300)
    rows = page.locator(f"{LIST_TABLE} table tbody tr")
    count = rows.count()
    assert count >= 1, f"按已关账筛选无数据: {count}"
    for i in range(count):
        text = rows.nth(i).inner_text()
        assert "已关账" in text, f"筛选已关账返回非已关账行: {text[:200]}"
    info(ctx, f"UI 状态筛选已关账返回 {count} 行，均为已关账")
    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        page.get_by_role("button", name="重置", exact=True).last.click()
    page.locator(".query-chip").filter(has_text="对账状态：已关账").wait_for(
        state="detached", timeout=15000)
    wait_list_loaded(page)
    return {}


def run_batch_confirm_submit(ctx):
    page = ctx.page
    no_a, no_b = "CPS26122101020", "CPS26122101021"
    for no in (no_a, no_b):
        r = row(page, no)
        r.wait_for(state="visible", timeout=30000)
        cb = r.locator("input.standard-checkbox")
        if not cb.is_checked():
            cb.click()
        assert cb.is_checked(), f"勾选失败: {no}"
    click_toolbar(page, "确认对账")
    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        confirm_message_box(page, "确定对勾选的 2 张对账单执行「确认对账」")
    for no in (no_a, no_b):
        row(page, no).get_by_text("已对账", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "批量勾选确认对账 UI 成功")
    # 提交关账
    for no in (no_a, no_b):
        r = row(page, no)
        cb = r.locator("input.standard-checkbox")
        cb.wait_for(state="visible", timeout=15000)
        if not cb.is_checked():
            cb.click()
    click_toolbar(page, "提交关账")
    dlg = page.locator(".statement-close-approve-modal")
    dlg.wait_for(state="visible", timeout=15000)
    text = dlg.inner_text()
    assert no_a in text and no_b in text and "2" in text, text
    with page.expect_response(lambda r: "/oms/processingStatement/submit" in r.url and r.status == 200):
        dlg.locator(".query-btn-primary").click()
        confirm_message_box(page, "确定对勾选的 2 张对账单执行「提交关账」")
    dlg.wait_for(state="hidden", timeout=15000)
    for no in (no_a, no_b):
        row(page, no).get_by_text("关账审批中", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "批量勾选提交关账 UI 成功")
    return {}


def run_reject_resubmit_approve(ctx):
    page = ctx.page
    no = "CPS26122101020"
    # 驳回
    open_row_menu_action(page, no, "审核")
    dlg = page.locator(".statement-close-approve-modal")
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator("textarea").fill("UI补测驳回")
    with page.expect_response(lambda r: "/oms/processingStatement/close/approve" in r.url and r.status == 200):
        dlg.locator(".query-btn-danger").click()
        confirm_message_box(page, "确定驳回")
    dlg.wait_for(state="hidden", timeout=15000)
    row(page, no).get_by_text("关账审批驳回", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "UI 行内审核驳回成功")
    # 重新提交
    open_row_menu_action(page, no, "重新提交")
    dlg = page.locator(".statement-close-approve-modal")
    dlg.wait_for(state="visible", timeout=15000)
    with page.expect_response(lambda r: "/oms/processingStatement/resubmit" in r.url and r.status == 200):
        dlg.locator(".query-btn-primary").click()
        confirm_message_box(page, "重新提交关账")
    dlg.wait_for(state="hidden", timeout=15000)
    row(page, no).get_by_text("关账审批中", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "UI 行内重新提交关账成功")
    # 审核通过（C2）
    open_row_menu_action(page, no, "审核")
    dlg = page.locator(".statement-close-approve-modal")
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator("textarea").fill("UI补测通过")
    with page.expect_response(lambda r: "/oms/processingStatement/close/approve" in r.url and r.status == 200):
        dlg.locator(".query-btn-primary").click()
        confirm_message_box(page, "确定通过")
    dlg.wait_for(state="hidden", timeout=15000)
    row(page, no).get_by_text("已关账", exact=True).wait_for(state="visible", timeout=30000)
    # 审核通过另一张 F（清理审批中）
    no2 = "CPS26122101021"
    open_row_menu_action(page, no2, "审核")
    dlg = page.locator(".statement-close-approve-modal")
    dlg.wait_for(state="visible", timeout=15000)
    with page.expect_response(lambda r: "/oms/processingStatement/close/approve" in r.url and r.status == 200):
        dlg.locator(".query-btn-primary").click()
        confirm_message_box(page, "确定通过")
    dlg.wait_for(state="hidden", timeout=15000)
    row(page, no2).get_by_text("已关账", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "UI 行内审核通过成功（2 张已关账）")
    return {}


def run_detail_actions(ctx):
    page = ctx.page
    no = "CPS26122101009"
    r = row(page, no)
    r.wait_for(state="visible", timeout=30000)
    r.locator(".erp-doc-no__link").click()
    page.get_by_text("返回对账单列表").wait_for(state="visible", timeout=30000)
    page.locator(".detail-table-wrap table thead th").first.wait_for(state="visible", timeout=30000)
    headers = [h.strip() for h in page.locator(".detail-table-wrap table thead th").all_inner_texts()]
    info(ctx, f"详情明细表头: {headers}")
    if "加工计划号" not in headers or "入库单号" not in headers:
        raise AssertionError(f"详情表头缺少计划号/入库单号: {headers}")
    info(ctx, f"详情表头是否包含工厂货号 artno: {'工厂货号' in headers}")
    # 详情页提交关账
    header = page.locator(".erp-detail-header")
    header.get_by_role("button", name="提交关账", exact=True).click()
    dlg = page.locator(".statement-close-approve-modal")
    dlg.wait_for(state="visible", timeout=15000)
    assert no in dlg.inner_text()
    with page.expect_response(lambda r: "/oms/processingStatement/submit" in r.url and r.status == 200):
        dlg.locator(".query-btn-primary").click()
        confirm_message_box(page, "提交关账")
    dlg.wait_for(state="hidden", timeout=15000)
    header.get_by_text("关账审批中", exact=True).wait_for(state="visible", timeout=30000)
    # 详情页审核通过
    header.get_by_role("button", name="审核", exact=True).click()
    dlg = page.locator(".statement-close-approve-modal")
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator("textarea").fill("UI详情审批通过")
    with page.expect_response(lambda r: "/oms/processingStatement/close/approve" in r.url and r.status == 200):
        dlg.locator(".query-btn-primary").click()
        confirm_message_box(page, "确定通过")
    dlg.wait_for(state="hidden", timeout=15000)
    header.get_by_text("已关账", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "详情页提交关账/审核通过 UI 成功")
    # 详情操作日志
    with page.expect_response(lambda r: "/log/operlog/treeByBizKey" in r.url and r.status == 200):
        header.get_by_role("button", name="操作日志", exact=True).click()
    drawer = page.locator(".biz-key-oper-log-drawer.open")
    drawer.wait_for(state="visible", timeout=15000)
    dtext = drawer.inner_text()
    assert "提交关账" in dtext and "关账审批通过" in dtext, dtext[:400]
    drawer.locator(".el-drawer__close-btn").click()
    drawer.wait_for(state="hidden", timeout=15000)
    info(ctx, "详情页操作日志抽屉成功")
    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        header.get_by_role("button", name="返回对账单列表", exact=True).click()
    wait_list_loaded(page)
    return {}


def run_detail_log_only(ctx):
    page = ctx.page
    no = "CPS26122101009"
    r = row(page, no)
    r.wait_for(state="visible", timeout=30000)
    r.locator(".erp-doc-no__link").click()
    page.get_by_text("返回对账单列表").wait_for(state="visible", timeout=30000)
    header = page.locator(".erp-detail-header")
    header.get_by_text("已关账", exact=True).wait_for(state="visible", timeout=30000)
    with page.expect_response(lambda r: "/log/operlog/treeByBizKey" in r.url and r.status == 200):
        header.get_by_role("button", name="操作日志", exact=True).click()
    drawer = page.locator(".biz-key-oper-log-drawer.open")
    drawer.wait_for(state="visible", timeout=15000)
    dtext = drawer.inner_text()
    assert "提交关账" in dtext and "关账审批通过" in dtext, dtext[:600]
    info(ctx, "详情页操作日志抽屉成功（含提交关账/关账审批通过）")
    drawer.locator(".el-drawer__close-btn").click()
    drawer.wait_for(state="hidden", timeout=15000)
    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        header.get_by_role("button", name="返回对账单列表", exact=True).click()
    wait_list_loaded(page)
    return {}


def run_void_ui(ctx):
    page = ctx.page
    # 行内作废
    no = "CPS26122101022"
    open_row_menu_action(page, no, "作废")
    with page.expect_response(lambda r: "/oms/processingStatement/void" in r.url and r.status == 200):
        confirm_message_box(page, "执行「作废」")
    row(page, no).get_by_text("已作废", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "UI 行内作废成功")
    # 工具栏批量作废
    batch_nos = ("CPS26122101007", "CPS26122101011")
    for n in batch_nos:
        r = row(page, n)
        r.wait_for(state="visible", timeout=30000)
        cb = r.locator("input.standard-checkbox")
        if not cb.is_checked():
            cb.click()
    click_toolbar(page, "作废")
    with page.expect_response(lambda r: "/oms/processingStatement/void" in r.url and r.status == 200):
        confirm_message_box(page, "确定对勾选的 2 张对账单执行「作废」")
    for n in batch_nos:
        row(page, n).get_by_text("已作废", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "UI 工具栏批量作废成功（2 张）")
    return {}


def run_invoice_date_popper_check(ctx):
    page = ctx.page
    no = "CPS26122101004"
    open_row_menu_action(page, no, "维护发票")
    dlg = page.locator(".statement-invoice-modal")
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator("table.statement-invoice-table tbody tr").first.wait_for(
        state="visible", timeout=15000)
    dlg.locator("table.statement-invoice-table tbody tr").first.get_by_role(
        "button", name="编辑", exact=True).click()
    edit = page.locator(".statement-invoice-edit-modal")
    edit.wait_for(state="visible", timeout=15000)
    date_input = edit.locator(".el-date-editor input").first
    date_input.click()
    panel = page.locator(".el-picker-panel:visible").last
    panel.wait_for(state="visible", timeout=10000)
    info(ctx, f"发票编辑日期面板文本: {panel.inner_text()[:200]}")
    cell = panel.locator("td.available").first
    if cell.count() == 0:
        cell = panel.locator("td").first
    try:
        cell.click(timeout=3000)
        info(ctx, "发票编辑日期面板普通点击成功")
    except Exception as ex:
        info(ctx, f"发票编辑日期面板普通点击被遮挡: {str(ex).splitlines()[0]}")
    # 关闭面板与弹窗（不保存）
    page.keyboard.press("Escape")
    edit.locator(".standard-modal-footer button").filter(has_text="取消").click()
    edit.wait_for(state="hidden", timeout=15000)
    dlg.locator(".standard-modal-footer button").filter(has_text="关闭").click()
    dlg.wait_for(state="hidden", timeout=15000)
    return {}


def run_invoice_dialog(ctx):
    page = ctx.page
    no = "CPS26122101014"
    invoice_file = Path(ctx.project_dir) / "scripts" / "t18045_gap_ui_invoice.png"
    open_row_menu_action(page, no, "维护发票")
    dlg = page.locator(".statement-invoice-modal")
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator(".statement-invoice-table").wait_for(state="visible", timeout=15000)
    # 上传
    dlg.locator("input[type=file]").set_input_files(str(invoice_file))
    with page.expect_response(lambda r: "/oms/processingStatement/invoice/upload" in r.url and r.status == 200):
        dlg.locator(".statement-invoice-upload-actions .query-btn-primary").click()
    dlg.locator("table tbody tr").filter(has_text="t18045_gap_ui_invoice.png").first.wait_for(
        state="visible", timeout=30000)
    info(ctx, "UI 发票上传成功（识别异常）")
    # 展开明细
    inv_row = dlg.locator("table.statement-invoice-table tbody tr").filter(
        has_text="t18045_gap_ui_invoice.png").first
    with page.expect_response(lambda r: "/oms/processingStatement/invoice/details" in r.url and r.status == 200):
        inv_row.locator(".invoice-expand-btn").click()
    dlg.locator(".invoice-item-row").first.wait_for(state="visible", timeout=15000)
    assert "暂无发票明细" in dlg.inner_text()
    info(ctx, "UI 发票明细展开成功")
    # 编辑
    inv_row.get_by_role("button", name="编辑", exact=True).click()
    edit = page.locator(".statement-invoice-edit-modal")
    edit.wait_for(state="visible", timeout=15000)
    inv_no = "UIGAP26122101"
    edit.get_by_placeholder("请输入发票号码").fill(inv_no)
    edit.get_by_placeholder("请输入含税总额").fill("88.00")
    with page.expect_response(lambda r: "/oms/processingStatement/invoice/update" in r.url and r.status == 200):
        edit.locator(".query-btn-primary").click()
    edit.wait_for(state="hidden", timeout=15000)
    inv_row = dlg.locator("table.statement-invoice-table tbody tr").filter(has_text=inv_no).first
    inv_row.wait_for(state="visible", timeout=15000)
    assert "88.00" in inv_row.inner_text(), inv_row.inner_text()
    info(ctx, "UI 发票编辑保存成功")
    # 删除
    with page.expect_response(lambda r: "/oms/processingStatement/invoice/delete" in r.url and r.status == 200):
        inv_row.get_by_role("button", name="删除", exact=True).click()
        confirm_message_box(page, "确定删除发票")
    dlg.get_by_text("暂无关联发票", exact=True).wait_for(state="visible", timeout=15000)
    info(ctx, "UI 发票删除成功")
    dlg.locator(".standard-modal-footer button").filter(has_text="关闭").click()
    dlg.wait_for(state="hidden", timeout=15000)
    return {}


def run_attachment_dialog(ctx):
    page = ctx.page
    no = "CPS26122101013"
    annex_file = Path(ctx.project_dir) / "scripts" / "t18045_gap_ui_annex.txt"
    open_row_menu_action(page, no, "维护附件")
    dlg = page.locator(".statement-attachment-modal")
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator(".statement-attachment-table").wait_for(state="visible", timeout=15000)
    dlg.locator("input[type=file]").set_input_files(str(annex_file))
    with page.expect_response(lambda r: "/oms/processingStatement/attachment/bind" in r.url and r.status == 200):
        dlg.locator(".standard-modal-footer .query-btn-primary").click()
    dlg.locator("table tbody tr").filter(has_text="t18045_gap_ui_annex.txt").first.wait_for(
        state="visible", timeout=30000)
    info(ctx, "UI 附件上传并绑定成功")
    with page.expect_response(lambda r: "/oms/processingStatement/attachment/unbind" in r.url and r.status == 200):
        dlg.locator("table tbody tr").filter(has_text="t18045_gap_ui_annex.txt").first.get_by_role(
            "button", name="解绑", exact=True).click()
        confirm_message_box(page, "确定解绑附件")
    dlg.get_by_text("暂无附件", exact=True).wait_for(state="visible", timeout=15000)
    info(ctx, "UI 附件解绑成功")
    dlg.locator(".standard-modal-footer button").filter(has_text="关闭").click()
    dlg.wait_for(state="hidden", timeout=15000)
    return {}


def run_import_dialog(ctx):
    page = ctx.page
    xlsx = Path(ctx.project_dir) / "scripts" / "t18045_gap_ui_import.xlsx"
    click_toolbar(page, "导入")
    dlg = page.locator(".statement-import-modal")
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator(".statement-import-upload").wait_for(state="visible", timeout=15000)
    # 结算月份 yyyy-MM 使用日期组件输入，先探查 DOM 再选择/填写
    month_input = dlg.locator(".statement-import-grid .el-date-editor input").first
    month_input.scroll_into_view_if_needed()
    month_input.click()
    panel = page.locator(".el-picker-panel:visible").last
    panel.wait_for(state="visible", timeout=10000)
    info(ctx, f"月份选择面板文本: {panel.inner_text()[:300]}")
    # 尝试直接点击 2026 年 8 月（面板当前 2026 年；面板层级可能被弹窗遮罩拦截，用 dispatch_event）
    cell = panel.locator("td[aria-label='8 月']").first
    if cell.count() == 0:
        cell = panel.locator("td").filter(has_text="八月").first
    cell.wait_for(state="visible", timeout=10000)
    cell.dispatch_event("click")
    page.wait_for_timeout(300)
    month_val = month_input.input_value()
    info(ctx, f"导入弹窗结算月份值: {month_val!r}")
    if month_val != "2026-08":
        raise AssertionError(f"月份选择未生效: {month_val!r}")
    # 费用主体
    company_field = dlg.locator(".modal-field").filter(has_text="费用主体").first
    company_field.locator(".el-select").click()
    opt = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(
        has_text="厦门和新国际贸易有限公司").first
    opt.wait_for(state="visible", timeout=10000)
    info(ctx, "尝试普通点击费用主体下拉项（预期被弹窗宿主遮挡，如失败则为 UI 层级缺陷）")
    try:
        opt.click(timeout=3000)
        info(ctx, "费用主体下拉项普通点击成功")
    except Exception as ex:
        info(ctx, f"费用主体下拉项普通点击被遮挡: {str(ex).splitlines()[0]}")
        opt.dispatch_event("click")
    page.wait_for_timeout(200)
    # 文件
    dlg.locator("input[type=file]").set_input_files(str(xlsx))
    with page.expect_response(lambda r: "/oms/processingStatement/import" in r.url and r.status == 200):
        dlg.locator(".standard-modal-footer .query-btn-primary").click()
    dlg.locator(".statement-import-result").wait_for(state="visible", timeout=30000)
    result_text = dlg.locator(".statement-import-result").inner_text()
    info(ctx, f"导入结果: {result_text}")
    assert "成功" in result_text or "对账单号" in result_text, result_text
    dlg.locator(".standard-modal-footer .query-btn-primary").click()
    dlg.wait_for(state="hidden", timeout=15000)
    return {}
