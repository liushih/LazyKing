"""调试用：从 C 已驳回状态继续验证剩余演示步骤。"""
from __future__ import annotations
import sys
from pathlib import Path
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import t18045_demo_steps as d


def resume_workflow(ctx):
    page = ctx.page
    st = d.load_state()
    A, C, D, E, F, G = st["A"], st["C"], st["D"], st["E"], st["F"], st["G"]
    d.wait_list_loaded(page)
    d.pace(ctx, "工具栏「重新提交」：C 驳回后重新提交关账")
    d.search_by_keyword(ctx, f"{C['statementNo']},{D['statementNo']}")
    d.select_only(ctx, page, [C["statementNo"]])
    d.click_toolbar(ctx, "重新提交")
    dlg = page.locator(".statement-close-approve-modal")
    dlg.wait_for(state="visible", timeout=15000)
    with page.expect_response(lambda r: "/processingStatement/resubmit" in r.url and r.status == 200):
        ctx.watch.click(dlg.locator(".query-btn-primary"))
        d.confirm_box(ctx, "重新提交关账")
    dlg.wait_for(state="hidden", timeout=15000)
    d.row(page, C["statementNo"]).get_by_text("关账审批中", exact=True).wait_for(state="visible", timeout=30000)

    d.pace(ctx, "审核通过 C")
    d.open_row_action(ctx, C["statementNo"], "审核")
    dlg.wait_for(state="visible", timeout=15000)
    ctx.watch.fill(dlg.locator("textarea"), "演示通过")
    with page.expect_response(lambda r: "/close/approve" in r.url and r.status == 200):
        ctx.watch.click(dlg.locator(".query-btn-primary"))
        d.confirm_box(ctx, "确定通过")
    dlg.wait_for(state="hidden", timeout=15000)
    d.row(page, C["statementNo"]).get_by_text("已关账", exact=True).wait_for(state="visible", timeout=30000)

    d.pace(ctx, "审核通过 D")
    d.open_row_action(ctx, D["statementNo"], "审核")
    dlg.wait_for(state="visible", timeout=15000)
    with page.expect_response(lambda r: "/close/approve" in r.url and r.status == 200):
        ctx.watch.click(dlg.locator(".query-btn-primary"))
        d.confirm_box(ctx, "确定通过")
    dlg.wait_for(state="hidden", timeout=15000)
    d.row(page, D["statementNo"]).get_by_text("已关账", exact=True).wait_for(state="visible", timeout=30000)

    d.pace(ctx, "按对账状态筛选：已关账（A/C/D）")
    d.click_reset(ctx)
    field = page.locator(".filter-field").filter(has_text="对账状态").first
    ctx.watch.click(field.locator(".el-select"))
    option = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(has_text="已关账").first
    option.wait_for(state="visible", timeout=10000)
    ctx.watch.click(option)
    d.click_search(ctx)
    page.locator(".query-chip").filter(has_text="对账状态：已关账").wait_for(state="visible", timeout=15000)
    rows = page.locator(f"{d.LIST_TABLE} table tbody tr")
    assert rows.count() >= 1, "已关账筛选无数据"
    texts = [rows.nth(i).inner_text() for i in range(rows.count())]
    assert all("已关账" in t for t in texts), texts[:3]
    assert all(any(no in t for t in texts) for no in (A["statementNo"], C["statementNo"], D["statementNo"])), texts
    d.click_reset(ctx)
    d.wait_list_loaded(page)

    d.pace(ctx, "行内作废 E；批量勾选作废 F、G")
    d.search_by_keyword(ctx, f"{E['statementNo']},{F['statementNo']},{G['statementNo']}")
    assert page.locator(f"{d.LIST_TABLE} table tbody tr").count() == 3
    d.open_row_action(ctx, E["statementNo"], "作废")
    with page.expect_response(lambda r: "/processingStatement/void" in r.url and r.status == 200):
        d.confirm_box(ctx, "执行「作废」")
    d.row(page, E["statementNo"]).get_by_text("已作废", exact=True).wait_for(state="visible", timeout=30000)
    d.select_only(ctx, page, [F["statementNo"], G["statementNo"]])
    d.click_toolbar(ctx, "作废")
    with page.expect_response(lambda r: "/processingStatement/void" in r.url and r.status == 200):
        d.confirm_box(ctx, "确定对勾选的 2 张对账单执行「作废」")
    for no in (F["statementNo"], G["statementNo"]):
        d.row(page, no).get_by_text("已作废", exact=True).wait_for(state="visible", timeout=30000)

    d.pace(ctx, "工具栏「日志」：查看 A 的操作日志")
    d.search_by_keyword(ctx, A["statementNo"])
    d.row(page, A["statementNo"]).wait_for(state="visible", timeout=30000)
    d.select_only(ctx, page, [A["statementNo"]])
    with page.expect_response(lambda r: "/log/operlog/treeByBizKey" in r.url and r.status == 200):
        d.click_toolbar(ctx, "日志")
    drawer = page.locator(".biz-key-oper-log-drawer.open")
    drawer.wait_for(state="visible", timeout=15000)
    dtext = drawer.inner_text()
    for kw in ("确认对账", "提交关账", "关账审批通过"):
        assert kw in dtext, f"工具栏日志缺少 {kw}: {dtext[:500]}"
    ctx.watch.click(drawer.locator(".el-drawer__close-btn"))
    drawer.wait_for(state="hidden", timeout=15000)
    d.click_reset(ctx)
    return {}
