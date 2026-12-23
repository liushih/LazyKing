"""B2D 补拣重检：页面操作演示（弹窗/页面点击，关键数据用 ctx.watch.highlight 框出）。

场景：TTS261130001006 / 出库 WOS26120401006 / 包裹 BO20261204001017 / 加工单 JGN202612041010?
以 DB 实时查询为准，不写死 QA2 单号。
"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from probe_step import fetch_all


def _v(ctx, key, default=None):
    return ctx.vars.get(key) or default


def _row(page, text):
    row = page.locator("table tbody tr").filter(has_text=text).first
    row.wait_for(state="visible", timeout=60000)
    return row


def _cell(row, text, exact=False):
    if exact:
        return row.locator(f"td:text-is('{text}')").first
    return row.locator("td").filter(has_text=text).first


def _filter_pick(page, pick_no):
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
    page.get_by_placeholder("请输入拣货单号").fill(pick_no)
    with page.expect_response(lambda r: "/wms/pickList/list" in r.url, timeout=20000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    return _row(page, pick_no)


def repick_pick(ctx):
    """拣货列表：更多→拣货→（等明细加载）按待拣数填数→保存，全部拣完单据自动完成。"""
    page = ctx.page
    pick_no = _v(ctx, "pick_no")
    page.goto(ctx.vars["BASE_URL"] + "/wms/outboundOps/pickingList")
    page.wait_for_load_state("domcontentloaded")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=60000)
    row = _filter_pick(page, pick_no)
    ctx.watch.highlight(row, f"补拣拣货单 {pick_no}")
    ctx.watch.pace("补拣单：本轮实拣 6 件")
    row.get_by_role("button", name="更多", exact=True).first.click()
    item = page.locator(".row-action-menu:visible").get_by_role("button", name="拣货", exact=True).first
    item.wait_for(state="visible", timeout=10000)
    item.click()
    dlg = page.locator(".picking-task-dialog:visible")
    dlg.wait_for(state="visible", timeout=20000)
    dlg.locator(".el-loading-mask").wait_for(state="hidden", timeout=60000)
    inputs = dlg.locator("input.el-input__inner[type=number]")
    inputs.first.wait_for(state="visible", timeout=60000)
    for i in range(inputs.count()):
        it = inputs.nth(i)
        try:
            if not it.is_visible():
                continue
            value = it.input_value()
            if value:
                it.fill(value)
        except Exception:
            continue
    page.wait_for_timeout(500)
    summary = dlg.locator(".picking-task-summary").first
    ctx.watch.highlight(summary, "本次拣货数 = 待拣 6 件")
    ctx.watch.pace("填本次拣货数")
    with page.expect_response(lambda r: "/pickList/savePick" in r.url, timeout=60000) as info:
        ctx.watch.click(dlg.get_by_role("button", name="保存", exact=True))
    payload = info.value.json()
    print("savePick:", payload)
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"拣货保存失败：{payload}")
    dlg.wait_for(state="hidden", timeout=30000)
    ctx.watch.pace("拣齐即完成，触发补拣重检")
    return {}


def qa2_new_list(ctx):
    """包裹质检列表：定位补拣完成后自动生成的待分配 QA2，框关键字段。"""
    page = ctx.page
    out_no = _v(ctx, "out_no")
    rows = fetch_all(
        "hexin_oms",
        "select id, qc_order_no, status, order_qty from oms_qc_inspection "
        "where source_doc_no=%s and status='pkg_to_assign' order by id desc", (out_no,))
    if not rows:
        raise RuntimeError(f"{out_no} 没有待分配质检单")
    qc_id, qc_no, _, qty = rows[0]
    page.goto(ctx.vars["BASE_URL"] + "/purchase/qc/packageQc")
    page.wait_for_load_state("domcontentloaded")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=60000)
    ctx.watch.pace("补拣完成后刷新质检列表")
    row = _row(page, qc_no)
    ctx.watch.highlight(row, f"自动生成的补拣重检单 {qc_no}")
    ctx.watch.pace("无需人工通知，直接出现在待分配")
    ctx.watch.highlight(_cell(row, qc_no), "质检单号")
    ctx.watch.highlight(_cell(row, "加工前"), "检验类型：加工前")
    ctx.watch.highlight(_cell(row, "待分配"), "状态：待分配")
    ctx.watch.highlight(_cell(row, str(qty), exact=True), f"数量 = 本轮实拣 {qty}")
    ctx.watch.pace("数量取本轮实拣数")
    pkg = fetch_all("hexin_oms",
                    "select package_no from oms_package_qc_package where inspection_id=%s limit 1", (qc_id,))
    pkg_no = pkg[0][0] if pkg else _v(ctx, "pkg_no")
    if pkg_no:
        ctx.watch.highlight(_cell(row, pkg_no), f"来源包裹 {pkg_no}")
    ctx.watch.pace("来源包裹/出库单")
    ctx.vars["qa2_no"] = qc_no
    ctx.vars["qa2_id"] = str(qc_id)
    return {"qa2_no": qc_no, "qa2_id": str(qc_id)}


def qa2_detail(ctx):
    page = ctx.page
    rows = fetch_all(
        "hexin_oms",
        "select id, qc_order_no from oms_qc_inspection where source_doc_no=%s "
        "and status<>'pkg_completed' order by id desc", (_v(ctx, "out_no"),))
    qc_id, qc_no = rows[0]
    page.goto(ctx.vars["BASE_URL"] + f"/purchase/packageQcChild/detail?id={qc_id}&qcOrderNo={qc_no}")
    page.wait_for_load_state("domcontentloaded")
    page.locator("body:has-text('质检部备注')").wait_for(state="visible", timeout=60000)
    page.locator(f"body:has-text('{qc_no}')").wait_for(state="visible", timeout=60000)
    ctx.watch.pace("质检单详情")
    for text, label in (("检验类型", "检验类型：加工前"), ("来源", "来源：订单"),
                        ("包裹", "来源包裹"), ("订单数量", "订单数量 = 本轮实拣数")):
        item = page.locator(f".el-form-item:has-text('{text}')").last
        ctx.watch.highlight(item, label)
        ctx.watch.pace(label)
    return {}


def _open_b2d_tab(ctx, tab_name, status):
    """切 B2D 出库页签，确认列表请求真的带上了目标状态。"""
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/outbound/outboundB2d")
    page.wait_for_load_state("domcontentloaded")
    page.locator(".picking-plan-status-tabs").wait_for(state="visible", timeout=60000)
    last = None
    for _ in range(6):
        try:
            with page.expect_response(lambda r: "/wms/pickingPlan/list" in r.url, timeout=8000) as info:
                page.locator(".picking-plan-status-tabs .delivery-status-tab").filter(has_text=tab_name).first.click()
            last = info.value.url
            if status in last:
                page.wait_for_timeout(400)
                return
        except Exception:
            pass
        page.wait_for_timeout(800)
    raise RuntimeError(f"切换页签失败 {tab_name}: {last}")


def outbound_qc(ctx):
    page = ctx.page
    out_no = _v(ctx, "out_no")
    rows = fetch_all(
        "hexin_oms",
        "select qc_order_no, status from oms_qc_inspection where source_doc_no=%s order by id", (out_no,))
    pending = [r[0] for r in rows if r[1] != "pkg_completed"]
    _open_b2d_tab(ctx, "核单装箱", "WAIT_CHECK")
    row = _row(page, out_no)
    ctx.watch.highlight(row, f"出库单 {out_no}（核单装箱）")
    ctx.watch.pace("核单装箱列表")
    if pending:
        cell = row.locator("td").filter(has_text=pending[0]).first
        ctx.watch.highlight(cell, "质检列：首检已完成 + 补拣重检待分配")
        ctx.watch.pace(f"{pending[0]} 未完成质检")
    elif rows:
        cell = row.locator("td").filter(has_text=rows[-1][0]).first
        ctx.watch.highlight(cell, f"质检列：{rows[-1][0]} 已完成")
        ctx.watch.pace("质检全部完成")
    return {}


def check_scan_block(ctx):
    """核单称重大屏：按包裹扫描 → 应被质检门禁拦截。"""
    page = ctx.page
    pkg_no = _v(ctx, "pkg_no")
    out_no = _v(ctx, "out_no")
    page.goto(ctx.vars["BASE_URL"] + "/ops/checkTaskScreen")
    page.wait_for_load_state("domcontentloaded")
    page.locator("body:has-text('核单称重任务')").wait_for(state="visible", timeout=60000)
    ctx.watch.pace("核单称重大屏")
    ctx.watch.click(page.get_by_role("button", name="按包裹", exact=True))
    page.wait_for_timeout(800)
    scan = page.locator("input:visible").nth(1)
    ctx.watch.highlight(scan, f"扫描包裹 {pkg_no}")
    ctx.watch.fill(scan, pkg_no)
    ctx.watch.pace("扫描包裹")
    try:
        with page.expect_response(lambda r: "/checkTask/" in r.url, timeout=20000) as info:
            ctx.watch.click(page.get_by_role("button", name="确认扫描", exact=True))
        payload = info.value.json()
        print("scan resp:", payload)
    except Exception as e:
        print("scan no-response:", e)
    page.wait_for_timeout(1500)
    body = page.locator("body").inner_text()
    hit = [ln.strip() for ln in body.splitlines() if "未完成质检" in ln or "质检" in ln]
    print("screen hit:", hit[:8])
    msg = page.locator(".el-message:visible, .el-notification:visible").first
    if msg.count() and msg.is_visible():
        ctx.watch.highlight(msg, "被质检门禁拦截")
        ctx.watch.pace("质检未完成，核单被拦")
    else:
        target = page.locator("text=未完成质检").first
        if target.count():
            ctx.watch.highlight(target, "被质检门禁拦截")
            ctx.watch.pace("质检未完成，核单被拦")
    page.screenshot(path=str(Path(ctx.workspace_dir) / "browser" / "probes" / "check-block.png"), full_page=False)
    return {}


def submit_processing(ctx):
    """加工单列表提交加工：release=false 时验证被拦，release=true 时验证放行。"""
    page = ctx.page
    proc_no = _v(ctx, "proc_no")
    release = str(ctx.vars.get("release", "")).lower() in ("1", "true", "yes")
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.wait_for_load_state("domcontentloaded")
    row = _row(page, proc_no)
    ctx.watch.highlight(row, f"加工单 {proc_no}")
    ctx.watch.pace("提交加工")
    row.locator("input.standard-checkbox").first.check()
    page.wait_for_timeout(500)
    ctx.watch.click(page.get_by_role("button", name="提交加工", exact=True).first)
    modal = page.locator("section.standard-modal:visible").filter(has_text="提交加工").first
    modal.wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(800)
    qty_inputs = modal.locator("input.procorder-qty-input")
    for i in range(qty_inputs.count()):
        it = qty_inputs.nth(i)
        value = it.input_value()
        if value:
            it.fill(value)
    page.wait_for_timeout(300)
    ctx.watch.pace("提交加工弹窗")
    if release:
        select = modal.locator(".el-select").first
        ctx.watch.click(select)
        page.wait_for_timeout(500)
        option = page.locator(".el-select-dropdown__item:visible").filter(has_text="程序猿").first
        option.wait_for(state="visible", timeout=10000)
        ctx.watch.click(option)
    with page.expect_response(lambda r: "/wms/processingOrder/submit" in r.url, timeout=60000) as info:
        ctx.watch.click(modal.get_by_role("button", name="确定", exact=True))
    payload = info.value.json()
    print("submit:", payload)
    data = payload.get("data") or {}
    failures = data.get("failures") or []
    if release:
        if failures or not data.get("successIds"):
            raise RuntimeError(f"应放行但失败：{payload}")
        try:
            result = page.locator("section.standard-modal:visible").filter(has_text="操作结果").first
            result.wait_for(state="visible", timeout=8000)
            ctx.watch.highlight(result, "操作结果：提交成功（质检门禁放行）")
        except Exception:
            try:
                row = _row(page, proc_no)
                ctx.watch.highlight(row, "加工单已提交（质检完成，门禁放行）")
            except Exception:
                pass
        ctx.watch.pace("质检完成后放行")
        return {"submitted": data.get("successIds")}
    result = page.locator("section.standard-modal:visible").filter(has_text="操作结果").first
    result.wait_for(state="visible", timeout=30000)
    if not failures:
        raise RuntimeError(f"应被拦但提交成功：{payload}")
    ctx.watch.highlight(result, "操作结果：被加工前质检拦截")
    reason = result.locator("td").filter(has_text="质检").first
    ctx.watch.highlight(reason, "失败原因：加工前质检未完成")
    ctx.watch.pace("核单/提交加工都要求质检完成")
    return {}


def processing_row(ctx):
    page = ctx.page
    proc_no = _v(ctx, "proc_no")
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.wait_for_load_state("domcontentloaded")
    row = _row(page, proc_no)
    ctx.watch.highlight(row, f"加工单 {proc_no}")
    ctx.watch.pace("质检放行后：提交 → 回货 → 加工完成")
    return {}


def shipped_row(ctx):
    page = ctx.page
    out_no = _v(ctx, "out_no")
    _open_b2d_tab(ctx, "待发货", "WAIT_SEND")
    row = _row(page, out_no)
    ctx.watch.highlight(row, f"出库单 {out_no} 已通过核单 → 待发货")
    ctx.watch.pace("核单放行")
    return {}


def submit_probe(ctx):
    page = ctx.page
    proc_no = _v(ctx, "proc_no")
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.wait_for_load_state("domcontentloaded")
    row = _row(page, proc_no)
    row.locator("input.standard-checkbox").first.check()
    page.wait_for_timeout(600)
    btn = page.get_by_role("button", name="提交加工", exact=True).first
    print("submit btn visible/enabled:", btn.is_visible(), btn.is_enabled())
    btn.click()
    modal = page.locator("section.standard-modal:visible").filter(has_text="提交加工").first
    modal.wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(1500)
    print("modal html:", modal.evaluate("e => e.outerHTML.slice(0, 4000)"))
    print("buttons:", modal.locator("button").evaluate_all("els => els.map(e => [e.innerText.trim(), e.disabled])"))
    page.keyboard.press("Escape")
    return {}


def submit_probe2(ctx):
    page = ctx.page
    proc_no = _v(ctx, "proc_no")
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.wait_for_load_state("domcontentloaded")
    row = _row(page, proc_no)
    row.locator("input.standard-checkbox").first.check()
    page.wait_for_timeout(600)
    page.get_by_role("button", name="提交加工", exact=True).first.click()
    modal = page.locator("section.standard-modal:visible").filter(has_text="提交加工").first
    modal.wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(1200)
    qty = modal.locator("input.procorder-qty-input").first
    print("qty value before:", qty.input_value())
    qty.fill("20")
    page.wait_for_timeout(300)
    print("total:", modal.locator(".procorder-action-total").inner_text())
    seen = []
    page.on("request", lambda r: seen.append(r.url) if "processingOrder" in r.url else None)
    modal.get_by_role("button", name="确定", exact=True).click()
    page.wait_for_timeout(3000)
    print("requests:", seen)
    print("messages:", [t.strip()[:200] for t in page.locator(".el-message:visible, .el-notification:visible").all_inner_texts()])
    print("modals:", [t.strip()[:300] for t in page.locator("section.standard-modal:visible").all_inner_texts()])
    return {}


# ---------- 演示辅助：质检单关键字段高亮（只读，失败不阻断流程） ----------

def _qc_by_no(qc_no):
    rows = fetch_all(
        "hexin_oms",
        "select id, qc_order_no, status, order_qty, inspection_category, source_doc_no "
        "from oms_qc_inspection where qc_order_no=%s", (qc_no,))
    return rows[0] if rows else None


def qc_hl_row(ctx):
    page = ctx.page
    qc_no = _v(ctx, "qc_no")
    info = _qc_by_no(qc_no)
    try:
        row = _row(page, qc_no)
        qty = info[3] if info else ""
        ctx.watch.highlight(row, f"补拣重检单 {qc_no}（自动生成）")
        ctx.watch.highlight(_cell(row, qc_no), "质检单号")
        if qty != "":
            ctx.watch.highlight(_cell(row, str(qty), exact=True), f"数量 = 本轮实拣 {qty}")
        ctx.watch.pace("待分配")
    except Exception as e:
        print("qc_hl_row skipped:", e)
    return {}


def qc_hl_detail(ctx):
    page = ctx.page
    qc_no = _v(ctx, "qc_no")
    info = _qc_by_no(qc_no)
    try:
        ctx.watch.highlight(page.locator(f"text={qc_no}").first, f"质检单 {qc_no}")
        if info:
            ctx.watch.highlight(page.locator(".el-form-item:has-text('来源')").last,
                                f"来源：{info[5]}（出库单）")
            ctx.watch.highlight(page.locator(".el-form-item:has-text('订单数量')").last,
                                f"数量 = {info[3]}")
        ctx.watch.pace("分配质检员")
    except Exception as e:
        print("qc_hl_detail skipped:", e)
    return {}


def qc_hl_assigned(ctx):
    page = ctx.page
    try:
        ctx.watch.highlight(page.locator("text=待执行").first, "已分配 → 待执行")
        ctx.watch.pace("分配完成")
    except Exception as e:
        print("qc_hl_assigned skipped:", e)
    return {}


def qc_hl_exec(ctx):
    page = ctx.page
    qc_no = _v(ctx, "qc_no")
    info = _qc_by_no(qc_no)
    try:
        ctx.watch.highlight(page.get_by_role("button", name="提交结果", exact=True).first,
                            "提交质检结果")
        if info:
            ctx.watch.highlight(page.locator(f"text={info[3]}").last, f"检验数量 {info[3]} 全部合格")
        ctx.watch.pace("质检执行")
    except Exception as e:
        print("qc_hl_exec skipped:", e)
    return {}


def qc_hl_done(ctx):
    page = ctx.page
    qc_no = _v(ctx, "qc_no")
    info = _qc_by_no(qc_no)
    try:
        ctx.watch.highlight(page.locator("text=完成").last, f"质检完成（{info[2] if info else ''}）")
        ctx.watch.pace("质检单已完成")
    except Exception as e:
        print("qc_hl_done skipped:", e)
    return {}


# ---------- 演示：回货登记 / 加工完成（页面操作 + 高亮） ----------

def processing_return(ctx):
    import processing_demo as pd
    page = ctx.page
    proc_no = _v(ctx, "proc_no")
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=60000)
    row = pd._order_row(page, proc_no)
    ctx.watch.highlight(row, f"加工单 {proc_no}（待回货）")
    ctx.watch.pace("回货登记")
    ctx.watch.click(row.get_by_role("button", name="更多", exact=True).first)
    item = page.locator(".row-action-menu:visible").get_by_role("button", name="回货登记", exact=True).first
    item.wait_for(state="visible", timeout=10000)
    ctx.watch.click(item)
    dialog = page.locator("section.standard-modal:visible").filter(has_text="回货").first
    dialog.wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(600)
    pd._fill_dialog_qtys(dialog)
    table = dialog.locator("table.detail-table").first
    ctx.watch.highlight(table, "回货数量按本次可回填满")
    ctx.watch.pace("确认回货")
    with page.expect_response(lambda r: "/processingOrder/return" in r.url, timeout=60000) as info:
        ctx.watch.click(dialog.locator(".standard-modal-footer .query-btn-primary"))
    payload = info.value.json()
    data = payload.get("data") or {}
    if payload.get("code") not in (0, 200) or not data.get("successIds") or data.get("failures"):
        raise RuntimeError(f"回货登记失败：{payload}")
    page.wait_for_timeout(1200)
    ctx.watch.pace("回货登记成功")
    return {}


def processing_finish(ctx):
    import time
    page = ctx.page
    proc_no = _v(ctx, "proc_no")
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=60000)
    row = _row(page, proc_no)
    ctx.watch.highlight(row, f"加工单 {proc_no}")
    ctx.watch.click(row.locator("input.standard-checkbox").first)
    page.wait_for_timeout(500)
    seen = {}

    def _on_response(response):
        if "/processingOrder/finish" in response.url:
            seen["response"] = response

    page.on("response", _on_response)
    try:
        ctx.watch.click(page.locator("button.toolbar-action-btn").filter(has_text="加工完成").first)
        confirmed = False
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if "response" in seen:
                break
            box = page.locator(".el-message-box:visible")
            if not confirmed and box.count():
                ctx.watch.click(page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary"))
                confirmed = True
                continue
            page.wait_for_timeout(100)
    finally:
        page.remove_listener("response", _on_response)
    if "response" not in seen:
        raise RuntimeError("加工完成未返回响应")
    payload = seen["response"].json()
    data = payload.get("data") or {}
    if payload.get("code") not in (0, 200) or (isinstance(data, dict) and data.get("failures")):
        raise RuntimeError(f"加工完成失败：{payload}")
    page.wait_for_timeout(1500)
    ctx.watch.highlight(page.locator("text=已完成").first, "加工单已完成")
    ctx.watch.pace("加工完成")
    return {}


def check_after_scan(ctx):
    """探测核单称重大屏：扫描包裹后出现的称重控件（不确认重量）。"""
    page = ctx.page
    pkg_no = _v(ctx, "pkg_no")
    page.goto(ctx.vars["BASE_URL"] + "/ops/checkTaskScreen")
    page.wait_for_load_state("domcontentloaded")
    page.locator("body:has-text('核单称重任务')").wait_for(state="visible", timeout=60000)
    page.get_by_role("button", name="按包裹", exact=True).click()
    page.wait_for_timeout(800)
    scan = page.locator("input:visible").nth(1)
    print("scan input:", scan.get_attribute("placeholder"), scan.get_attribute("type"))
    scan.fill(pkg_no)
    try:
        with page.expect_response(lambda r: "/checkTask/" in r.url, timeout=20000) as info:
            page.get_by_role("button", name="确认扫描", exact=True).click()
        print("scan resp:", info.value.json())
    except Exception as e:
        print("scan no-response:", e)
    page.wait_for_timeout(2000)
    print("url:", page.url)
    body = [x.strip() for x in page.locator("body").inner_text().splitlines() if x.strip()]
    print("body:", " | ".join(body)[:2500])
    print("inputs:", page.locator("input:visible").evaluate_all("els => els.map(e => [e.placeholder, e.type, e.value, e.className])"))
    print("buttons:", [b.strip() for b in page.locator("button:visible").all_inner_texts() if b.strip()][:50])
    print("rows:", page.locator("table tbody tr").count())
    print("modals:", [t.strip()[:400] for t in page.locator("section.standard-modal:visible, .el-dialog:visible").all_inner_texts()])
    page.screenshot(path=str(Path(ctx.workspace_dir) / "browser" / "probes" / "check-after-scan.png"), full_page=False)
    return {}


def check_weight_confirm(ctx):
    """核单称重大屏：按包裹扫描 → 输入核单重量 → 确认手动重量 → 出库待发货。"""
    import time
    page = ctx.page
    pkg_no = _v(ctx, "pkg_no")
    out_no = _v(ctx, "out_no")
    weight = str(ctx.vars.get("weight") or "0.5")
    page.goto(ctx.vars["BASE_URL"] + "/ops/checkTaskScreen")
    page.wait_for_load_state("domcontentloaded")
    page.locator("body:has-text('核单称重任务')").wait_for(state="visible", timeout=60000)
    ctx.watch.pace("核单称重大屏")
    ctx.watch.click(page.get_by_role("button", name="按包裹", exact=True))
    page.wait_for_timeout(800)
    scan = page.locator("input.scan-input").first
    ctx.watch.highlight(scan, f"扫描包裹 {pkg_no}")
    ctx.watch.fill(scan, pkg_no)
    scan_payload = {}
    for attempt in range(3):
        with page.expect_response(lambda r: "/checkTask/" in r.url, timeout=30000) as info:
            ctx.watch.click(page.get_by_role("button", name="确认扫描", exact=True))
        scan_payload = info.value.json()
        print(f"scan resp(#{attempt + 1}):", scan_payload)
        if scan_payload.get("code") in (0, 200):
            break
        page.wait_for_timeout(3000)
        try:
            scan.fill(pkg_no)
        except Exception:
            pass
    if scan_payload.get("code") not in (0, 200):
        raise RuntimeError(f"扫描包裹失败：{scan_payload}")
    page.wait_for_timeout(1200)
    current = page.locator(f"text=当前包裹 {pkg_no}").first
    try:
        ctx.watch.highlight(current, f"当前包裹 {pkg_no}")
    except Exception:
        pass
    qty_hint = page.locator("text=应核数量").first
    try:
        ctx.watch.highlight(qty_hint, "应核数量 = 出库单数量")
    except Exception:
        pass
    ctx.watch.pace("质检/加工完成后可核单")
    weight_input = page.locator("input.weight-input").first
    weight_input.wait_for(state="visible", timeout=30000)
    ctx.watch.highlight(weight_input, f"核单重量 {weight} kg")
    ctx.watch.fill(weight_input, weight)
    page.wait_for_timeout(400)
    payload = None
    try:
        with page.expect_response(lambda r: "/checkTask/" in r.url, timeout=30000) as info:
            ctx.watch.click(page.get_by_role("button", name="确认手动重量", exact=True))
        payload = info.value.json()
        print("weight resp:", payload)
    except Exception as e:
        print("确认重量无响应，检查二次确认/回车：", e)
        box = page.locator(".el-message-box:visible")
        if box.count():
            try:
                with page.expect_response(lambda r: "/checkTask/" in r.url, timeout=30000) as info2:
                    ctx.watch.click(page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary"))
                payload = info2.value.json()
                print("weight(confirm) resp:", payload)
            except Exception as e2:
                print("二次确认也无响应：", e2)
        else:
            try:
                with page.expect_response(lambda r: "/checkTask/" in r.url, timeout=30000) as info3:
                    weight_input.press("Enter")
                payload = info3.value.json()
                print("weight(enter) resp:", payload)
            except Exception as e3:
                print("回车也无响应：", e3)
    if payload is not None and payload.get("code") not in (0, 200):
        raise RuntimeError(f"确认重量失败：{payload}")
    deadline = time.monotonic() + 30
    status = None
    while time.monotonic() < deadline:
        rows = fetch_all("hexin_wms", "select out_status from wms_order_out where out_no=%s", (out_no,))
        status = rows[0][0] if rows else None
        if status == "WAIT_SEND":
            break
        page.wait_for_timeout(1000)
    if status != "WAIT_SEND":
        raise RuntimeError(f"核单后状态未变：{status}")
    ctx.watch.pace("核单完成 → 待发货")
    return {"out_status": status}
