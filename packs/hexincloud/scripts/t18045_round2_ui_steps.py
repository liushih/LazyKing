"""T-18045 第二轮 UI 复测步骤（新鲜数据 + 新增模板/导入记录/批量上传/导出入口）。"""

from __future__ import annotations

import json
import re
import sys
import time
import traceback
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _project_paths import workspace_scripts_dir  # noqa: E402

import t18045_gap_ui_steps as g  # noqa: E402

STATE_FILE = workspace_scripts_dir() / "t18045_round2_ui_state.json"
FILES_DIR = workspace_scripts_dir() / "t18045_round2_ui_files"
LIST_TABLE = g.LIST_TABLE
MSG_BOX = g.MSG_BOX


def info(ctx, msg):
    g.info(ctx, msg)


def load_state() -> dict:
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def wait_list_loaded(page):
    g.wait_list_loaded(page)


def click_search(page):
    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    page.wait_for_timeout(300)


def click_reset(page):
    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        page.get_by_role("button", name="重置", exact=True).last.click()
    page.wait_for_timeout(300)


def set_keyword_type(page, label: str):
    sel = page.locator(".filter-keyword-type").first
    sel.click()
    opt = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(has_text=label).first
    opt.wait_for(state="visible", timeout=10000)
    opt.click()
    page.wait_for_timeout(200)


def fill_keyword(page, value: str):
    inp = page.locator(".filter-keyword-input-wrap input.filter-control").first
    inp.wait_for(state="visible", timeout=10000)
    inp.fill(value)
    return inp


def search_by_keyword(page, value: str):
    click_reset(page)
    set_keyword_type(page, "对账单号")
    fill_keyword(page, value)
    click_search(page)


def prepare_state(ctx):
    """创建本轮 UI 专用对账单/文件与一条失败导入记录。"""
    import t18045_retest as rt
    import t18045_round2_new_features as nf

    FILES_DIR.mkdir(parents=True, exist_ok=True)
    for old in FILES_DIR.glob("*"):
        if old.is_file():
            old.unlink()
    c = rt.client()
    nf.REPORT.clear()
    cands = nf.find_candidates(9)
    month = "2027-05"

    def create_bill(key: str, spec: list[tuple[dict, str, str]]):
        rows = [rt.excel_row(nf.INVOICE_COMPANY, cand, excl, incl) for cand, excl, incl in spec]
        res = rt.import_excel(c, month, nf.COMPANY_ID, nf.COMPANY_NAME, "ADD", rows, f"ui_{key}.xlsx")
        data = rt.need(res, f"{key} 导入")
        assert data.get("successCount") == len(rows), data
        nos = data.get("billNos") or []
        assert len(nos) == 1, nos
        bill = rt.find_bill(c, nos[0])
        return {
            "id": bill["id"],
            "statementNo": bill["statementNo"],
            "month": month,
            "candidates": [
                {"in_no": cand["in_no"], "orig_sku": cand["orig_sku"], "num": cand["num"]}
                for cand, _excl, _incl in spec
            ],
        }

    A = create_bill("A", [(cands[0], "10.00", "11.30")])
    B = create_bill("B", [(cands[1], "20.00", "22.60"), (cands[2], "30.00", "33.90")])
    C = create_bill("C", [(cands[3], "5.00", "5.65")])
    D = create_bill("D", [(cands[4], "1.00", "1.13")])
    E = create_bill("E", [(cands[5], "2.00", "2.26")])
    F = create_bill("F", [(cands[6], "3.00", "3.39")])
    G = create_bill("G", [(cands[7], "4.00", "4.52")])
    import_cand = cands[8]

    # 各类 UI 上传文件：附件弹窗/发票弹窗/批量上传文件（批量文件名需以对账单号-开头）
    (FILES_DIR / "ui_dialog_annex.txt").write_text("UI dialog annex", encoding="utf-8")
    (FILES_DIR / "ui_dialog_inv.png").write_bytes(rt.PNG_BYTES)
    (FILES_DIR / f"{B['statementNo']}-batch_annex.txt").write_text("UI batch annex 1", encoding="utf-8")
    (FILES_DIR / f"{B['statementNo']}-batch_annex2.txt").write_text("UI batch annex 2", encoding="utf-8")
    (FILES_DIR / f"{B['statementNo']}-batch_inv.png").write_bytes(rt.PNG_BYTES)
    (FILES_DIR / "UNKNOWN999-batch_bad.txt").write_text("bad prefix", encoding="utf-8")

    # 导入弹窗用 xlsx（结算月份取当前 2026-12）
    import_rows = [rt.excel_row(nf.INVOICE_COMPANY, import_cand, "7.00", "7.91")]
    import_xlsx = FILES_DIR / "ui_import.xlsx"
    import_xlsx.write_bytes(rt.xlsx_bytes(import_rows))

    # 失败导入记录（CSV 第 3 物理行负数金额），供导入记录抽屉查看失败明细
    bad_row = rt.excel_row(nf.INVOICE_COMPANY, import_cand, "-1.00", "-1.13")
    csv_content = "\ufeff" + ",".join(rt.HEADERS) + "\r\n\r\n" + ",".join(str(v) for v in bad_row) + "\r\n"
    res_bad = rt.multipart_post(c, "/oms/processingStatement/import", {
        "settlementMonth": month, "companyId": str(nf.COMPANY_ID),
        "companyName": nf.COMPANY_NAME, "importType": "ADD",
    }, [("file", ("ui_record_bad.csv", csv_content.encode("utf-8"), "text/csv"))])
    rt.need(res_bad, "创建失败导入记录")
    print("[UI-PREP] 失败导入返回:", str(res_bad.data)[:300], flush=True)

    state = {
        "ts": str(int(time.time())),
        "month": month,
        "filesDir": str(FILES_DIR),
        "A": A, "B": B, "C": C, "D": D, "E": E, "F": F, "G": G,
        "importCandidate": {
            "in_no": import_cand["in_no"], "orig_sku": import_cand["orig_sku"], "num": import_cand["num"],
            "month": "2026-12",
        },
    }
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"state": str(STATE_FILE)}


def run_list_search_sort(ctx):
    page = ctx.page
    st = load_state()
    A, B, C, D, E = st["A"], st["B"], st["C"], st["D"], st["E"]
    wait_list_loaded(page)

    # 对账单号模糊查询 + chip + 单行
    click_reset(page)
    fill_keyword(page, A["statementNo"])
    click_search(page)
    page.locator(".query-chip").filter(has_text=f"对账单号：{A['statementNo']}").wait_for(
        state="visible", timeout=15000)
    rows = page.locator(f"{LIST_TABLE} table tbody tr")
    assert rows.count() == 1 and A["statementNo"] in rows.first.inner_text(), \
        f"按单号搜索应命中 1 行: {rows.count()}"
    info(ctx, "UI 对账单号筛选命中唯一行")

    # 关键字类型切换为入库单号
    click_reset(page)
    set_keyword_type(page, "入库单号")
    in_no = A["candidates"][0]["in_no"]
    inp = fill_keyword(page, in_no)
    assert "入库单号" in (inp.get_attribute("placeholder") or ""), inp.get_attribute("placeholder")
    click_search(page)
    page.locator(".query-chip").filter(has_text=f"入库单号：{in_no}").wait_for(
        state="visible", timeout=15000)
    rows = page.locator(f"{LIST_TABLE} table tbody tr")
    assert rows.count() >= 1 and any(A["statementNo"] in rows.nth(i).inner_text() for i in range(rows.count())), \
        "入库单号筛选未命中 A"
    info(ctx, "UI 入库单号关键字筛选命中 A")

    # 逗号多值精确查询 + 金额排序
    click_reset(page)
    set_keyword_type(page, "对账单号")
    multi = ",".join([A["statementNo"], B["statementNo"], C["statementNo"], D["statementNo"], E["statementNo"]])
    fill_keyword(page, multi)
    click_search(page)
    page.locator(".query-chip").filter(has_text=f"对账单号：{multi}").wait_for(
        state="visible", timeout=15000)
    rows = page.locator(f"{LIST_TABLE} table tbody tr")
    assert rows.count() == 5, f"逗号多值筛选应返回 5 行: {rows.count()}"
    header = page.locator(f"{LIST_TABLE} table thead th").filter(has_text="对账结算金额(含税)").first
    header.wait_for(state="visible", timeout=10000)
    found_desc = False
    for _ in range(3):
        with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
            header.click()
        page.wait_for_timeout(350)
        first_text = page.locator(f"{LIST_TABLE} table tbody tr").first.inner_text()
        if B["statementNo"] in first_text:
            found_desc = True
            break
    assert found_desc, "UI 按含税金额排序后首行应为金额最大的 B"
    info(ctx, "UI 逗号多值搜索与含税金额排序成功")
    click_reset(page)
    wait_list_loaded(page)
    return {}


def run_import_record_from_modal(ctx):
    page = ctx.page
    st = load_state()
    wait_list_loaded(page)
    g.click_toolbar(page, "导入")
    modal = page.locator(".statement-import-modal")
    modal.wait_for(state="visible", timeout=15000)
    with page.expect_response(lambda r: "/importRecord/list" in r.url and r.status == 200):
        modal.locator(".statement-import-toolbar button").filter(has_text="导入记录").click()
    drawer = page.locator(".processing-statement-import-record-drawer.open")
    drawer.wait_for(state="visible", timeout=15000)
    # 抽屉需在导入弹窗之上可见且可交互
    modal_visible = modal.is_visible()
    drawer_visible = drawer.is_visible()
    assert modal_visible and drawer_visible, f"导入记录抽屉/导入弹窗可见性异常: {modal_visible}/{drawer_visible}"
    info(ctx, "UI 导入弹窗内打开导入记录抽屉可见")

    # 抽屉内月份选择器 popper 需可见且层级正常
    month_input = drawer.locator("input[placeholder='全部月份']").first
    month_input.click()
    panel = page.locator(".el-picker-panel:visible").last
    panel.wait_for(state="visible", timeout=10000)
    info(ctx, f"导入记录月份面板可见，class={panel.get_attribute('class')}")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)

    drawer.locator("input[placeholder='文件名']").fill("ui_record_bad.csv")
    with page.expect_response(lambda r: "/importRecord/list" in r.url and r.status == 200):
        drawer.locator(".statement-record-toolbar button").filter(has_text="查询").click()
    page.wait_for_timeout(200)
    rec_row = drawer.locator(".statement-record-table tbody tr").filter(has_text="ui_record_bad.csv").first
    rec_row.wait_for(state="visible", timeout=15000)
    row_text = rec_row.inner_text()
    assert "失败" in row_text, f"导入记录状态应显示失败: {row_text}"
    with page.expect_response(lambda r: "/importRecord/" in r.url and r.status == 200):
        rec_row.get_by_role("button", name="查看", exact=True).click()
    detail = drawer.locator(".statement-record-detail")
    detail.wait_for(state="visible", timeout=15000)
    dtext = detail.inner_text()
    assert "不含税金额必须为数字" in dtext and "3" in dtext, f"失败明细未展示第3行原因: {dtext[:400]}"
    info(ctx, "UI 导入记录失败明细展示成功（行号 3）")
    drawer.locator(".el-drawer__close-btn").click()
    drawer.wait_for(state="hidden", timeout=15000)
    modal.locator(".standard-modal-footer button").filter(has_text="取消").click()
    modal.wait_for(state="hidden", timeout=15000)
    return {}


def run_detail_pages_and_dialogs(ctx):
    page = ctx.page
    st = load_state()
    A, B = st["A"], st["B"]
    files_dir = Path(st["filesDir"])
    wait_list_loaded(page)

    # === B 详情：2 条明细、排序、合计 ===
    search_by_keyword(page, B["statementNo"])
    row_b = g.row(page, B["statementNo"])
    row_b.wait_for(state="visible", timeout=30000)
    row_b.locator(".erp-doc-no__link").click()
    page.get_by_text("返回对账单列表").wait_for(state="visible", timeout=30000)
    page.locator(".detail-table-wrap table thead th").first.wait_for(state="visible", timeout=30000)
    headers = [h.strip() for h in page.locator(".detail-table-wrap table thead th").all_inner_texts()]
    for required in ("加工计划号", "入库单号", "工厂货号", "含税金额"):
        assert any(required in h for h in headers), f"详情表头缺少 {required}: {headers}"
    page.locator(".detail-table-wrap table tbody tr").first.wait_for(state="visible", timeout=30000)
    tfoot = page.locator(".detail-table-wrap table tfoot").inner_text()
    assert "50.00" in tfoot and "56.50" in tfoot, f"明细合计行异常: {tfoot}"
    info(ctx, "UI 详情页表头与合计行正常")

    header_amount = page.locator(".detail-table-wrap table thead th").filter(has_text="含税金额").first
    found_sorted = False
    for _ in range(3):
        with page.expect_response(lambda r: "/details/page" in r.url and r.status == 200):
            header_amount.click()
        page.wait_for_timeout(300)
        first_row = page.locator(".detail-table-wrap table tbody tr").first.inner_text()
        if "33.90" in first_row:
            found_sorted = True
            break
    assert found_sorted, "UI 详情按含税金额排序后首行应为 33.90"
    assert page.locator(".detail-pagination-wrap").is_visible(), "详情分页区域不可见"
    info(ctx, "UI 明细排序与分页区域正常")

    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        page.locator(".erp-detail-header button").filter(has_text="返回对账单列表").click()
    wait_list_loaded(page)

    # === A 详情：附件弹窗、确认、发票弹窗、提交关账、审核、日志 ===
    search_by_keyword(page, A["statementNo"])
    row_a = g.row(page, A["statementNo"])
    row_a.wait_for(state="visible", timeout=30000)
    row_a.locator(".erp-doc-no__link").click()
    page.get_by_text("返回对账单列表").wait_for(state="visible", timeout=30000)
    header = page.locator(".erp-detail-header")
    header.get_by_text("未对账", exact=True).wait_for(state="visible", timeout=30000)
    page.locator(".detail-table-wrap table tbody tr").filter(has_text=A["candidates"][0]["in_no"]).first.wait_for(
        state="visible", timeout=30000)
    info(ctx, "UI A 详情页初始状态未对账")

    # 附件页签上传+解绑
    page.get_by_role("tab", name="对账附件").click()
    page.locator(".statement-attachment-bar").wait_for(state="visible", timeout=15000)
    page.locator(".statement-attachment-bar button").filter(has_text="上传附件").click()
    att_modal = page.locator(".statement-attachment-modal")
    att_modal.wait_for(state="visible", timeout=15000)
    att_modal.locator("input[type=file]").set_input_files(str(files_dir / "ui_dialog_annex.txt"))
    with page.expect_response(lambda r: "/attachment/bind" in r.url and r.status == 200):
        att_modal.locator(".standard-modal-footer .query-btn-primary").click()
    att_modal.locator("table tbody tr").filter(has_text="ui_dialog_annex.txt").first.wait_for(
        state="visible", timeout=30000)
    with page.expect_response(lambda r: "/attachment/unbind" in r.url and r.status == 200):
        att_modal.locator("table tbody tr").filter(has_text="ui_dialog_annex.txt").first.get_by_role(
            "button", name="解绑", exact=True).click()
        g.confirm_message_box(page, "确定解绑附件")
    att_modal.get_by_text("暂无附件", exact=True).wait_for(state="visible", timeout=15000)
    att_modal.locator(".standard-modal-footer button").filter(has_text="关闭").click()
    att_modal.wait_for(state="hidden", timeout=15000)
    info(ctx, "UI 详情附件上传绑定/解绑成功")

    # 确认对账
    page.get_by_role("tab", name="对账明细").click()
    header.get_by_role("button", name="确认对账", exact=True).click()
    with page.expect_response(lambda r: "/processingStatement/confirm" in r.url and r.status == 200):
        g.confirm_message_box(page, "确定确认对账单")
    header.get_by_text("已对账", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "UI 详情页确认对账成功")

    # 发票页签上传/展开/编辑转正常/删除
    page.get_by_role("tab", name="对账发票").click()
    page.locator(".statement-invoice-bar").wait_for(state="visible", timeout=15000)
    page.locator(".statement-invoice-actions button").filter(has_text="维护发票").click()
    inv_modal = page.locator(".statement-invoice-modal")
    inv_modal.wait_for(state="visible", timeout=15000)
    inv_modal.locator("input[type=file]").set_input_files(str(files_dir / "ui_dialog_inv.png"))
    with page.expect_response(lambda r: "/invoice/upload" in r.url and r.status == 200):
        inv_modal.locator(".statement-invoice-upload-actions .query-btn-primary").click()
    inv_row = inv_modal.locator("table.statement-invoice-table tbody tr").filter(
        has_text="ui_dialog_inv.png").first
    inv_row.wait_for(state="visible", timeout=30000)
    with page.expect_response(lambda r: "/invoice/details" in r.url and r.status == 200):
        inv_row.locator(".invoice-expand-btn").click()
    inv_modal.locator(".invoice-item-row").first.wait_for(state="visible", timeout=15000)
    info(ctx, "UI 发票上传与明细展开成功")

    inv_row.get_by_role("button", name="编辑", exact=True).click()
    edit = page.locator(".statement-invoice-edit-modal")
    edit.wait_for(state="visible", timeout=15000)
    inv_no = f"UI2INV{st['ts']}"
    edit.get_by_placeholder("请输入发票号码").fill(inv_no)
    edit.get_by_placeholder("请输入含税总额").fill("88.00")
    with page.expect_response(lambda r: "/invoice/update" in r.url and r.status == 200):
        edit.locator(".query-btn-primary").click()
    edit.wait_for(state="hidden", timeout=15000)
    inv_row = inv_modal.locator("table.statement-invoice-table tbody tr").filter(has_text=inv_no).first
    inv_row.wait_for(state="visible", timeout=15000)
    row_text = inv_row.inner_text()
    assert "88.00" in row_text and "识别正常" in row_text, f"手工补填后行内容异常: {row_text}"
    info(ctx, "UI 发票手工补填后转识别正常")

    with page.expect_response(lambda r: "/invoice/delete" in r.url and r.status == 200):
        inv_row.get_by_role("button", name="删除", exact=True).click()
        g.confirm_message_box(page, "确定删除发票")
    inv_modal.get_by_text("暂无关联发票", exact=True).wait_for(state="visible", timeout=15000)
    inv_modal.locator(".standard-modal-footer button").filter(has_text="关闭").click()
    inv_modal.wait_for(state="hidden", timeout=15000)
    info(ctx, "UI 发票删除成功")

    # 详情页提交关账 / 审核通过 / 日志
    header.get_by_role("button", name="提交关账", exact=True).click()
    dlg = page.locator(".statement-close-approve-modal")
    dlg.wait_for(state="visible", timeout=15000)
    assert A["statementNo"] in dlg.inner_text()
    with page.expect_response(lambda r: "/processingStatement/submit" in r.url and r.status == 200):
        dlg.locator(".query-btn-primary").click()
        g.confirm_message_box(page, "提交关账")
    dlg.wait_for(state="hidden", timeout=15000)
    header.get_by_text("关账审批中", exact=True).wait_for(state="visible", timeout=30000)
    header.get_by_role("button", name="审核", exact=True).click()
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator("textarea").fill("UI详情审批通过")
    with page.expect_response(lambda r: "/processingStatement/close/approve" in r.url and r.status == 200):
        dlg.locator(".query-btn-primary").click()
        g.confirm_message_box(page, "确定通过")
    dlg.wait_for(state="hidden", timeout=15000)
    header.get_by_text("已关账", exact=True).wait_for(state="visible", timeout=30000)
    with page.expect_response(lambda r: "/log/operlog/treeByBizKey" in r.url and r.status == 200):
        header.get_by_role("button", name="操作日志", exact=True).click()
    drawer = page.locator(".biz-key-oper-log-drawer.open")
    drawer.wait_for(state="visible", timeout=15000)
    dtext = drawer.inner_text()
    for kw in ("确认对账", "提交关账", "关账审批通过"):
        assert kw in dtext, f"详情操作日志缺少 {kw}: {dtext[:500]}"
    drawer.locator(".el-drawer__close-btn").click()
    drawer.wait_for(state="hidden", timeout=15000)
    info(ctx, "UI 详情页提交关账/审核/日志成功")

    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        header.get_by_role("button", name="返回对账单列表", exact=True).click()
    wait_list_loaded(page)
    click_reset(page)
    return {}


def run_batch_upload_dialogs(ctx):
    page = ctx.page
    st = load_state()
    B = st["B"]
    files_dir = Path(st["filesDir"])
    wait_list_loaded(page)
    search_by_keyword(page, B["statementNo"])
    row_b = g.row(page, B["statementNo"])
    row_b.wait_for(state="visible", timeout=30000)

    # 批量上传附件 + 自动确认
    g.click_toolbar(page, "批量上传附件")
    modal = page.locator(".statement-batch-upload-modal")
    modal.wait_for(state="visible", timeout=15000)
    assert "批量上传附件" in modal.inner_text()
    modal.locator("input[type=file]").set_input_files(str(files_dir / f"{B['statementNo']}-batch_annex.txt"))
    confirm_label = modal.locator(".statement-batch-check").filter(has_text="自动确认")
    cb = confirm_label.locator("input[type=checkbox]")
    if not cb.is_checked():
        cb.check()
    with page.expect_response(lambda r: "/attachment/batchUpload" in r.url and r.status == 200):
        modal.locator(".standard-modal-footer .query-btn-primary").click()
    result = modal.locator(".statement-batch-result")
    result.wait_for(state="visible", timeout=30000)
    rtext = result.inner_text()
    assert "成功 1 个，失败 0 个" in rtext and B["statementNo"] in rtext, f"批量附件上传结果异常: {rtext}"
    modal.locator(".standard-modal-footer button").filter(has_text="关闭").click()
    modal.wait_for(state="hidden", timeout=15000)
    row_b = g.row(page, B["statementNo"])
    row_b.get_by_text("已对账", exact=True).wait_for(state="visible", timeout=30000)
    assert "已上传" in row_b.inner_text(), f"自动确认/附件状态未刷新: {row_b.inner_text()}"
    info(ctx, "UI 批量上传附件并自动确认对账成功")

    # 批量上传发票
    g.click_toolbar(page, "批量上传发票")
    modal.wait_for(state="visible", timeout=15000)
    assert "批量上传发票" in modal.inner_text()
    modal.locator("input[type=file]").set_input_files(str(files_dir / f"{B['statementNo']}-batch_inv.png"))
    with page.expect_response(lambda r: "/invoice/batchUpload" in r.url and r.status == 200):
        modal.locator(".standard-modal-footer .query-btn-primary").click()
    result = modal.locator(".statement-batch-result")
    result.wait_for(state="visible", timeout=30000)
    rtext = result.inner_text()
    assert "成功 1 个，失败 0 个" in rtext and B["statementNo"] in rtext, f"批量发票上传结果异常: {rtext}"
    modal.locator(".standard-modal-footer button").filter(has_text="关闭").click()
    modal.wait_for(state="hidden", timeout=15000)
    row_b = g.row(page, B["statementNo"])
    row_b.get_by_text("已开票", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "UI 批量上传发票成功")

    # 附件批量上传部分失败展示
    g.click_toolbar(page, "批量上传附件")
    modal.wait_for(state="visible", timeout=15000)
    modal.locator("input[type=file]").set_input_files([
        str(files_dir / f"{B['statementNo']}-batch_annex2.txt"),
        str(files_dir / "UNKNOWN999-batch_bad.txt"),
    ])
    with page.expect_response(lambda r: "/attachment/batchUpload" in r.url and r.status == 200):
        modal.locator(".standard-modal-footer .query-btn-primary").click()
    result = modal.locator(".statement-batch-result")
    result.wait_for(state="visible", timeout=30000)
    rtext = result.inner_text()
    assert "成功 1 个，失败 1 个" in rtext and "UNKNOWN999-batch_bad.txt" in rtext \
        and "系统不存在" in rtext, f"批量附件部分失败展示异常: {rtext}"
    modal.locator(".standard-modal-footer button").filter(has_text="关闭").click()
    modal.wait_for(state="hidden", timeout=15000)
    info(ctx, "UI 批量上传附件部分失败结果展示成功")
    click_reset(page)
    return {}


def run_batch_workflow_and_void(ctx):
    page = ctx.page
    st = load_state()
    C, D, E, F, G = st["C"], st["D"], st["E"], st["F"], st["G"]
    wait_list_loaded(page)

    # 批量确认 C/D
    search_by_keyword(page, f"{C['statementNo']},{D['statementNo']}")
    rows = page.locator(f"{LIST_TABLE} table tbody tr")
    assert rows.count() == 2, f"C/D 搜索应返回 2 行: {rows.count()}"
    for no in (C["statementNo"], D["statementNo"]):
        r = g.row(page, no)
        r.wait_for(state="visible", timeout=30000)
        cb = r.locator("input.standard-checkbox")
        if not cb.is_checked():
            cb.click()
    g.click_toolbar(page, "确认对账")
    with page.expect_response(lambda r: "/processingStatement/confirm" in r.url and r.status == 200):
        g.confirm_message_box(page, "确定对勾选的 2 张对账单执行「确认对账」")
    for no in (C["statementNo"], D["statementNo"]):
        g.row(page, no).get_by_text("已对账", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "UI 批量确认对账成功")

    # 批量提交 C/D
    for no in (C["statementNo"], D["statementNo"]):
        r = g.row(page, no)
        cb = r.locator("input.standard-checkbox")
        cb.wait_for(state="visible", timeout=15000)
        if not cb.is_checked():
            cb.click()
    g.click_toolbar(page, "提交关账")
    dlg = page.locator(".statement-close-approve-modal")
    dlg.wait_for(state="visible", timeout=15000)
    dtext = dlg.inner_text()
    assert C["statementNo"] in dtext and D["statementNo"] in dtext and "2" in dtext, dtext
    with page.expect_response(lambda r: "/processingStatement/submit" in r.url and r.status == 200):
        dlg.locator(".query-btn-primary").click()
        g.confirm_message_box(page, "确定对勾选的 2 张对账单执行「提交关账」")
    dlg.wait_for(state="hidden", timeout=15000)
    for no in (C["statementNo"], D["statementNo"]):
        g.row(page, no).get_by_text("关账审批中", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "UI 批量提交关账成功")

    # C 驳回 / 重新提交 / 通过
    g.open_row_menu_action(page, C["statementNo"], "审核")
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator("textarea").fill("UI第二轮驳回")
    with page.expect_response(lambda r: "/close/approve" in r.url and r.status == 200):
        dlg.locator(".query-btn-danger").click()
        g.confirm_message_box(page, "确定驳回")
    dlg.wait_for(state="hidden", timeout=15000)
    g.row(page, C["statementNo"]).get_by_text("关账审批驳回", exact=True).wait_for(state="visible", timeout=30000)

    g.open_row_menu_action(page, C["statementNo"], "重新提交")
    dlg.wait_for(state="visible", timeout=15000)
    with page.expect_response(lambda r: "/processingStatement/resubmit" in r.url and r.status == 200):
        dlg.locator(".query-btn-primary").click()
        g.confirm_message_box(page, "重新提交关账")
    dlg.wait_for(state="hidden", timeout=15000)
    g.row(page, C["statementNo"]).get_by_text("关账审批中", exact=True).wait_for(state="visible", timeout=30000)

    g.open_row_menu_action(page, C["statementNo"], "审核")
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator("textarea").fill("UI第二轮通过")
    with page.expect_response(lambda r: "/close/approve" in r.url and r.status == 200):
        dlg.locator(".query-btn-primary").click()
        g.confirm_message_box(page, "确定通过")
    dlg.wait_for(state="hidden", timeout=15000)
    g.row(page, C["statementNo"]).get_by_text("已关账", exact=True).wait_for(state="visible", timeout=30000)

    # D 审核通过
    g.open_row_menu_action(page, D["statementNo"], "审核")
    dlg.wait_for(state="visible", timeout=15000)
    with page.expect_response(lambda r: "/close/approve" in r.url and r.status == 200):
        dlg.locator(".query-btn-primary").click()
        g.confirm_message_box(page, "确定通过")
    dlg.wait_for(state="hidden", timeout=15000)
    g.row(page, D["statementNo"]).get_by_text("已关账", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "UI 驳回/重新提交/审核通过成功（C/D）")

    # 行内作废 E；批量作废 F/G
    search_by_keyword(page, f"{E['statementNo']},{F['statementNo']},{G['statementNo']}")
    assert page.locator(f"{LIST_TABLE} table tbody tr").count() == 3
    g.open_row_menu_action(page, E["statementNo"], "作废")
    with page.expect_response(lambda r: "/processingStatement/void" in r.url and r.status == 200):
        g.confirm_message_box(page, "执行「作废」")
    g.row(page, E["statementNo"]).get_by_text("已作废", exact=True).wait_for(state="visible", timeout=30000)

    for no in (F["statementNo"], G["statementNo"]):
        r = g.row(page, no)
        r.wait_for(state="visible", timeout=30000)
        cb = r.locator("input.standard-checkbox")
        if not cb.is_checked():
            cb.click()
    g.click_toolbar(page, "作废")
    with page.expect_response(lambda r: "/processingStatement/void" in r.url and r.status == 200):
        g.confirm_message_box(page, "确定对勾选的 2 张对账单执行「作废」")
    for no in (F["statementNo"], G["statementNo"]):
        g.row(page, no).get_by_text("已作废", exact=True).wait_for(state="visible", timeout=30000)
    info(ctx, "UI 行内作废与批量作废成功")
    click_reset(page)
    return {}


def run_import_dialog_submit(ctx):
    page = ctx.page
    st = load_state()
    files_dir = Path(st["filesDir"])
    wait_list_loaded(page)
    g.click_toolbar(page, "导入")
    dlg = page.locator(".statement-import-modal")
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator(".statement-import-upload").wait_for(state="visible", timeout=15000)

    # 下载导入模板
    with page.expect_response(lambda r: "/processingStatement/importTemplate" in r.url and r.status == 200) as info_resp:
        dlg.locator(".statement-import-toolbar button").filter(has_text="下载导入模板").click()
    assert info_resp.value.status == 200
    page.wait_for_timeout(300)
    info(ctx, "UI 导入弹窗下载模板请求 200")

    # 结算月份 2026-12
    month_input = dlg.locator(".statement-import-grid .el-date-editor input").first
    month_input.scroll_into_view_if_needed()
    month_input.click()
    panel = page.locator(".el-picker-panel:visible").last
    panel.wait_for(state="visible", timeout=10000)
    cell = panel.locator("td[aria-label='12 月']").first
    if cell.count() == 0:
        cell = panel.locator("td").filter(has_text="十二月").first
    cell.wait_for(state="visible", timeout=10000)
    cell.dispatch_event("click")
    page.wait_for_timeout(300)
    month_val = month_input.input_value()
    assert month_val == "2026-12", f"月份选择未生效: {month_val!r}"
    # 费用主体
    company_field = dlg.locator(".modal-field").filter(has_text="费用主体").first
    company_field.locator(".el-select").click()
    opt = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(
        has_text="厦门和新国际贸易有限公司").first
    opt.wait_for(state="visible", timeout=10000)
    try:
        opt.click(timeout=3000)
    except Exception:
        opt.dispatch_event("click")
    page.wait_for_timeout(200)
    # 文件与提交
    dlg.locator("input[type=file]").set_input_files(str(files_dir / "ui_import.xlsx"))
    with page.expect_response(lambda r: "/processingStatement/import" in r.url and r.status == 200) as resp_info:
        dlg.locator(".standard-modal-footer .query-btn-primary").click()
    payload = resp_info.value.json()
    assert payload.get("code") == 200 and (payload.get("data") or {}).get("successCount") == 1, payload
    new_bill_no = ((payload.get("data") or {}).get("billNos") or [None])[0]
    assert new_bill_no and re.fullmatch(r"CPS\d{11}", new_bill_no), new_bill_no
    result = dlg.locator(".statement-import-result")
    result.wait_for(state="visible", timeout=30000)
    rtext = result.inner_text()
    assert "成功" in rtext or "对账单号" in rtext, rtext
    assert new_bill_no in rtext, f"导入结果未展示新单号 {new_bill_no}: {rtext}"
    info(ctx, f"UI 导入提交成功，新对账单号={new_bill_no}")
    dlg.locator(".standard-modal-footer button").filter(has_text="完成").click()
    dlg.wait_for(state="hidden", timeout=15000)
    # 列表已刷新包含新单号
    g.row(page, new_bill_no).wait_for(state="visible", timeout=30000)
    info(ctx, "UI 导入后列表刷新显示新对账单")
    return {}


def run_export_ui(ctx):
    page = ctx.page
    st = load_state()
    B = st["B"]
    wait_list_loaded(page)
    search_by_keyword(page, B["statementNo"])
    row_b = g.row(page, B["statementNo"])
    row_b.wait_for(state="visible", timeout=30000)
    dropdown_btn = page.locator(f"{LIST_TABLE} .toolbar-action-btn-dropdown").first
    dropdown_btn.click()
    menu = page.locator(".el-dropdown-menu:visible")
    menu.wait_for(state="visible", timeout=10000)
    item = menu.locator(".el-dropdown-menu__item").filter(has_text="导出对账单信息").first
    item.wait_for(state="visible", timeout=10000)
    with page.expect_response(lambda r: "/oms/processingStatement/export" in r.url and r.status == 200):
        item.click()
    page.locator(".user-task-progress-dialog").wait_for(state="visible", timeout=15000)
    ptext = page.locator(".user-task-progress-dialog").inner_text()
    assert "委外对账单信息" in ptext or "导出" in ptext, f"导出进度弹窗内容异常: {ptext[:300]}"
    info(ctx, "UI 导出对账单信息（22列）提交成功并展示进度弹窗")
    return {}
