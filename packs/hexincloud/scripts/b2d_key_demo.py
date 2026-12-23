"""B2D 补拣重检关键界面演示：在观看模式下用框高亮关键数据。

数据（2026-12-04 场景）：
  出库 WOS26120401005 / 包裹 BO20261204001015 / 加工单 JGN202612041004
  首检 QA261204001005（15 件，完成）、补拣重检 QA261204001006（待分配，6 件）
"""

QC2 = "QA261204001006"
QC2_ID = "916622496508334120"
QC1 = "QA261204001005"
OUT_NO = "WOS26120401005"
PKG_NO = "BO20261204001015"
PROC_NO = "JGN202612041004"


def _row(page, text):
    row = page.locator("table tbody tr").filter(has_text=text).first
    row.wait_for(state="visible", timeout=60000)
    return row


def _cell(row, text, exact=False):
    css = f"td:text-is('{text}')" if exact else None
    if css:
        return row.locator(css).first
    return row.locator("td").filter(has_text=text).first


def qa2_list(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/purchase/qc/packageQc")
    page.wait_for_load_state("domcontentloaded")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=60000)
    ctx.watch.pace("包裹质检列表")
    row = _row(page, QC2)
    ctx.watch.highlight(row, f"补拣完成后自动生成：{QC2}")
    ctx.watch.pace("补拣完成即自动建单，无需人工通知")
    ctx.watch.highlight(_cell(row, QC2), "质检单号")
    ctx.watch.pace("单号")
    ctx.watch.highlight(_cell(row, "加工前"), "检验类型：加工前")
    ctx.watch.pace("类型与首检一致")
    ctx.watch.highlight(_cell(row, "待分配"), "状态：待分配")
    ctx.watch.pace("直接进入待分配，等质检员")
    ctx.watch.highlight(_cell(row, "6", exact=True), "订单数量 = 本轮实拣 6 件")
    ctx.watch.pace("数量 = 本轮实际拣货数")
    ctx.watch.highlight(_cell(row, PKG_NO), f"来源包裹 {PKG_NO}")
    ctx.watch.pace("挂在本包裹/出库单上")
    return {}


def qa2_detail(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + f"/purchase/packageQcChild/detail?id={QC2_ID}&qcOrderNo={QC2}")
    page.wait_for_load_state("domcontentloaded")
    page.locator("body:has-text('质检部备注')").wait_for(state="visible", timeout=60000)
    page.locator(f"body:has-text('{QC2}')").wait_for(state="visible", timeout=60000)
    ctx.watch.pace("质检单详情")
    for text, label in (
        ("检验类型", "检验类型：加工前"),
        ("来源", "来源：订单"),
        ("包裹", f"来源包裹：{PKG_NO}"),
        ("订单数量", "订单数量：6（本轮实拣数）"),
    ):
        item = page.locator(f".el-form-item:has-text('{text}')").last
        ctx.watch.highlight(item, label)
        ctx.watch.pace(label)
    return {}


def outbound_qc_cell(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/outbound/outboundB2d")
    page.wait_for_load_state("domcontentloaded")
    page.locator(".picking-plan-status-tabs").wait_for(state="visible", timeout=60000)
    with page.expect_response(lambda r: "/wms/pickingPlan/list" in r.url, timeout=60000):
        page.locator(".picking-plan-status-tabs .delivery-status-tab").filter(has_text="核单装箱").first.click()
    row = _row(page, OUT_NO)
    ctx.watch.highlight(row, f"出库单 {OUT_NO}（核单装箱）")
    ctx.watch.pace("核单装箱列表")
    cell = row.locator("td").filter(has_text=QC2).first
    ctx.watch.highlight(cell, "质检列：首检已完成 + 补拣重检待分配")
    ctx.watch.pace(f"{QC1} 质检完成、{QC2} 待分配")
    return {}


def submit_block(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.wait_for_load_state("domcontentloaded")
    row = _row(page, PROC_NO)
    ctx.watch.highlight(row, f"加工单 {PROC_NO}（待加工）")
    ctx.watch.pace("质检未完成时提交加工")
    row.locator("input.standard-checkbox").first.check()
    page.wait_for_timeout(500)
    ctx.watch.click(page.get_by_role("button", name="提交加工", exact=True).first)
    modal = page.locator("section.standard-modal:visible").filter(has_text="提交加工").first
    modal.wait_for(state="visible", timeout=30000)
    ctx.watch.highlight(modal, "提交加工弹窗")
    ctx.watch.pace("按可提交数提交")
    with page.expect_response(lambda r: "/wms/processingOrder/submit" in r.url, timeout=60000) as info:
        ctx.watch.click(modal.get_by_role("button", name="确定", exact=True))
    payload = info.value.json()
    print("submit:", payload)
    result = page.locator("section.standard-modal:visible").filter(has_text="操作结果").first
    result.wait_for(state="visible", timeout=30000)
    ctx.watch.highlight(result, "操作结果：质检未完成，提交被拦")
    ctx.watch.pace("失败原因：加工前质检未完成")
    reason = result.locator("td").filter(has_text="质检未完成").first
    ctx.watch.highlight(reason, "「加工前质检未完成，请先完成加工前质检」")
    ctx.watch.pace("核单/提交加工都要求质检完成")
    return {}


def submit_release(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.wait_for_load_state("domcontentloaded")
    row = _row(page, PROC_NO)
    row.locator("input.standard-checkbox").first.check()
    page.wait_for_timeout(500)
    ctx.watch.click(page.get_by_role("button", name="提交加工", exact=True).first)
    modal = page.locator("section.standard-modal:visible").filter(has_text="提交加工").first
    modal.wait_for(state="visible", timeout=30000)
    ctx.watch.highlight(modal, "质检完成后再次提交加工")
    ctx.watch.pace("可提交数 = 拣货数 − 前检疵品数")
    select = modal.locator(".el-select").first
    ctx.watch.click(select)
    page.wait_for_timeout(500)
    option = page.locator(".el-select-dropdown__item:visible").filter(has_text="程序猿").first
    option.wait_for(state="visible", timeout=10000)
    ctx.watch.click(option)
    page.wait_for_timeout(300)
    with page.expect_response(lambda r: "/wms/processingOrder/submit" in r.url, timeout=60000) as info:
        ctx.watch.click(modal.get_by_role("button", name="确定", exact=True))
    payload = info.value.json()
    print("submit release:", payload)
    if payload.get("data", {}).get("failures"):
        raise RuntimeError(f"提交加工失败：{payload}")
    result = page.locator("section.standard-modal:visible").filter(has_text="操作结果").first
    result.wait_for(state="visible", timeout=30000)
    ctx.watch.highlight(result, "操作结果：提交成功")
    ctx.watch.pace("质检完成后门禁放行")
    return {}


def processing_row(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.wait_for_load_state("domcontentloaded")
    row = _row(page, PROC_NO)
    ctx.watch.highlight(row, f"加工单 {PROC_NO}：加工完成")
    ctx.watch.pace("质检放行后：提交加工 → 回货 15 → 加工完成")
    return {}


def shipped_row(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/outbound/outboundB2d")
    page.wait_for_load_state("domcontentloaded")
    page.locator(".picking-plan-status-tabs").wait_for(state="visible", timeout=60000)
    with page.expect_response(lambda r: "/wms/pickingPlan/list" in r.url, timeout=60000):
        page.locator(".picking-plan-status-tabs .delivery-status-tab").filter(has_text="待发货").first.click()
    row = _row(page, OUT_NO)
    ctx.watch.highlight(row, f"出库单 {OUT_NO} 已通过核单，进入待发货")
    ctx.watch.pace("核单放行")
    return {}
