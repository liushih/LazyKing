"""T-18162 浏览器实测步骤：B2D 出库拣货缺货 + 加工计划/B2D 页面断言。

数据由 t18162_prepare.py 通过正常业务接口生成；本文件只在浏览器里操作与断言。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from probe_step import fetch_all  # noqa: E402


def _probe_path(ctx, name: str) -> Path:
    root = Path(ctx.workspace_dir) / "browser" / "probes"
    root.mkdir(parents=True, exist_ok=True)
    return root / f"t18162-{name}.json"


def _record(ctx, name: str, data: dict) -> None:
    path = _probe_path(ctx, name)
    payload = {}
    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            payload = {}
    payload[data.get("section", "data")] = {**data, "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")


def _shot(ctx, name: str) -> str:
    path = Path(ctx.workspace_dir) / "browser" / "probes" / f"t18162-{name}.png"
    ctx.page.screenshot(path=str(path), full_page=False)
    return str(path)


def _wait_pick_list_page(ctx):
    page = ctx.page
    page.wait_for_load_state("domcontentloaded")
    expand = page.get_by_role("button", name="展开", exact=True)
    expand.first.wait_for(state="visible", timeout=20000)
    if expand.first.is_visible():
        expand.first.click()
    page.locator('label.filter-field[data-query-field-key="outboundOrderNo"] textarea').first.wait_for(
        state="visible", timeout=20000
    )


def _fill_pick_filter(ctx, out_no: str, expect_list: bool = True):
    page = ctx.page
    expand = page.get_by_role("button", name="展开", exact=True)
    try:
        if expand.count() and expand.first.is_visible():
            expand.first.click()
    except Exception:
        pass
    field = page.locator('label.filter-field[data-query-field-key="outboundOrderNo"] textarea').first
    field.fill(out_no)
    if expect_list:
        with page.expect_response(lambda r: "/wms/pickList/list" in r.url, timeout=30000):
            page.get_by_role("button", name="搜索", exact=True).last.click()
    else:
        page.get_by_role("button", name="搜索", exact=True).last.click()


def pick_shortage(ctx) -> dict:
    """拣货列表：按出库单号筛选 → 更多 → 拣货 → 少拣 → 保存并拣货完成 → 确认缺货。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    pick_qty = int(ctx.vars["pick_qty"])
    _wait_pick_list_page(ctx)
    _fill_pick_filter(ctx, out_no)
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=30000)
    row.get_by_role("button", name="更多", exact=True).click()
    menu = page.locator(".row-action-menu:visible").first
    menu.wait_for(state="visible", timeout=10000)
    menu.get_by_role("button", name="拣货", exact=True).first.click()
    dialog = page.locator(".picking-task-dialog:visible").first
    dialog.wait_for(state="visible", timeout=30000)
    inp = dialog.locator(".picking-task-table .el-input-number input, input[type=number]").first
    inp.fill(str(pick_qty))
    inp.press("Tab")
    dialog.get_by_role("button", name="保存并拣货完成", exact=True).click()
    box = page.locator(".el-message-box:visible").first
    box.wait_for(state="visible", timeout=20000)
    confirm_text = box.inner_text()
    with page.expect_response(lambda r: "/wms/pickList/" in r.url and r.request.method == "POST", timeout=60000) as info:
        box.get_by_role("button", name="确定", exact=True).last.click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"保存并拣货完成失败：{json.dumps(payload, ensure_ascii=False)[:400]}")
    page.locator(".el-message").filter(has_text="已保存并拣货完成").first.wait_for(state="visible", timeout=20000)
    shot = _shot(ctx, f"after-pick-{out_no}")
    _record(ctx, "run", {
        "section": "pick",
        "out_no": out_no,
        "pick_qty": pick_qty,
        "confirm_text": confirm_text,
        "response": payload,
        "screenshot": shot,
    })
    return {"confirm_text": confirm_text[:200]}


def db_after_shortage(ctx) -> dict:
    """缺货后落库核对：B2D 出库缺货异常、计划回加工中并记原料缺口、未转数 2。"""
    out_no = ctx.vars["sale_out_no"]
    plan_id = int(ctx.vars["plan_id"])
    out = fetch_all("hexin_wms", "select id, out_no, out_status from wms_order_out where out_no=%s", (out_no,))
    if not out:
        raise RuntimeError(f"出库单不存在：{out_no}")
    out_id, _, out_status = out[0]
    pick = fetch_all(
        "hexin_wms",
        "select o.picking_order_no, o.picking_status, o.total_qty, o.actual_picked_qty "
        "from wms_picking_order o where o.picking_order_no=(select picking_order_no from wms_picking_plan "
        "where outbound_order_no=%s and del_flag='0' limit 1)",
        (out_no,),
    )
    detail = fetch_all(
        "hexin_wms",
        "select picking_sku, operation_qty, picked_qty, lack_qty, picking_status "
        "from wms_picking_detail where outbound_order_no=%s and del_flag='0' order by id",
        (out_no,),
    )
    plan = fetch_all("hexin_wms", "select id, plan_no, status from wms_processing_plan where id=%s", (plan_id,))
    line = fetch_all(
        "hexin_wms",
        "select sku, processed_sku, plan_qty, finished_qty, transferred_qty, outbound_qty, occupied_qty, "
        "lack_qty, audit_lack_qty from wms_processing_plan_line where plan_id=%s and del_flag='0' order by line_sort",
        (plan_id,),
    )
    if out_status != "LACK_ERROR":
        raise RuntimeError(f"B2D 出库单状态不是缺货异常：{out_status}")
    if not detail or int(detail[0][2] or 0) != int(ctx.vars["pick_qty"]):
        raise RuntimeError(f"拣货明细实拣数不符：{detail}")
    if int(detail[0][3] or 0) != int(ctx.vars["qty"]) - int(ctx.vars["pick_qty"]):
        raise RuntimeError(f"拣货明细缺货数不符：{detail}")
    if not plan or plan[0][2] != "PROCESSING":
        raise RuntimeError(f"加工计划状态未回加工中：{plan}")
    if not line:
        raise RuntimeError("加工计划行为空")
    sku, processed_sku, plan_qty, finished_qty, transferred_qty, outbound_qty, occupied_qty, lack_qty, audit_lack_qty = line[0]
    if int(plan_qty) != int(ctx.vars["qty"]) or int(finished_qty) != int(ctx.vars["qty"]):
        raise RuntimeError(f"计划数/完工数不应变化：plan={plan_qty} finished={finished_qty}")
    if int(lack_qty or 0) != int(ctx.vars["qty"]) - int(ctx.vars["pick_qty"]):
        raise RuntimeError(f"计划原料缺货数不符：{lack_qty}")
    if int(audit_lack_qty or 0) != int(lack_qty or 0):
        raise RuntimeError(f"计划审核缺货数与缺货不一致：audit={audit_lack_qty} lack={lack_qty}")
    data = {
        "section": "db_after_shortage",
        "out_no": out_no,
        "out_status": out_status,
        "pick": pick,
        "detail": detail,
        "plan": plan,
        "plan_line": line,
    }
    _record(ctx, "run", data)
    return {"out_status": out_status, "plan_status": plan[0][2], "lack_qty": lack_qty}


def verify_plan_ui(ctx) -> dict:
    """加工计划列表与详情：状态回加工中、未转仓 2、计划/完工/已出库不变，非流水异常。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    qty = int(ctx.vars["qty"])
    lack = qty - int(ctx.vars["pick_qty"])
    page.wait_for_load_state("domcontentloaded")
    field = page.locator("label.filter-field").filter(has_text="计划单号").first
    field.locator("input").fill(plan_no)
    with page.expect_response(lambda r: "/processingPlan/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=plan_no).first
    row.wait_for(state="visible", timeout=30000)
    row_text = row.inner_text()
    if "加工中" not in row_text:
        raise RuntimeError(f"加工计划列表状态不是加工中：{row_text[:400]}")
    if "流水异常" in row_text:
        raise RuntimeError(f"正常缺货补做不应显示流水异常：{row_text[:400]}")
    shot_list = _shot(ctx, f"plan-list-{plan_no}")

    row.get_by_title("查看加工计划详情").first.click()
    modal = page.locator("section.standard-modal:visible").filter(has_text="加工计划详情").first
    modal.wait_for(state="visible", timeout=20000)
    summary_raw = modal.locator(".procplan-detail-summary").first.inner_text()
    summary = " ".join(summary_raw.split())
    link_text = modal.locator(".erp-modal-body").first.inner_text()
    shot_detail = _shot(ctx, f"plan-detail-{plan_no}")
    for kw in ("加工中", f"计划 {qty}", f"已转仓 {qty}", f"未转仓 {lack}", f"已出库 {qty}"):
        if kw not in summary:
            raise RuntimeError(f"加工计划详情摘要缺少『{kw}』：{summary}")
    if plan_no not in link_text:
        raise RuntimeError(f"加工计划详情缺少计划单号：{plan_no}")
    _record(ctx, "run", {
        "section": "plan_ui",
        "plan_no": plan_no,
        "list_row_text": row_text,
        "detail_summary": summary,
        "screenshots": [shot_list, shot_detail],
    })
    return {"plan_summary": summary}


def verify_b2d_outbound_ui(ctx) -> dict:
    """出库单查询：B2D 出库单状态缺货异常。"""
    page = ctx.page
    out_no = ctx.vars["sale_out_no"]
    page.wait_for_load_state("domcontentloaded")
    expand = page.get_by_role("button", name="展开", exact=True)
    try:
        if expand.count() and expand.first.is_visible():
            expand.first.click()
    except Exception:
        pass
    field = page.locator("label.filter-field").filter(has_text="搜索内容").first.locator("input").first
    field.fill(out_no)
    with page.expect_response(lambda r: "/wms/orderOut/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=30000)
    row_text = row.inner_text()
    shot = _shot(ctx, f"outbound-query-{out_no}")
    if "缺货异常" not in row_text:
        raise RuntimeError(f"出库单查询未见缺货异常：{row_text[:500]}")
    _record(ctx, "run", {
        "section": "b2d_ui",
        "out_no": out_no,
        "row_text": row_text,
        "screenshot": shot,
    })
    return {"b2d_row_has_lack": True}


def verify_plan_completed_ui(ctx) -> dict:
    """补做上架后：计划已完成、计划数不变、完工数=计划数+补做数、未转仓 0、缺货 0。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    qty = int(ctx.vars["qty"])
    finished = int(ctx.vars["finished_qty"])
    page.wait_for_load_state("domcontentloaded")
    field = page.locator("label.filter-field").filter(has_text="计划单号").first
    field.locator("input").fill(plan_no)
    with page.expect_response(lambda r: "/processingPlan/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=plan_no).first
    row.wait_for(state="visible", timeout=30000)
    row_text = " ".join(row.inner_text().split())
    shot_list = _shot(ctx, f"plan-remake-list-{plan_no}")
    for kw in ("已完成", f"计划 {qty}", f"完工 {finished}", "未转 0", "缺货 0"):
        if kw not in row_text:
            raise RuntimeError(f"补做后计划列表缺少『{kw}』：{row_text[:500]}")
    row.get_by_title("查看加工计划详情").first.click()
    modal = page.locator("section.standard-modal:visible").filter(has_text="加工计划详情").first
    modal.wait_for(state="visible", timeout=20000)
    summary = " ".join(modal.locator(".procplan-detail-summary").first.inner_text().split())
    shot_detail = _shot(ctx, f"plan-remake-detail-{plan_no}")
    for kw in ("已完成", f"计划 {qty}", f"已转仓 {finished}", "未转仓 0", f"已出库 {finished}"):
        if kw not in summary:
            raise RuntimeError(f"补做后计划详情缺少『{kw}』：{summary}")
    _record(ctx, "remake", {
        "section": "plan_completed_ui",
        "plan_no": plan_no,
        "list_row_text": row_text,
        "detail_summary": summary,
        "screenshots": [shot_list, shot_detail],
    })
    return {"plan_completed_summary": summary}


def db_after_refill(ctx) -> dict:
    """补占用后落库核对：B2D 出库待业务确认、包裹待业务确认、占用补齐、拣货数不变。"""
    out_no = ctx.vars["sale_out_no"]
    package_no = ctx.vars["package_no"]
    qty = int(ctx.vars["qty"])
    pick_qty = int(ctx.vars["pick_qty"])
    lack = qty - pick_qty
    out = fetch_all("hexin_wms", "select id, out_no, out_status from wms_order_out where out_no=%s", (out_no,))
    pkg = fetch_all(
        "hexin_oms",
        "select id, package_no, package_status, wait_biz_confirm from oms_package where package_no=%s",
        (package_no,),
    )
    occ = fetch_all(
        "hexin_wms",
        "select id, preoccupy_type, planned_qty, actual_qty, preoccupy_status "
        "from wms_preoccupy_detail where package_no=%s and del_flag='0' order by id",
        (package_no,),
    )
    detail = fetch_all(
        "hexin_wms",
        "select picking_order_no, picking_sku, operation_qty, picked_qty, lack_qty, picking_status "
        "from wms_picking_detail where outbound_order_no=%s and del_flag='0' order by id",
        (out_no,),
    )
    proc_sku = fetch_all(
        "hexin_wms",
        "select sku, qty_available, qty_allocated, qty_picked, qty_shortage from wms_inventory_summary "
        "where warehouse_id=565 and sku in (select processed_sku from wms_processing_plan_line "
        "where plan_id=%s and del_flag='0') order by sku",
        (int(ctx.vars["plan_id"]),),
    )
    if not out or out[0][2] != "WAIT_CONFIRM":
        raise RuntimeError(f"B2D 出库单未进入待业务确认：{out}")
    if not pkg or pkg[0][3] != "Y":
        raise RuntimeError(f"包裹待业务确认标记未置 Y：{pkg}")
    shortage_rows = [r for r in occ if r[1] == "PACKAGE_SHORTAGE"]
    if not shortage_rows:
        raise RuntimeError(f"缺少包裹缺货预占明细：{occ}")
    for r in shortage_rows:
        if int(r[2] or 0) != lack or int(r[3] or 0) != lack:
            raise RuntimeError(f"包裹缺货占用未补齐：{r}")
    picked = sum(int(r[3] or 0) for r in detail if r[0] and not str(r[0]).endswith(":b2d-repick"))
    if picked != pick_qty:
        raise RuntimeError(f"主拣货数应仍为 {pick_qty}：{detail}")
    data = {
        "section": "db_after_refill",
        "out_no": out_no,
        "out_status": out[0][2],
        "package": pkg[0],
        "preoccupy": occ,
        "picking_detail": detail,
        "inventory": proc_sku,
    }
    _record(ctx, "refill", data)
    return {"out_status": out[0][2], "wait_biz_confirm": pkg[0][3], "shortage_occ": shortage_rows}


def confirm_b2d_wait_biz(ctx) -> dict:
    """包裹列表：按包裹号查询 → 更多 → 补货处理确认 → 选处理方式 → 确定。"""
    page = ctx.page
    package_no = ctx.vars["package_no"]
    action_text = ctx.vars.get("action_text", "继续发货")
    expect_msg = "已按作废处理" if action_text == "作废" else "已按继续发货处理"
    page.wait_for_load_state("domcontentloaded")
    expand = page.get_by_role("button", name="展开", exact=True)
    try:
        if expand.count() and expand.first.is_visible():
            expand.first.click()
    except Exception:
        pass
    field = page.locator("[data-query-field-key='packageNoKeyword'] textarea").first
    field.wait_for(state="visible", timeout=20000)
    field.fill(package_no)
    with page.expect_response(lambda r: "/oms/package/list" in r.url, timeout=30000):
        page.locator(".query-btn-primary").last.click()
    row = page.locator("table tbody tr").filter(has_text=package_no).first
    row.wait_for(state="visible", timeout=30000)
    row_text_before = " ".join(row.inner_text().split())
    row.get_by_role("button", name="更多", exact=True).click()
    menu_btn = page.get_by_test_id("package-b2d-wait-biz-menu")
    menu_btn.wait_for(state="visible", timeout=10000)
    shot_menu = _shot(ctx, f"package-wait-biz-menu-{package_no}")
    menu_btn.click()
    dialog = page.get_by_test_id("package-b2d-wait-biz-dialog")
    dialog.wait_for(state="visible", timeout=10000)
    dialog.locator(".el-select").first.click()
    option = page.locator(".el-select-dropdown__item:visible").filter(has_text=action_text).first
    option.wait_for(state="visible", timeout=10000)
    option.click()
    shot_dialog = _shot(ctx, f"package-wait-biz-dialog-{package_no}-{action_text}")
    with page.expect_response(lambda r: "/b2dWaitBizConfirm" in r.url, timeout=60000) as info:
        dialog.locator(".query-btn-primary").click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"补货处理确认失败：{json.dumps(payload, ensure_ascii=False)[:400]}")
    dialog.wait_for(state="hidden", timeout=20000)
    try:
        page.locator(".el-message").filter(has_text=expect_msg).first.wait_for(state="visible", timeout=8000)
    except Exception:
        pass
    shot_after = _shot(ctx, f"package-wait-biz-after-{package_no}-{action_text}")
    _record(ctx, "refill", {
        "section": "confirm_ui",
        "package_no": package_no,
        "action": action_text,
        "row_text_before": row_text_before,
        "response": payload,
        "screenshots": [shot_menu, shot_dialog, shot_after],
    })
    return {"response": payload.get("data")}


def db_after_continue(ctx) -> dict:
    """继续发货后落库核对：出库回缺货异常、生成 2 件补拣单、包裹待确认清空。"""
    out_no = ctx.vars["sale_out_no"]
    package_no = ctx.vars["package_no"]
    qty = int(ctx.vars["qty"])
    pick_qty = int(ctx.vars["pick_qty"])
    lack = qty - pick_qty
    out = fetch_all("hexin_wms", "select id, out_no, out_status from wms_order_out where out_no=%s", (out_no,))
    pkg = fetch_all(
        "hexin_oms",
        "select id, package_no, package_status, wait_biz_confirm from oms_package where package_no=%s",
        (package_no,),
    )
    repick = fetch_all(
        "hexin_wms",
        "select id, picking_order_no, biz_order_no, picking_status, total_qty, actual_picked_qty "
        "from wms_picking_order where biz_order_no like %s and del_flag='0' order by id",
        (f"{out_no}:b2d-repick%",),
    )
    repick_detail = fetch_all(
        "hexin_wms",
        "select picking_order_no, picking_sku, operation_qty, picked_qty, lack_qty, picking_status "
        "from wms_picking_detail where outbound_order_no=%s and del_flag='0' "
        "and picking_order_no = (select picking_order_no from wms_picking_order "
        "where biz_order_no like %s and del_flag='0' order by id desc limit 1) order by id",
        (out_no, "%:b2d-repick%"),
    )
    occ = fetch_all(
        "hexin_wms",
        "select id, preoccupy_type, planned_qty, actual_qty, preoccupy_status "
        "from wms_preoccupy_detail where package_no=%s and del_flag='0' order by id",
        (package_no,),
    )
    if not out or out[0][2] != "LACK_ERROR":
        raise RuntimeError(f"继续发货后出库单未回到缺货异常：{out}")
    if pkg and pkg[0][3] == "Y":
        raise RuntimeError(f"继续发货后包裹待业务确认未清空：{pkg}")
    if len(repick) != 1:
        raise RuntimeError(f"补拣单数量不符：{repick}")
    ro = repick[0]
    if int(ro[4] or 0) != lack:
        raise RuntimeError(f"补拣单数量应等于缺件数 {lack}：{ro}")
    repick_rows = [r for r in repick_detail]
    if not repick_rows or sum(int(r[2] or 0) for r in repick_rows) != lack:
        raise RuntimeError(f"补拣明细数量不符：{repick_detail}")
    data = {
        "section": "db_after_continue",
        "out_no": out_no,
        "out_status": out[0][2],
        "package": pkg[0] if pkg else None,
        "repick_order": ro,
        "repick_detail": repick_detail,
        "preoccupy": occ,
    }
    _record(ctx, "refill", data)
    return {"out_status": out[0][2], "repick_no": ro[1], "repick_qty": ro[4]}


def pick_repick_full(ctx) -> dict:
    """拣货列表：对补拣单按补拣数量全部拣完（不产生新的缺货）。"""
    page = ctx.page
    out_no = ctx.vars["sale_out_no"]
    lack = int(ctx.vars["qty"]) - int(ctx.vars["pick_qty"])
    _wait_pick_list_page(ctx)
    _fill_pick_filter(ctx, out_no)
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=30000)
    row.get_by_role("button", name="更多", exact=True).click()
    menu = page.locator(".row-action-menu:visible").first
    menu.wait_for(state="visible", timeout=10000)
    menu.get_by_role("button", name="拣货", exact=True).first.click()
    dialog = page.locator(".picking-task-dialog:visible").first
    dialog.wait_for(state="visible", timeout=30000)
    inp = dialog.locator(".picking-task-table .el-input-number input, input[type=number]").first
    inp.fill(str(lack))
    inp.press("Tab")
    confirm_text = None
    with page.expect_response(lambda r: "/wms/pickList/" in r.url and r.request.method == "POST", timeout=60000) as info:
        dialog.get_by_role("button", name="保存并拣货完成", exact=True).click()
        box = page.locator(".el-message-box:visible")
        try:
            box.first.wait_for(state="visible", timeout=2000)
            confirm_text = box.first.inner_text()
            box.first.get_by_role("button", name="确定", exact=True).last.click()
        except Exception:
            confirm_text = None
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"补拣保存失败：{json.dumps(payload, ensure_ascii=False)[:400]}")
    page.locator(".el-message").filter(has_text="已保存并拣货完成").first.wait_for(state="visible", timeout=20000)
    shot = _shot(ctx, f"repick-picked-{out_no}")
    _record(ctx, "refill", {
        "section": "repick_pick_ui",
        "out_no": out_no,
        "repick_pick_qty": lack,
        "confirm_text": confirm_text,
        "response": payload,
        "screenshot": shot,
    })
    return {"confirm_text": (confirm_text or "")[:200], "response": payload.get("code")}


def db_after_repick_pick(ctx) -> dict:
    """补拣完成后核对：出库离开缺货异常、补拣单完成、原拣货缺货冲减为 0。"""
    out_no = ctx.vars["sale_out_no"]
    package_no = ctx.vars["package_no"]
    pick_qty = int(ctx.vars["pick_qty"])
    lack = int(ctx.vars["qty"]) - pick_qty
    out = fetch_all("hexin_wms", "select id, out_no, out_status from wms_order_out where out_no=%s", (out_no,))
    pkg = fetch_all(
        "hexin_oms",
        "select id, package_no, package_status, wait_biz_confirm from oms_package where package_no=%s",
        (package_no,),
    )
    repick = fetch_all(
        "hexin_wms",
        "select picking_order_no, biz_order_no, picking_status, total_qty, actual_picked_qty "
        "from wms_picking_order where biz_order_no like %s and del_flag='0' order by id desc limit 1",
        (f"{out_no}:b2d-repick%",),
    )
    details = fetch_all(
        "hexin_wms",
        "select picking_order_no, picking_sku, operation_qty, picked_qty, lack_qty, picking_status "
        "from wms_picking_detail where outbound_order_no=%s and del_flag='0' order by id",
        (out_no,),
    )
    occ = fetch_all(
        "hexin_wms",
        "select id, preoccupy_type, planned_qty, actual_qty, preoccupy_status "
        "from wms_preoccupy_detail where package_no=%s and del_flag='0' order by id",
        (package_no,),
    )
    allowed_out = {"WAIT_SORT", "SORTING", "WAIT_CHECK", "CHECKING", "SEALED", "PACKING_OUT", "PUSHED", "PRINTED", "WAIT_SEND", "SEND"}
    if not out or out[0][2] not in allowed_out:
        raise RuntimeError(f"补拣完成后出库单未进入核单/装箱后续状态：{out}")
    if not repick or repick[0][2] not in ("FINISHED", "FINISH", "PICKED"):
        raise RuntimeError(f"补拣单未完成：{repick}")
    original = [r for r in details if not r[0] == repick[0][0]]
    repick_rows = [r for r in details if r[0] == repick[0][0]]
    if sum(int(r[3] or 0) for r in original) != pick_qty:
        raise RuntimeError(f"原拣货实拣数应保持 {pick_qty}：{original}")
    if any(int(r[4] or 0) != 0 for r in original):
        raise RuntimeError(f"原拣货明细缺货未冲减为 0：{original}")
    if sum(int(r[3] or 0) for r in repick_rows) != lack:
        raise RuntimeError(f"补拣明细实拣应为 {lack}：{repick_rows}")
    data = {
        "section": "db_after_repick_pick",
        "out_no": out_no,
        "out_status": out[0][2],
        "package": pkg[0] if pkg else None,
        "repick_order": repick[0],
        "picking_detail": details,
        "preoccupy": occ,
    }
    _record(ctx, "refill", data)
    return {"out_status": out[0][2], "repick_status": repick[0][2]}


def verify_outbound_status_ui(ctx) -> dict:
    """出库单查询：按出库单号查询并断言状态文案，截图留证。"""
    page = ctx.page
    out_no = ctx.vars["sale_out_no"]
    expect_status = ctx.vars["expect_status"]
    tag = ctx.vars.get("shot_tag", "status")
    page.wait_for_load_state("domcontentloaded")
    expand = page.get_by_role("button", name="展开", exact=True)
    try:
        if expand.count() and expand.first.is_visible():
            expand.first.click()
    except Exception:
        pass
    field = page.locator("label.filter-field").filter(has_text="搜索内容").first.locator("input").first
    field.fill(out_no)
    with page.expect_response(lambda r: "/wms/orderOut/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=30000)
    row_text = " ".join(row.inner_text().split())
    shot = _shot(ctx, f"outbound-query-{out_no}-{tag}")
    if expect_status not in row_text:
        raise RuntimeError(f"出库单状态不含『{expect_status}』：{row_text[:500]}")
    _record(ctx, "run", {
        "section": f"outbound_ui_{tag}",
        "out_no": out_no,
        "expect_status": expect_status,
        "row_text": row_text,
        "screenshot": shot,
    })
    return {"row_text": row_text[:300]}


def inventory_ledger_shots(ctx) -> dict:
    """库存操作流水：按业务单号/业务子单号逐步筛选、断言行数并截图。"""
    page = ctx.page
    out_dir = Path(ctx.workspace_dir) / "browser" / "probes" / "t18162-inventory-20261222"
    out_dir.mkdir(parents=True, exist_ok=True)
    page.set_viewport_size({"width": 2600, "height": 950})
    page.wait_for_load_state("domcontentloaded")
    expand = page.get_by_role("button", name="展开", exact=True)
    try:
        if expand.count() and expand.first.is_visible():
            expand.first.click()
    except Exception:
        pass
    page.evaluate(
        """() => {
            const style = document.createElement('style');
            style.id = 'inventory-transaction-evidence-style';
            style.textContent = '.inventory-transaction-table colgroup col:nth-child(6) { width: 470px !important; }'
                + '.inventory-transaction-table .erp-sku-cell, .inventory-transaction-table .erp-sku-cell__body,'
                + '.inventory-transaction-table .erp-sku-cell__main { max-width: none !important; overflow: visible !important; }'
                + '.inventory-transaction-table .erp-sku-cell__code { max-width: none !important; overflow: visible !important;'
                + ' text-overflow: clip !important; white-space: nowrap !important; }';
            document.head.appendChild(style);
        }"""
    )
    targets = [
        ("01-order-JG202612221003", "orderNo", "JG202612221003", 10),
        ("02-relation-PK261222001004", "orderRelationNo", "PK261222001004", 1),
        ("03-relation-JGCK202612221004", "orderRelationNo", "JGCK202612221004", 2),
        ("04-order-RK202612221003", "orderNo", "RK202612221003", 3),
        ("05-order-BO20261222001004", "orderNo", "BO20261222001004", 3),
        ("06-order-WOS26122201402", "orderNo", "WOS26122201402", 4),
    ]
    result = {}
    for name, key, value, expect_rows in targets:
        for clear_key in ("orderNo", "orderRelationNo", "sku"):
            box = page.locator(f'label.filter-field[data-query-field-key="{clear_key}"] input').first
            if box.count():
                box.fill("")
        field = page.locator(f'label.filter-field[data-query-field-key="{key}"] input').first
        field.wait_for(state="visible", timeout=20000)
        field.fill(value)
        with page.expect_response(lambda r: "/inventoryTransaction/list" in r.url, timeout=30000):
            page.get_by_role("button", name="搜索", exact=True).last.click()
        page.wait_for_timeout(800)
        rows = page.locator(".inventory-transaction-table tbody tr")
        rows.first.wait_for(state="visible", timeout=20000)
        texts, boxes = [], []
        count = rows.count()
        for i in range(count):
            row = rows.nth(i)
            text = " ".join(row.inner_text().split())
            if not text or "暂无库存操作流水" in text:
                continue
            texts.append(text)
            bb = row.bounding_box()
            if bb:
                boxes.append([round(bb["x"]), round(bb["y"]), round(bb["width"]), round(bb["height"])])
        page.evaluate("window.scrollTo(0, 0)")
        shot = out_dir / f"{name}.png"
        page.screenshot(path=str(shot), full_page=False)
        if len(texts) != expect_rows:
            raise RuntimeError(f"{name} 期望 {expect_rows} 行，实际 {len(texts)} 行：{texts}")
        result[name] = {"value": value, "rows": texts, "boxes": boxes, "screenshot": str(shot)}
    (out_dir / "rows.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return {k: len(v["rows"]) for k, v in result.items()}
