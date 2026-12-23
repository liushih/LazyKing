"""T-18045 委外加工对账单全功能点演示步骤（支持 watch 高亮慢放）。"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _project_paths import workspace_scripts_dir  # noqa: E402

import t18045_gap_ui_steps as g  # noqa: E402

STATE_FILE = workspace_scripts_dir() / "t18045_demo_state.json"
FILES_DIR = workspace_scripts_dir() / "t18045_demo_files"
LIST_TABLE = g.LIST_TABLE
MSG_BOX = g.MSG_BOX


_WATCH_VERBS = {"click": "点击", "fill": "输入", "select": "选择", "check": "勾选", "hover": "悬停"}


def _watch_host_rect(page):
    try:
        return page.evaluate("""() => {
            const h = document.getElementById('__data-tools-watch');
            if (!h) return null;
            const r = h.getBoundingClientRect();
            if (r.width <= 0 || r.height <= 0) return null;
            return [r.x, r.y, r.width, r.height];
        }""")
    except Exception:
        return None


def _overlaps_watch(page, locator) -> bool:
    rect = _watch_host_rect(page)
    if not rect:
        return False
    try:
        box = locator.bounding_box()
    except Exception:
        return False
    if not box:
        return False
    x, y, w, h = rect
    pad = 4
    return not (
        box["x"] + box["width"] <= x - pad or box["x"] >= x + w + pad
        or box["y"] + box["height"] <= y - pad or box["y"] >= y + h + pad
    )


def _set_watch_host_display(page, value):
    try:
        return page.evaluate("""(val) => {
            const h = document.getElementById('__data-tools-watch');
            if (!h) return null;
            const prev = h.style.display;
            h.style.display = val;
            return prev;
        }""", value)
    except Exception:
        return None


def ensure_safe_watch(ctx) -> None:
    """观看模式控制条遮住目标时只在点击/输入瞬间隐藏，避免拦截页面控件。"""
    w = ctx.watch
    if getattr(w, "_t18045_safe_watch", False):
        return
    w._t18045_safe_watch = True
    page = ctx.page

    def make_act(action: str, verb: str):
        method_name = "select_option" if action == "select" else action

        def act(target, *args, **kwargs):
            locator = page.locator(target) if isinstance(target, str) else target
            if not w.enabled:
                return getattr(locator, method_name)(*args, **kwargs)
            controller = getattr(w, "_controller", None)
            if controller is not None:
                controller.beat()
                controller.highlight(locator, verb)
            if _overlaps_watch(page, locator):
                prev = _set_watch_host_display(page, "none")
                try:
                    return getattr(locator, method_name)(*args, **kwargs)
                finally:
                    if prev is not None:
                        _set_watch_host_display(page, prev)
            return getattr(locator, method_name)(*args, **kwargs)

        return act

    for action, verb in _WATCH_VERBS.items():
        setattr(w, action, make_act(action, verb))


def info(ctx, msg: str) -> None:
    print(f"[DEMO] {msg}", flush=True)
    try:
        ctx.logger.info(msg)
    except Exception:
        pass


def pace(ctx, msg: str) -> None:
    ensure_safe_watch(ctx)
    info(ctx, msg)
    ctx.watch.pace(msg)


def load_state() -> dict:
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def row(page, no: str):
    return page.locator(f"{LIST_TABLE} table tbody tr").filter(has_text=no).first


def wait_list_loaded(page) -> None:
    page.locator(f"{LIST_TABLE} table tbody tr").first.wait_for(state="visible", timeout=30000)


def confirm_box(ctx, text_contains: str) -> None:
    box = ctx.page.locator(MSG_BOX).last
    box.wait_for(state="visible", timeout=15000)
    content = box.inner_text()
    assert text_contains in content, f"确认框文案不含「{text_contains}」: {content}"
    ctx.watch.click(box.locator(".el-message-box__btns .el-button--primary"))


def select_only(ctx, page, nos: list[str]) -> None:
    targets = set(nos)
    rows = page.locator(f"{LIST_TABLE} table tbody tr")
    rows.first.wait_for(state="visible", timeout=30000)
    for i in range(rows.count()):
        r = rows.nth(i)
        text = r.inner_text()
        cb = r.locator("input.standard-checkbox")
        if cb.count() == 0:
            continue
        want = any(no in text for no in targets)
        if cb.is_checked() != want:
            ctx.watch.click(cb)


def click_toolbar(ctx, text: str) -> None:
    pattern = re.compile(rf"^\s*{re.escape(text)}\s*$")
    btn = ctx.page.locator(f"{LIST_TABLE} .toolbar-action-btn").filter(has_text=pattern).first
    ctx.watch.click(btn)


def open_row_action(ctx, no: str, action: str) -> None:
    page = ctx.page
    r = row(page, no)
    r.wait_for(state="visible", timeout=30000)
    ctx.watch.click(r.get_by_role("button", name="更多", exact=True))
    item = page.locator(f"{g.ROW_ACTION_ROOT} button").filter(has_text=action).first
    item.wait_for(state="visible", timeout=10000)
    ctx.watch.click(item)


def click_reset(ctx) -> None:
    page = ctx.page
    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        ctx.watch.click(page.get_by_role("button", name="重置", exact=True).last)
    page.wait_for_timeout(300)


def click_search(ctx) -> None:
    page = ctx.page
    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        ctx.watch.click(page.get_by_role("button", name="搜索", exact=True).last)
    page.wait_for_timeout(300)


def set_keyword_type(ctx, label: str) -> None:
    page = ctx.page
    sel = page.locator(".filter-keyword-type").first
    ctx.watch.click(sel)
    opt = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(has_text=label).first
    opt.wait_for(state="visible", timeout=10000)
    ctx.watch.click(opt)
    page.wait_for_timeout(200)


def fill_keyword(ctx, value: str):
    inp = ctx.page.locator(".filter-keyword-input-wrap input.filter-control").first
    inp.wait_for(state="visible", timeout=10000)
    ctx.watch.fill(inp, value)
    return inp


def search_by_keyword(ctx, value: str) -> None:
    click_reset(ctx)
    set_keyword_type(ctx, "对账单号")
    fill_keyword(ctx, value)
    click_search(ctx)


def run_list(ctx):
    page = ctx.page
    ctrl = getattr(ctx.watch, "_controller", None)
    if ctrl is not None and getattr(ctrl, "speed_index", 3) == 3:
        ctrl.speed_index = 1
    st = load_state()
    A, B, C, D, E = st["A"], st["B"], st["C"], st["D"], st["E"]
    wait_list_loaded(page)

    pace(ctx, "列表页：按对账单号查询 A")
    click_reset(ctx)
    fill_keyword(ctx, A["statementNo"])
    click_search(ctx)
    page.locator(".query-chip").filter(has_text=f"对账单号：{A['statementNo']}").wait_for(
        state="visible", timeout=15000)
    rows = page.locator(f"{LIST_TABLE} table tbody tr")
    assert rows.count() == 1 and A["statementNo"] in rows.first.inner_text(), f"单号查询异常: {rows.count()}"

    for label, value in (
        ("入库单号", A["in_no"]),
        ("工厂货号", A["artno"]),
        ("加工计划单号", A["plan_no"]),
        ("关联店铺单号", A["external_order_no"]),
    ):
        pace(ctx, f"关键字查询类型切换：{label}")
        set_keyword_type(ctx, label)
        fill_keyword(ctx, value)
        click_search(ctx)
        page.locator(".query-chip").filter(has_text=f"{label}：{value}").wait_for(
            state="visible", timeout=15000)
        rows = page.locator(f"{LIST_TABLE} table tbody tr")
        assert rows.count() >= 1 and any(
            A["statementNo"] in rows.nth(i).inner_text() for i in range(rows.count())
        ), f"{label} 查询未命中 A"

    pace(ctx, "逗号多值精确查询 + 按含税金额倒序排序")
    click_reset(ctx)
    set_keyword_type(ctx, "对账单号")
    multi = ",".join([A["statementNo"], B["statementNo"], C["statementNo"], D["statementNo"], E["statementNo"]])
    fill_keyword(ctx, multi)
    click_search(ctx)
    page.locator(".query-chip").filter(has_text=f"对账单号：{multi}").wait_for(state="visible", timeout=15000)
    rows = page.locator(f"{LIST_TABLE} table tbody tr")
    assert rows.count() == 5, f"逗号多值筛选应返回 5 行: {rows.count()}"
    header = page.locator(f"{LIST_TABLE} table thead th").filter(has_text="对账结算金额(含税)").first
    header.wait_for(state="visible", timeout=10000)
    found_desc = False
    for _ in range(3):
        with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
            ctx.watch.click(header)
        page.wait_for_timeout(350)
        first_text = page.locator(f"{LIST_TABLE} table tbody tr").first.inner_text()
        if B["statementNo"] in first_text:
            found_desc = True
            break
    assert found_desc, "含税金额排序首行应为金额最大的 B"
    pace(ctx, "列表展示：查询条件 chip、汇总合计与金额排序结果")
    click_reset(ctx)
    wait_list_loaded(page)
    return {}


def run_import_record(ctx):
    page = ctx.page
    st = load_state()
    wait_list_loaded(page)
    pace(ctx, "导入弹窗：下载导入模板、查看失败导入记录")
    click_toolbar(ctx, "导入")
    modal = page.locator(".statement-import-modal")
    modal.wait_for(state="visible", timeout=15000)

    pace(ctx, "下载导入模板（xlsx）")
    with page.expect_response(lambda r: "/processingStatement/importTemplate" in r.url and r.status == 200):
        ctx.watch.click(modal.locator(".statement-import-toolbar button").filter(has_text="下载导入模板"))
    page.wait_for_timeout(300)

    pace(ctx, "打开导入记录抽屉：查看失败明细（CSV 第 3 行报错）")
    with page.expect_response(lambda r: "/importRecord/list" in r.url and r.status == 200):
        ctx.watch.click(modal.locator(".statement-import-toolbar button").filter(has_text="导入记录"))
    drawer = page.locator(".processing-statement-import-record-drawer.open")
    drawer.wait_for(state="visible", timeout=15000)
    assert modal.is_visible() and drawer.is_visible(), "导入记录抽屉或导入弹窗不可见"

    pace(ctx, "导入记录月份选择器")
    month_input = drawer.locator("input[placeholder='全部月份']").first
    ctx.watch.click(month_input)
    panel = page.locator(".el-picker-panel:visible").last
    panel.wait_for(state="visible", timeout=10000)
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)

    pace(ctx, f"按文件名查询失败记录：{st['recordFileName']}")
    drawer.locator("input[placeholder='文件名']").fill(st["recordFileName"])
    with page.expect_response(lambda r: "/importRecord/list" in r.url and r.status == 200):
        ctx.watch.click(drawer.locator(".statement-record-toolbar button").filter(has_text="查询"))
    rec_row = drawer.locator(".statement-record-table tbody tr").filter(has_text=st["recordFileName"]).first
    rec_row.wait_for(state="visible", timeout=15000)
    assert "失败" in rec_row.inner_text(), rec_row.inner_text()

    pace(ctx, "展开失败明细：显示行号 3 与「不含税金额必须为数字」")
    with page.expect_response(lambda r: "/importRecord/" in r.url and r.status == 200):
        ctx.watch.click(rec_row.get_by_role("button", name="查看", exact=True))
    detail = drawer.locator(".statement-record-detail")
    detail.wait_for(state="visible", timeout=15000)
    dtext = detail.inner_text()
    assert "不含税金额必须为数字" in dtext and "3" in dtext, dtext[:400]
    pace(ctx, "关闭导入记录抽屉并返回导入弹窗")
    ctx.watch.click(drawer.locator(".el-drawer__close-btn"))
    drawer.wait_for(state="hidden", timeout=15000)
    ctx.watch.click(modal.locator(".standard-modal-footer button").filter(has_text="取消"))
    modal.wait_for(state="hidden", timeout=15000)
    return {}


def run_detail_b(ctx):
    page = ctx.page
    st = load_state()
    B = st["B"]
    wait_list_loaded(page)
    pace(ctx, "打开 B 详情：明细表头、合计行、排序与分页")
    search_by_keyword(ctx, B["statementNo"])
    row_b = row(page, B["statementNo"])
    row_b.wait_for(state="visible", timeout=30000)
    ctx.watch.click(row_b.locator(".erp-doc-no__link"))
    page.get_by_text("返回对账单列表").wait_for(state="visible", timeout=30000)
    page.locator(".detail-table-wrap table thead th").first.wait_for(state="visible", timeout=30000)
    headers = [h.strip() for h in page.locator(".detail-table-wrap table thead th").all_inner_texts()]
    for required in ("加工计划号", "入库单号", "工厂货号", "含税金额"):
        assert any(required in h for h in headers), f"详情表头缺少 {required}: {headers}"
    page.locator(".detail-table-wrap table tbody tr").first.wait_for(state="visible", timeout=30000)
    tfoot = page.locator(".detail-table-wrap table tfoot").inner_text()
    assert "50.00" in tfoot and "56.50" in tfoot, f"明细合计行异常: {tfoot}"

    pace(ctx, "详情明细：按含税金额排序 + 分页区域")
    header_amount = page.locator(".detail-table-wrap table thead th").filter(has_text="含税金额").first
    found = False
    for _ in range(3):
        with page.expect_response(lambda r: "/details/page" in r.url and r.status == 200):
            ctx.watch.click(header_amount)
        page.wait_for_timeout(300)
        first_row = page.locator(".detail-table-wrap table tbody tr").first.inner_text()
        if "33.90" in first_row:
            found = True
            break
    assert found, "详情按含税金额排序后首行应为 33.90"
    assert page.locator(".detail-pagination-wrap").is_visible(), "详情分页区域不可见"
    pace(ctx, "返回对账单列表")
    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        ctx.watch.click(page.locator(".erp-detail-header button").filter(has_text="返回对账单列表"))
    wait_list_loaded(page)
    return {}


def run_detail_a(ctx):
    page = ctx.page
    st = load_state()
    A = st["A"]
    files_dir = Path(st["filesDir"])
    wait_list_loaded(page)
    pace(ctx, "打开 A 详情：对账附件上传/解绑、确认对账、发票补填、提交审核、日志")
    search_by_keyword(ctx, A["statementNo"])
    row_a = row(page, A["statementNo"])
    row_a.wait_for(state="visible", timeout=30000)
    ctx.watch.click(row_a.locator(".erp-doc-no__link"))
    page.get_by_text("返回对账单列表").wait_for(state="visible", timeout=30000)
    header = page.locator(".erp-detail-header")
    header.get_by_text("未对账", exact=True).wait_for(state="visible", timeout=30000)
    page.locator(".detail-table-wrap table tbody tr").filter(has_text=A["in_no"]).first.wait_for(
        state="visible", timeout=30000)

    pace(ctx, "对账附件页签：上传附件并绑定")
    ctx.watch.click(page.get_by_role("tab", name="对账附件"))
    page.locator(".statement-attachment-bar").wait_for(state="visible", timeout=15000)
    ctx.watch.click(page.locator(".statement-attachment-bar button").filter(has_text="上传附件"))
    att_modal = page.locator(".statement-attachment-modal")
    att_modal.wait_for(state="visible", timeout=15000)
    att_modal.locator("input[type=file]").set_input_files(str(files_dir / "demo_dialog_annex.txt"))
    with page.expect_response(lambda r: "/attachment/bind" in r.url and r.status == 200):
        ctx.watch.click(att_modal.locator(".standard-modal-footer .query-btn-primary"))
    att_modal.locator("table tbody tr").filter(has_text="demo_dialog_annex.txt").first.wait_for(
        state="visible", timeout=30000)

    pace(ctx, "解绑附件：附件列表清空")
    with page.expect_response(lambda r: "/attachment/unbind" in r.url and r.status == 200):
        ctx.watch.click(att_modal.locator("table tbody tr").filter(has_text="demo_dialog_annex.txt").first.get_by_role(
            "button", name="解绑", exact=True))
        confirm_box(ctx, "确定解绑附件")
    att_modal.get_by_text("暂无附件", exact=True).wait_for(state="visible", timeout=15000)

    pace(ctx, "重新上传第二份附件并保持已上传")
    att_modal.locator("input[type=file]").set_input_files(str(files_dir / "demo_dialog_annex2.txt"))
    with page.expect_response(lambda r: "/attachment/bind" in r.url and r.status == 200):
        ctx.watch.click(att_modal.locator(".standard-modal-footer .query-btn-primary"))
    att_modal.locator("table tbody tr").filter(has_text="demo_dialog_annex2.txt").first.wait_for(
        state="visible", timeout=30000)
    ctx.watch.click(att_modal.locator(".standard-modal-footer button").filter(has_text="关闭"))
    att_modal.wait_for(state="hidden", timeout=15000)

    pace(ctx, "确认对账：主表状态变为已对账")
    ctx.watch.click(page.get_by_role("tab", name="对账明细"))
    ctx.watch.click(header.get_by_role("button", name="确认对账", exact=True))
    with page.expect_response(lambda r: "/processingStatement/confirm" in r.url and r.status == 200):
        confirm_box(ctx, "确定确认对账单")
    header.get_by_text("已对账", exact=True).wait_for(state="visible", timeout=30000)

    pace(ctx, "对账发票页签：维护发票，上传后 OCR 识别异常")
    ctx.watch.click(page.get_by_role("tab", name="对账发票"))
    page.locator(".statement-invoice-bar").wait_for(state="visible", timeout=15000)
    ctx.watch.click(page.locator(".statement-invoice-actions button").filter(has_text="维护发票"))
    inv_modal = page.locator(".statement-invoice-modal")
    inv_modal.wait_for(state="visible", timeout=15000)
    inv_modal.locator("input[type=file]").set_input_files(str(files_dir / "demo_dialog_inv.png"))
    with page.expect_response(lambda r: "/invoice/upload" in r.url and r.status == 200):
        ctx.watch.click(inv_modal.locator(".statement-invoice-upload-actions .query-btn-primary"))
    inv_row = inv_modal.locator("table.statement-invoice-table tbody tr").filter(
        has_text="demo_dialog_inv.png").first
    inv_row.wait_for(state="visible", timeout=30000)

    pace(ctx, "展开 OCR 发票明细")
    with page.expect_response(lambda r: "/invoice/details" in r.url and r.status == 200):
        ctx.watch.click(inv_row.locator(".invoice-expand-btn"))
    inv_modal.locator(".invoice-item-row").first.wait_for(state="visible", timeout=15000)

    pace(ctx, "手工补填发票：校验负数金额")
    ctx.watch.click(inv_row.get_by_role("button", name="编辑", exact=True))
    edit = page.locator(".statement-invoice-edit-modal")
    edit.wait_for(state="visible", timeout=15000)
    inv_no = f"DEMOINV{st['ts']}"
    ctx.watch.fill(edit.get_by_placeholder("请输入发票号码"), inv_no)
    ctx.watch.fill(edit.get_by_placeholder("请输入含税总额"), "-1")
    ctx.watch.click(edit.locator(".query-btn-primary"))
    err_neg = edit.locator(".modal-field-error").filter(has_text="不能为负数").first
    err_neg.wait_for(state="visible", timeout=5000)

    pace(ctx, "手工补填发票：校验超过两位小数")
    ctx.watch.fill(edit.get_by_placeholder("请输入含税总额"), "10.123")
    ctx.watch.click(edit.locator(".query-btn-primary"))
    err_scale = edit.locator(".modal-field-error").filter(has_text="最多支持两位小数").first
    err_scale.wait_for(state="visible", timeout=5000)

    pace(ctx, "手工补填发票：校验超出允许范围")
    ctx.watch.fill(edit.get_by_placeholder("请输入含税总额"), "10000000000000000")
    ctx.watch.click(edit.locator(".query-btn-primary"))
    err_range = edit.locator(".modal-field-error").filter(has_text="超出允许范围").first
    err_range.wait_for(state="visible", timeout=5000)

    pace(ctx, "填写合法金额保存：识别异常转为识别正常")
    ctx.watch.fill(edit.get_by_placeholder("请输入含税总额"), "88.00")
    ctx.watch.fill(edit.get_by_placeholder("请输入不含税金额"), "77.88")
    ctx.watch.fill(edit.get_by_placeholder("请输入税额"), "10.12")
    with page.expect_response(lambda r: "/invoice/update" in r.url and r.status == 200):
        ctx.watch.click(edit.locator(".query-btn-primary"))
    edit.wait_for(state="hidden", timeout=15000)
    inv_row = inv_modal.locator("table.statement-invoice-table tbody tr").filter(has_text=inv_no).first
    inv_row.wait_for(state="visible", timeout=15000)
    row_text = inv_row.inner_text()
    assert "88.00" in row_text and "识别正常" in row_text, f"补填后发票行异常: {row_text}"

    pace(ctx, "上传第二张异常发票并删除（作废保留）")
    inv_modal.locator("input[type=file]").set_input_files(str(files_dir / "demo_dialog_inv2.png"))
    with page.expect_response(lambda r: "/invoice/upload" in r.url and r.status == 200):
        ctx.watch.click(inv_modal.locator(".statement-invoice-upload-actions .query-btn-primary"))
    inv_row2 = inv_modal.locator("table.statement-invoice-table tbody tr").filter(
        has_text="demo_dialog_inv2.png").first
    inv_row2.wait_for(state="visible", timeout=30000)
    with page.expect_response(lambda r: "/invoice/delete" in r.url and r.status == 200):
        ctx.watch.click(inv_row2.get_by_role("button", name="删除", exact=True))
        confirm_box(ctx, "确定删除发票")
    inv_row2.wait_for(state="hidden", timeout=15000)
    ctx.watch.click(inv_modal.locator(".standard-modal-footer button").filter(has_text="关闭"))
    inv_modal.wait_for(state="hidden", timeout=15000)

    pace(ctx, "提交关账 → 审核通过（已关账）")
    ctx.watch.click(header.get_by_role("button", name="提交关账", exact=True))
    dlg = page.locator(".statement-close-approve-modal")
    dlg.wait_for(state="visible", timeout=15000)
    assert A["statementNo"] in dlg.inner_text()
    with page.expect_response(lambda r: "/processingStatement/submit" in r.url and r.status == 200):
        ctx.watch.click(dlg.locator(".query-btn-primary"))
        confirm_box(ctx, "提交关账")
    dlg.wait_for(state="hidden", timeout=15000)
    header.get_by_text("关账审批中", exact=True).wait_for(state="visible", timeout=30000)

    pace(ctx, "审核通过：填写审批意见")
    ctx.watch.click(header.get_by_role("button", name="审核", exact=True))
    dlg.wait_for(state="visible", timeout=15000)
    ctx.watch.fill(dlg.locator("textarea"), "演示审批通过")
    with page.expect_response(lambda r: "/processingStatement/close/approve" in r.url and r.status == 200):
        ctx.watch.click(dlg.locator(".query-btn-primary"))
        confirm_box(ctx, "确定通过")
    dlg.wait_for(state="hidden", timeout=15000)
    header.get_by_text("已关账", exact=True).wait_for(state="visible", timeout=30000)

    pace(ctx, "操作日志抽屉：展示确认/提交/审批/发票日志")
    with page.expect_response(lambda r: "/log/operlog/treeByBizKey" in r.url and r.status == 200):
        ctx.watch.click(header.get_by_role("button", name="操作日志", exact=True))
    drawer = page.locator(".biz-key-oper-log-drawer.open")
    drawer.wait_for(state="visible", timeout=15000)
    dtext = drawer.inner_text()
    for kw in ("确认对账", "提交关账", "关账审批通过"):
        assert kw in dtext, f"操作日志缺少 {kw}: {dtext[:500]}"
    ctx.watch.click(drawer.locator(".el-drawer__close-btn"))
    drawer.wait_for(state="hidden", timeout=15000)

    pace(ctx, "返回对账单列表")
    with page.expect_response(lambda r: "/oms/processingStatement/list" in r.url and r.status == 200):
        ctx.watch.click(header.get_by_role("button", name="返回对账单列表", exact=True))
    wait_list_loaded(page)
    click_reset(ctx)
    return {}


def run_batch_upload_b(ctx):
    page = ctx.page
    st = load_state()
    B = st["B"]
    files_dir = Path(st["filesDir"])
    wait_list_loaded(page)
    pace(ctx, "批量上传附件：上传并自动确认对账")
    search_by_keyword(ctx, B["statementNo"])
    row_b = row(page, B["statementNo"])
    row_b.wait_for(state="visible", timeout=30000)

    click_toolbar(ctx, "批量上传附件")
    modal = page.locator(".statement-batch-upload-modal")
    modal.wait_for(state="visible", timeout=15000)
    modal.locator("input[type=file]").set_input_files(str(files_dir / f"{B['statementNo']}-batch_annex.txt"))
    confirm_label = modal.locator(".statement-batch-check").filter(has_text="自动确认")
    cb = confirm_label.locator("input[type=checkbox]")
    if not cb.is_checked():
        ctx.watch.check(cb)
    with page.expect_response(lambda r: "/attachment/batchUpload" in r.url and r.status == 200):
        ctx.watch.click(modal.locator(".standard-modal-footer .query-btn-primary"))
    result = modal.locator(".statement-batch-result")
    result.wait_for(state="visible", timeout=30000)
    rtext = result.inner_text()
    assert "成功 1 个，失败 0 个" in rtext and B["statementNo"] in rtext, f"批量附件结果异常: {rtext}"
    ctx.watch.click(modal.locator(".standard-modal-footer button").filter(has_text="关闭"))
    modal.wait_for(state="hidden", timeout=15000)
    row_b = row(page, B["statementNo"])
    row_b.get_by_text("已对账", exact=True).wait_for(state="visible", timeout=30000)
    assert "已上传" in row_b.inner_text(), f"自动确认/附件状态未刷新: {row_b.inner_text()}"

    pace(ctx, "批量上传发票：上传后主表已开票")
    click_toolbar(ctx, "批量上传发票")
    modal.wait_for(state="visible", timeout=15000)
    modal.locator("input[type=file]").set_input_files(str(files_dir / f"{B['statementNo']}-batch_inv.png"))
    with page.expect_response(lambda r: "/invoice/batchUpload" in r.url and r.status == 200):
        ctx.watch.click(modal.locator(".standard-modal-footer .query-btn-primary"))
    result = modal.locator(".statement-batch-result")
    result.wait_for(state="visible", timeout=30000)
    rtext = result.inner_text()
    assert "成功 1 个，失败 0 个" in rtext and B["statementNo"] in rtext, f"批量发票结果异常: {rtext}"
    ctx.watch.click(modal.locator(".standard-modal-footer button").filter(has_text="关闭"))
    modal.wait_for(state="hidden", timeout=15000)
    row_b = row(page, B["statementNo"])
    row_b.get_by_text("已开票", exact=True).wait_for(state="visible", timeout=30000)

    pace(ctx, "批量上传附件部分失败：合法文件 + 不存在对账单号前缀")
    click_toolbar(ctx, "批量上传附件")
    modal.wait_for(state="visible", timeout=15000)
    modal.locator("input[type=file]").set_input_files([
        str(files_dir / f"{B['statementNo']}-batch_annex2.txt"),
        str(files_dir / "UNKNOWN999-batch_bad.txt"),
    ])
    with page.expect_response(lambda r: "/attachment/batchUpload" in r.url and r.status == 200):
        ctx.watch.click(modal.locator(".standard-modal-footer .query-btn-primary"))
    result = modal.locator(".statement-batch-result")
    result.wait_for(state="visible", timeout=30000)
    rtext = result.inner_text()
    assert "成功 1 个，失败 1 个" in rtext and "UNKNOWN999-batch_bad.txt" in rtext \
        and "系统不存在" in rtext, f"批量附件部分失败展示异常: {rtext}"
    ctx.watch.click(modal.locator(".standard-modal-footer button").filter(has_text="关闭"))
    modal.wait_for(state="hidden", timeout=15000)

    open_toolbar_maintenance_b(ctx)
    return {}


def open_toolbar_maintenance_b(ctx):
    page = ctx.page
    st = load_state()
    B = st["B"]
    wait_list_loaded(page)
    search_by_keyword(ctx, B["statementNo"])
    row_b = row(page, B["statementNo"])
    row_b.wait_for(state="visible", timeout=30000)
    select_only(ctx, page, [B["statementNo"]])
    pace(ctx, "工具栏「附件」维护弹窗：查看 B 的附件列表")
    click_toolbar(ctx, "附件")
    att_modal = page.locator(".statement-attachment-modal")
    att_modal.wait_for(state="visible", timeout=15000)
    att_modal.locator("table.statement-attachment-table tbody tr").filter(
        has_text=f"{B['statementNo']}-batch_annex.txt").first.wait_for(state="visible", timeout=15000)
    atext = att_modal.inner_text()
    assert f"{B['statementNo']}-batch_annex.txt" in atext, f"附件弹窗未展示 B 附件: {atext[:300]}"
    ctx.watch.click(att_modal.locator(".standard-modal-footer button").filter(has_text="关闭"))
    att_modal.wait_for(state="hidden", timeout=15000)

    pace(ctx, "工具栏「发票」维护弹窗：查看 B 的发票列表")
    click_toolbar(ctx, "发票")
    inv_modal = page.locator(".statement-invoice-modal")
    inv_modal.wait_for(state="visible", timeout=15000)
    inv_modal.locator("table.statement-invoice-table tbody tr").filter(
        has_text="batch_inv").first.wait_for(state="visible", timeout=15000)
    itext = inv_modal.inner_text()
    assert "batch_inv" in itext or B["statementNo"] in itext, f"发票弹窗未展示 B 发票: {itext[:300]}"
    ctx.watch.click(inv_modal.locator(".standard-modal-footer button").filter(has_text="关闭"))
    inv_modal.wait_for(state="hidden", timeout=15000)

    click_reset(ctx)
    return {}


def run_batch_workflow_void(ctx):
    page = ctx.page
    st = load_state()
    A, C, D, E, F, G = st["A"], st["C"], st["D"], st["E"], st["F"], st["G"]
    wait_list_loaded(page)

    pace(ctx, "批量确认对账：勾选 C、D 并确认")
    search_by_keyword(ctx, f"{C['statementNo']},{D['statementNo']}")
    rows = page.locator(f"{LIST_TABLE} table tbody tr")
    assert rows.count() == 2, f"C/D 搜索应返回 2 行: {rows.count()}"
    select_only(ctx, page, [C["statementNo"], D["statementNo"]])
    click_toolbar(ctx, "确认对账")
    with page.expect_response(lambda r: "/processingStatement/confirm" in r.url and r.status == 200):
        confirm_box(ctx, "确定对勾选的 2 张对账单执行「确认对账」")
    for no in (C["statementNo"], D["statementNo"]):
        row(page, no).get_by_text("已对账", exact=True).wait_for(state="visible", timeout=30000)

    pace(ctx, "批量提交关账：勾选 C、D 并提交")
    select_only(ctx, page, [C["statementNo"], D["statementNo"]])
    click_toolbar(ctx, "提交关账")
    dlg = page.locator(".statement-close-approve-modal")
    dlg.wait_for(state="visible", timeout=15000)
    dtext = dlg.inner_text()
    assert C["statementNo"] in dtext and D["statementNo"] in dtext and "2" in dtext, dtext
    with page.expect_response(lambda r: "/processingStatement/submit" in r.url and r.status == 200):
        ctx.watch.click(dlg.locator(".query-btn-primary"))
        confirm_box(ctx, "确定对勾选的 2 张对账单执行「提交关账」")
    dlg.wait_for(state="hidden", timeout=15000)
    for no in (C["statementNo"], D["statementNo"]):
        row(page, no).get_by_text("关账审批中", exact=True).wait_for(state="visible", timeout=30000)

    pace(ctx, "审核驳回 C")
    open_row_action(ctx, C["statementNo"], "审核")
    dlg.wait_for(state="visible", timeout=15000)
    ctx.watch.fill(dlg.locator("textarea"), "演示驳回")
    with page.expect_response(lambda r: "/close/approve" in r.url and r.status == 200):
        ctx.watch.click(dlg.locator(".query-btn-danger"))
        confirm_box(ctx, "确定驳回")
    dlg.wait_for(state="hidden", timeout=15000)
    row(page, C["statementNo"]).get_by_text("关账审批驳回", exact=True).wait_for(state="visible", timeout=30000)

    pace(ctx, "工具栏「重新提交」：C 驳回后重新提交关账")
    select_only(ctx, page, [C["statementNo"]])
    click_toolbar(ctx, "重新提交")
    dlg.wait_for(state="visible", timeout=15000)
    with page.expect_response(lambda r: "/processingStatement/resubmit" in r.url and r.status == 200):
        ctx.watch.click(dlg.locator(".query-btn-primary"))
        confirm_box(ctx, "重新提交关账")
    dlg.wait_for(state="hidden", timeout=15000)
    row(page, C["statementNo"]).get_by_text("关账审批中", exact=True).wait_for(state="visible", timeout=30000)

    pace(ctx, "审核通过 C")
    open_row_action(ctx, C["statementNo"], "审核")
    dlg.wait_for(state="visible", timeout=15000)
    ctx.watch.fill(dlg.locator("textarea"), "演示通过")
    with page.expect_response(lambda r: "/close/approve" in r.url and r.status == 200):
        ctx.watch.click(dlg.locator(".query-btn-primary"))
        confirm_box(ctx, "确定通过")
    dlg.wait_for(state="hidden", timeout=15000)
    row(page, C["statementNo"]).get_by_text("已关账", exact=True).wait_for(state="visible", timeout=30000)

    pace(ctx, "审核通过 D")
    open_row_action(ctx, D["statementNo"], "审核")
    dlg.wait_for(state="visible", timeout=15000)
    with page.expect_response(lambda r: "/close/approve" in r.url and r.status == 200):
        ctx.watch.click(dlg.locator(".query-btn-primary"))
        confirm_box(ctx, "确定通过")
    dlg.wait_for(state="hidden", timeout=15000)
    row(page, D["statementNo"]).get_by_text("已关账", exact=True).wait_for(state="visible", timeout=30000)

    pace(ctx, "按对账状态筛选：已关账（A/C/D）")
    click_reset(ctx)
    field = page.locator(".filter-field").filter(has_text="对账状态").first
    ctx.watch.click(field.locator(".el-select"))
    option = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(has_text="已关账").first
    option.wait_for(state="visible", timeout=10000)
    ctx.watch.click(option)
    click_search(ctx)
    page.locator(".query-chip").filter(has_text="对账状态：已关账").wait_for(state="visible", timeout=15000)
    rows = page.locator(f"{LIST_TABLE} table tbody tr")
    assert rows.count() >= 1, "已关账筛选无数据"
    texts = [rows.nth(i).inner_text() for i in range(rows.count())]
    assert all("已关账" in t for t in texts), texts[:3]
    assert all(any(no in t for t in texts) for no in (A["statementNo"], C["statementNo"], D["statementNo"])), texts
    click_reset(ctx)
    wait_list_loaded(page)

    pace(ctx, "行内作废 E；批量勾选作废 F、G")
    search_by_keyword(ctx, f"{E['statementNo']},{F['statementNo']},{G['statementNo']}")
    assert page.locator(f"{LIST_TABLE} table tbody tr").count() == 3
    open_row_action(ctx, E["statementNo"], "作废")
    with page.expect_response(lambda r: "/processingStatement/void" in r.url and r.status == 200):
        confirm_box(ctx, "执行「作废」")
    row(page, E["statementNo"]).get_by_text("已作废", exact=True).wait_for(state="visible", timeout=30000)
    select_only(ctx, page, [F["statementNo"], G["statementNo"]])
    click_toolbar(ctx, "作废")
    with page.expect_response(lambda r: "/processingStatement/void" in r.url and r.status == 200):
        confirm_box(ctx, "确定对勾选的 2 张对账单执行「作废」")
    for no in (F["statementNo"], G["statementNo"]):
        row(page, no).get_by_text("已作废", exact=True).wait_for(state="visible", timeout=30000)

    pace(ctx, "工具栏「日志」：查看 A 的操作日志")
    search_by_keyword(ctx, A["statementNo"])
    row_a = row(page, A["statementNo"])
    row_a.wait_for(state="visible", timeout=30000)
    select_only(ctx, page, [A["statementNo"]])
    with page.expect_response(lambda r: "/log/operlog/treeByBizKey" in r.url and r.status == 200):
        click_toolbar(ctx, "日志")
    drawer = page.locator(".biz-key-oper-log-drawer.open")
    drawer.wait_for(state="visible", timeout=15000)
    dtext = drawer.inner_text()
    for kw in ("确认对账", "提交关账", "关账审批通过"):
        assert kw in dtext, f"工具栏日志缺少 {kw}: {dtext[:500]}"
    ctx.watch.click(drawer.locator(".el-drawer__close-btn"))
    drawer.wait_for(state="hidden", timeout=15000)
    click_reset(ctx)
    return {}


def run_import_submit(ctx):
    page = ctx.page
    st = load_state()
    files_dir = Path(st["filesDir"])
    wait_list_loaded(page)
    pace(ctx, "导入弹窗：选择 2026-12、费用主体，上传 Excel 并提交导入")
    click_toolbar(ctx, "导入")
    dlg = page.locator(".statement-import-modal")
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator(".statement-import-upload").wait_for(state="visible", timeout=15000)

    month_input = dlg.locator(".statement-import-grid .el-date-editor input").first
    month_input.scroll_into_view_if_needed()
    ctx.watch.click(month_input)
    panel = page.locator(".el-picker-panel:visible").last
    panel.wait_for(state="visible", timeout=10000)
    cell = panel.locator("td[aria-label='12 月']").first
    if cell.count() == 0:
        cell = panel.locator("td").filter(has_text="十二月").first
    cell.wait_for(state="visible", timeout=10000)
    cell.dispatch_event("click")
    page.wait_for_timeout(300)
    assert month_input.input_value() == "2026-12", f"月份选择未生效: {month_input.input_value()!r}"

    company_field = dlg.locator(".modal-field").filter(has_text="费用主体").first
    ctx.watch.click(company_field.locator(".el-select"))
    opt = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(
        has_text="厦门和新国际贸易有限公司").first
    opt.wait_for(state="visible", timeout=10000)
    try:
        ctx.watch.click(opt, timeout=3000)
    except Exception:
        opt.dispatch_event("click")
    page.wait_for_timeout(200)

    dlg.locator("input[type=file]").set_input_files(str(files_dir / "demo_import.xlsx"))
    with page.expect_response(lambda r: "/processingStatement/import" in r.url and r.status == 200) as resp_info:
        ctx.watch.click(dlg.locator(".standard-modal-footer .query-btn-primary"))
    payload = resp_info.value.json()
    assert payload.get("code") == 200 and (payload.get("data") or {}).get("successCount") == 1, payload
    new_bill_no = ((payload.get("data") or {}).get("billNos") or [None])[0]
    assert new_bill_no and re.fullmatch(r"CPS\d{11}", new_bill_no), new_bill_no
    result = dlg.locator(".statement-import-result")
    result.wait_for(state="visible", timeout=30000)
    rtext = result.inner_text()
    assert new_bill_no in rtext, f"导入结果未展示新单号 {new_bill_no}: {rtext}"
    pace(ctx, f"导入结果展示新对账单号 {new_bill_no}")
    ctx.watch.click(dlg.locator(".standard-modal-footer button").filter(has_text="完成"))
    dlg.wait_for(state="hidden", timeout=15000)
    row(page, new_bill_no).wait_for(state="visible", timeout=30000)
    return {}


def run_exports(ctx):
    page = ctx.page
    st = load_state()
    A, B = st["A"], st["B"]
    wait_list_loaded(page)

    def open_export_menu():
        btn = page.locator(f"{LIST_TABLE} .toolbar-action-btn-dropdown").first
        ctx.watch.click(btn)
        menu = page.locator(".el-dropdown-menu:visible")
        menu.wait_for(state="visible", timeout=10000)
        return menu

    pace(ctx, "导出对账单信息（22 列异步任务）")
    search_by_keyword(ctx, f"{A['statementNo']},{B['statementNo']}")
    menu = open_export_menu()
    item = menu.locator(".el-dropdown-menu__item").filter(has_text="导出对账单信息").first
    item.wait_for(state="visible", timeout=10000)
    with page.expect_response(lambda r: "/oms/processingStatement/export" in r.url and r.status == 200):
        ctx.watch.click(item)
    dlg = page.locator(".user-task-progress-dialog")
    dlg.wait_for(state="visible", timeout=15000)
    assert "委外对账单信息" in dlg.inner_text() or "导出" in dlg.inner_text()
    pace(ctx, "导出任务进度弹窗：对账单信息")
    dlg.get_by_role("button", name="关闭", exact=True).wait_for(state="visible", timeout=30000)
    ctx.watch.click(dlg.get_by_role("button", name="关闭", exact=True))
    dlg.wait_for(state="hidden", timeout=15000)

    pace(ctx, "导出对账明细（26 列，首行含汇总行）")
    menu = open_export_menu()
    item = menu.locator(".el-dropdown-menu__item").filter(has_text="导出对账明细").first
    item.wait_for(state="visible", timeout=10000)
    with page.expect_response(lambda r: "/oms/processingStatement/export" in r.url and r.status == 200):
        ctx.watch.click(item)
    dlg = page.locator(".user-task-progress-dialog")
    dlg.wait_for(state="visible", timeout=15000)
    assert "委外加工对账单明细" in dlg.inner_text() or "导出" in dlg.inner_text()
    dlg.get_by_role("button", name="关闭", exact=True).wait_for(state="visible", timeout=30000)
    ctx.watch.click(dlg.get_by_role("button", name="关闭", exact=True))
    dlg.wait_for(state="hidden", timeout=15000)

    pace(ctx, "下载发票原文件 ZIP（按条件筛选 B）")
    search_by_keyword(ctx, B["statementNo"])
    menu = open_export_menu()
    item = menu.locator(".el-dropdown-menu__item").filter(has_text="下载发票原文件").first
    item.wait_for(state="visible", timeout=10000)
    with page.expect_response(lambda r: "/oms/processingStatement/export/invoice" in r.url and r.status == 200):
        with page.expect_download(timeout=30000) as dl_info:
            ctx.watch.click(item)
    download = dl_info.value
    fname = download.suggested_filename
    dpath = download.path()
    assert fname.lower().endswith(".zip") and dpath and os.path.getsize(dpath) > 0, (fname, dpath)
    info(ctx, f"发票 ZIP 下载成功: {fname} ({os.path.getsize(dpath)} bytes)")
    pace(ctx, f"发票 ZIP 已下载：{fname}")

    pace(ctx, "下载附件原文件 ZIP（按条件筛选 B）")
    menu = open_export_menu()
    item = menu.locator(".el-dropdown-menu__item").filter(has_text="下载附件原文件").first
    item.wait_for(state="visible", timeout=10000)
    with page.expect_response(lambda r: "/oms/processingStatement/export/attachment" in r.url and r.status == 200):
        with page.expect_download(timeout=30000) as dl_info2:
            ctx.watch.click(item)
    download2 = dl_info2.value
    fname2 = download2.suggested_filename
    dpath2 = download2.path()
    assert fname2.lower().endswith(".zip") and dpath2 and os.path.getsize(dpath2) > 0, (fname2, dpath2)
    info(ctx, f"附件 ZIP 下载成功: {fname2} ({os.path.getsize(dpath2)} bytes)")
    pace(ctx, f"附件 ZIP 已下载：{fname2}")
    click_reset(ctx)
    pace(ctx, "演示结束：委外加工对账单全部功能点演示完成")
    return {}
