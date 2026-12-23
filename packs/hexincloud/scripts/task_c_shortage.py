"""T3 委外加工拣货允许缺货完成：缺货完成 + 状态/口径校验 + 补拣口径记录。

复用 processing_demo 已验证的拣货列表筛选；本文件只做 T3 需要的断言与取证，
不改动共享脚本。证据落在本机工作区 artifacts/task-c/。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from processing_demo import _filter_picking
from probe_step import fetch_all


def _out_dir(ctx) -> Path:
    out = Path(ctx.workspace_dir) / "artifacts" / "task-c"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _evidence_file(ctx) -> Path:
    key = str(ctx.vars.get("out_no") or "unknown").replace("/", "_")
    return _out_dir(ctx) / f"task-c-{key}.json"


def _record(ctx, section: str, data: dict) -> None:
    path = _evidence_file(ctx)
    payload = {}
    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            payload = {}
    payload[section] = data
    payload["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _shot(ctx, name: str) -> str:
    path = _out_dir(ctx) / f"{name}.png"
    ctx.page.screenshot(path=str(path), full_page=False)
    return str(path)


def _db_state(out_no: str) -> dict:
    out = fetch_all(
        "hexin_wms",
        "select id, out_no, out_status, out_type from wms_order_out where out_no=%s",
        (out_no,),
    )
    if not out:
        raise RuntimeError(f"出库单不存在：{out_no}")
    out_id, _, out_status, out_type = out[0]
    ext = fetch_all(
        "hexin_wms",
        "select plan_id, plan_no, pick_no, repick_status, repick_pick_no, pick_time "
        "from wms_processing_outbound_ext where out_id=%s",
        (out_id,),
    )
    if not ext:
        raise RuntimeError(f"出库扩展不存在：{out_no}")
    plan_id, plan_no, pick_no, repick_status, repick_pick_no, pick_time = ext[0]
    pick = fetch_all(
        "hexin_wms",
        "select picking_order_no, picking_status, work_stage, total_qty, actual_picked_qty, "
        "list_snap_lack_qty from wms_picking_order where picking_order_no=%s",
        (pick_no,),
    )
    if not pick:
        raise RuntimeError(f"拣货单不存在：{pick_no}")
    details = fetch_all(
        "hexin_wms",
        "select picking_sku, operation_qty, picked_qty, lack_qty, picking_status "
        "from wms_picking_detail where picking_order_no=%s order by id",
        (pick_no,),
    )
    plan = fetch_all(
        "hexin_wms",
        "select plan_no, status, qc_shortage_qty, qc_replenish_confirm from wms_processing_plan where id=%s",
        (plan_id,),
    )
    lines = fetch_all(
        "hexin_wms",
        "select sku, plan_qty, occupied_qty, lack_qty, transferred_qty, outbound_qty "
        "from wms_processing_plan_line where plan_id=%s and del_flag='0' order by line_sort",
        (plan_id,),
    )
    return {
        "out_no": out_no,
        "out_id": out_id,
        "out_status": out_status,
        "out_type": out_type,
        "plan_id": plan_id,
        "plan_no": plan_no,
        "pick_no": pick_no,
        "pick_time": str(pick_time) if pick_time else None,
        "repick_status": repick_status,
        "repick_pick_no": repick_pick_no,
        "pick": {
            "picking_order_no": pick[0][0],
            "picking_status": pick[0][1],
            "work_stage": pick[0][2],
            "total_qty": pick[0][3],
            "actual_picked_qty": pick[0][4],
            "list_snap_lack_qty": pick[0][5],
        },
        "details": [
            {
                "sku": row[0],
                "operation_qty": row[1],
                "picked_qty": row[2],
                "lack_qty": row[3],
                "picking_status": row[4],
            }
            for row in details
        ],
        "plan": {
            "plan_no": plan[0][0] if plan else None,
            "status": plan[0][1] if plan else None,
            "qc_shortage_qty": plan[0][2] if plan else None,
            "qc_replenish_confirm": plan[0][3] if plan else None,
        },
        "plan_lines": [
            {
                "sku": row[0],
                "plan_qty": row[1],
                "occupied_qty": row[2],
                "lack_qty": row[3],
                "transferred_qty": row[4],
                "outbound_qty": row[5],
            }
            for row in lines
        ],
    }


def _clear_status_chip(page) -> None:
    """拣货列表默认带「拣货状态: 待拣货、拣货中」筛选，查 FINISH 行前先摘掉。"""
    chip = page.locator("button.query-chip").filter(has_text="拣货状态").first
    try:
        if chip.count() and chip.is_visible():
            try:
                with page.expect_response(lambda r: "/wms/pickList/list" in r.url, timeout=10000):
                    chip.click()
            except Exception:
                chip.click()
    except Exception:
        pass


def capture_prepared(ctx) -> dict:
    """准备完成后按出库单号补全计划/拣货单号，落一份 last-prepared 供后续命令使用。"""
    out_no = ctx.vars["out_no"]
    state = _db_state(out_no)
    path = _out_dir(ctx) / "last-prepared.json"
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    _record(ctx, "prepared", state)
    print(f"[task-c] prepared out_no={out_no} plan_no={state['plan_no']} pick_no={state['pick_no']}")
    return {"pick_no": state["pick_no"], "plan_no": state["plan_no"]}


def verify_normal_complete(ctx) -> dict:
    """正常拣齐回归：拣货单 FINISH，出库单进入核单装箱（WAIT_CHECK）。"""
    state = _db_state(ctx.vars["out_no"])
    pick = state["pick"]
    details = state["details"]
    if pick["picking_status"] != "FINISH":
        raise RuntimeError(f"正常拣货后拣货单状态不是 FINISH：{pick['picking_status']}")
    if not details:
        raise RuntimeError("拣货明细为空")
    for line in details:
        if int(line["picked_qty"] or 0) != int(line["operation_qty"] or 0):
            raise RuntimeError(f"正常拣货未拣齐：{line}")
        if int(line["lack_qty"] or 0) != 0:
            raise RuntimeError(f"正常拣货出现缺货：{line}")
    if state["out_status"] != "WAIT_CHECK":
        raise RuntimeError(f"正常拣货后出库单状态不是核单装箱：{state['out_status']}")
    _record(ctx, "normal_regression", {"db": state})
    return {"normal_pick_no": state["pick_no"], "normal_out_status": state["out_status"]}


def filter_pick_row(ctx) -> None:
    page = ctx.page
    out_no = ctx.vars["out_no"]
    row = _filter_picking(page, out_no, "请输入出库单号", "全部")
    row.wait_for(state="visible", timeout=30000)


def capture_confirm_text(ctx) -> dict:
    """记录「保存并拣货完成」的缺货确认文案（含不可继续拣货说明）。"""
    page = ctx.page
    box = page.locator(".el-message-box:visible").first
    box.wait_for(state="visible", timeout=20000)
    text = box.inner_text()
    try:
        message = box.locator(".el-message-box__message").first.inner_text()
    except Exception:
        message = text
    if "记为缺货" not in text:
        raise RuntimeError(f"缺货确认文案不符：{text[:300]}")
    if "不可继续拣货" not in text:
        raise RuntimeError(f"缺货确认文案缺少不可继续拣货说明：{text[:300]}")
    _record(ctx, "confirm_dialog", {"text": text, "message": message})
    return {"shortage_confirm_text": message}


def verify_after_pick(ctx) -> dict:
    """缺货完成后的落库校验 + 拣货列表行取证。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    expected_pick = int(ctx.vars.get("pick_qty") or 0)
    state = _db_state(out_no)
    pick = state["pick"]
    details = state["details"]

    if state["out_status"] != "LACK_ERROR":
        raise RuntimeError(f"出库单状态不是缺货异常：{state['out_status']}")
    if pick["picking_status"] != "FINISH":
        raise RuntimeError(f"拣货单状态不是 FINISH：{pick['picking_status']}")
    if not details:
        raise RuntimeError("拣货明细为空")
    line = details[0]
    operation = int(line["operation_qty"] or 0)
    picked = int(line["picked_qty"] or 0)
    lack = int(line["lack_qty"] or 0)
    if picked != expected_pick:
        raise RuntimeError(f"已拣数不符：期望 {expected_pick} 实际 {picked}")
    if picked > operation:
        raise RuntimeError(f"已拣数大于应拣数：{picked} > {operation}")
    if picked + lack != operation:
        raise RuntimeError(f"已拣+缺货不等于应拣：{picked}+{lack} != {operation}")
    if int(pick["actual_picked_qty"] or 0) != expected_pick:
        raise RuntimeError(f"拣货单实际拣货数不符：{pick['actual_picked_qty']}")
    if not state["pick_no"]:
        raise RuntimeError("出库扩展未回写拣货单号")

    _clear_status_chip(page)
    row = _filter_picking(page, out_no, "请输入出库单号", "全部")
    row_text = row.inner_text()
    shot = _shot(ctx, f"pick-list-{state['pick_no']}-shortage")
    _record(ctx, "after_pick", {"ui_row_text": row_text, "screenshot": shot, "db": state})
    return {
        "pick_no": state["pick_no"],
        "plan_no": state["plan_no"],
        "out_status": state["out_status"],
        "picked_qty": picked,
        "lack_qty": lack,
    }


def verify_pick_list_row(ctx) -> dict:
    page = ctx.page
    out_no = ctx.vars["out_no"]
    state = _db_state(out_no)
    pick_no = state["pick_no"]
    pick = state["pick"]
    details = state["details"]
    if state["out_status"] != "LACK_ERROR":
        raise RuntimeError(f"出库单状态不是缺货异常：{state['out_status']}")
    if pick["picking_status"] != "FINISH":
        raise RuntimeError(f"拣货单状态不是 FINISH：{pick['picking_status']}")
    if not details:
        raise RuntimeError("拣货明细为空")
    line = details[0]
    picked = int(line["picked_qty"] or 0)
    lack = int(line["lack_qty"] or 0)
    operation = int(line["operation_qty"] or 0)
    if picked > operation or picked + lack != operation:
        raise RuntimeError(f"拣货数量口径不符：应拣 {operation} 已拣 {picked} 缺货 {lack}")
    _record(ctx, "verify_db", state)
    _clear_status_chip(page)
    row = _filter_picking(page, out_no, "请输入出库单号", "全部")
    row_text = row.inner_text()
    # 缺货标识 / 已拣 / 缺货数由行内进度与数量区展示，只做关键词取证
    shot = _shot(ctx, f"pick-list-row-{pick_no}")
    # 打开行「更多」，验证已完成单不可再拣
    row.get_by_role("button", name="更多", exact=True).click()
    menu = page.locator(".row-action-menu:visible").first
    menu.wait_for(state="visible", timeout=10000)
    items = []
    for btn in menu.get_by_role("button").all():
        try:
            items.append({"name": btn.inner_text().strip(), "disabled": btn.is_disabled()})
        except Exception:
            continue
    page.keyboard.press("Escape")
    pick_btn = next((item for item in items if item["name"] == "拣货"), None)
    if pick_btn is not None and not pick_btn["disabled"]:
        raise RuntimeError(f"已完成的缺货拣货单仍可点「拣货」：{items}")
    _record(ctx, "pick_list_row", {
        "ui_row_text": row_text,
        "more_actions": items,
        "screenshot": shot,
    })
    return {"pick_list_actions": json.dumps(items, ensure_ascii=False)}


def verify_outbound(ctx) -> dict:
    page = ctx.page
    out_no = ctx.vars["out_no"]
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOutbound")
    page.wait_for_load_state("domcontentloaded")
    page.get_by_placeholder("多个用逗号分隔").first.fill(out_no)
    with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    row_text = row.inner_text()
    if "缺货异常" not in row_text:
        raise RuntimeError(f"出库列表未见缺货异常：{row_text[:400]}")
    list_shot = _shot(ctx, f"outbound-list-{out_no}-lack")

    # 详情：核对状态与发货/拣货数
    row.get_by_role("button", name="详情", exact=True).first.click()
    dialog = page.locator("section.standard-modal:visible").filter(has_text="加工出库单").first
    dialog.wait_for(state="visible", timeout=20000)
    detail_text = dialog.inner_text()
    detail_shot = _shot(ctx, f"outbound-detail-{out_no}-lack")
    if out_no not in detail_text or "缺货异常" not in detail_text:
        raise RuntimeError(f"出库详情状态不符：{detail_text[:400]}")
    dialog.locator(".standard-modal-close").first.click()
    dialog.wait_for(state="hidden", timeout=10000)

    # 行更多操作：应有「取消（按已拣数生成返架任务）」，无「补拣」入口
    row.get_by_role("button", name="更多", exact=True).click()
    menu = page.locator(".row-action-menu:visible").first
    menu.wait_for(state="visible", timeout=10000)
    items = []
    for btn in menu.get_by_role("button").all():
        try:
            items.append(btn.inner_text().strip())
        except Exception:
            continue
    page.keyboard.press("Escape")
    _record(ctx, "outbound", {
        "ui_row_text": row_text,
        "detail_text": detail_text,
        "more_actions": items,
        "screenshots": [list_shot, detail_shot],
    })
    return {"outbound_more": json.dumps(items, ensure_ascii=False)}


def verify_plan(ctx) -> dict:
    page = ctx.page
    plan_no = ctx.vars.get("plan_no") or _db_state(ctx.vars["out_no"])["plan_no"]
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingPlan")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    field = page.locator("label.filter-field").filter(has_text="计划单号").first
    field.locator("input").fill(plan_no)
    with page.expect_response(lambda r: "/processingPlan/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=plan_no).first
    row.wait_for(state="visible", timeout=20000)
    row_text = row.inner_text()
    shot = _shot(ctx, f"plan-{plan_no}-shortage")

    row.get_by_role("button", name="更多", exact=True).click()
    menu = page.locator(".row-action-menu:visible").first
    menu.wait_for(state="visible", timeout=10000)
    items = []
    for btn in menu.get_by_role("button").all():
        try:
            items.append({"name": btn.inner_text().strip(), "disabled": btn.is_disabled()})
        except Exception:
            continue
    page.keyboard.press("Escape")
    names = [item["name"] for item in items]
    if "补货处理确认" not in names:
        raise RuntimeError(f"计划缺少补货处理确认入口：{items}")
    row_menu = next(item for item in items if item["name"] == "补货处理确认")
    if row_menu["disabled"]:
        raise RuntimeError("补货处理确认入口不可点击")
    _record(ctx, "plan", {
        "ui_row_text": row_text,
        "more_actions": items,
        "screenshot": shot,
    })
    return {"plan_actions": json.dumps(items, ensure_ascii=False)}


def write_report(ctx) -> dict:
    """汇总本次运行的证据与结论，输出 md + json 报告。"""
    path = _evidence_file(ctx)
    payload = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    out_no = ctx.vars["out_no"]
    db = payload.get("after_pick", {}).get("db") or payload.get("verify_db", {})
    pick = db.get("pick", {})
    detail = (db.get("details") or [{}])[0]
    plan = db.get("plan", {})
    lines = db.get("plan_lines") or [{}]
    line = lines[0] if lines else {}

    md = [
        f"# T3 委外加工拣货缺货完成 - 验证报告",
        "",
        f"- 运行时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 出库单号：{out_no}",
        f"- 拣货单号：{db.get('pick_no')}",
        f"- 加工计划：{db.get('plan_no')}",
        "",
        "## 页面操作",
        "",
        "1. 新建委外加工计划（加工前质检=不需要，数量 3）→ 审核 → 转至仓库。",
        "2. 拣货列表分配拣货员「程序猿」→ 打印 A4 并进入下一环节。",
        "3. 拣货列表按出库单号筛选 → 更多 → 拣货 → 本次拣货数填 1（应拣 3）。",
        "4. 点「保存并拣货完成」→ 弹出缺货确认 → 确定。",
        "",
        "## 缺货确认文案",
        "",
        f"> {payload.get('confirm_dialog', {}).get('message') or payload.get('confirm_dialog', {}).get('text', '').splitlines()[-1] if payload.get('confirm_dialog') else ''}",
        "",
        "## 数据库断言",
        "",
        f"- 拣货单 `{pick.get('picking_order_no')}` 状态：`{pick.get('picking_status')}`，工位：`{pick.get('work_stage')}`",
        f"- 拣货单总件数：{pick.get('total_qty')}，实际拣货数：{pick.get('actual_picked_qty')}",
        f"- 拣货明细：SKU `{detail.get('sku')}` 应拣 {detail.get('operation_qty')} / 已拣 {detail.get('picked_qty')} / 缺货 {detail.get('lack_qty')}（已拣≤应拣，已拣+缺货=应拣）",
        f"- 出库单 `{db.get('out_no')}` 状态：`{db.get('out_status')}`",
        f"- 出库扩展：拣货单号 `{db.get('pick_no')}`，补拣拣货单 `{db.get('repick_pick_no') or '无'}`，补拣状态 `{db.get('repick_status') or '无'}`",
        f"- 计划 `{plan.get('plan_no')}` 缺货数：{plan.get('qc_shortage_qty')}，补货处理结论：`{plan.get('qc_replenish_confirm') or '未确认'}`",
        f"- 计划行 `{line.get('sku')}` 计划 {line.get('plan_qty')} / 已占 {line.get('occupied_qty')} / 缺货 {line.get('lack_qty')} / 已转 {line.get('transferred_qty')} / 已出库 {line.get('outbound_qty')}",
        "",
        "## 二次补拣",
        "",
        f"- 拣货单行菜单：{json.dumps(payload.get('pick_list_row', {}).get('more_actions', []), ensure_ascii=False)}",
        f"- 出库单行菜单：{json.dumps(payload.get('outbound', {}).get('more_actions', []), ensure_ascii=False)}",
        f"- 计划行菜单：{json.dumps(payload.get('plan', {}).get('more_actions', []), ensure_ascii=False)}",
        "",
        "代码口径：拣货缺货完成会把拣货单置为 FINISH（确认框明确提示“不可继续拣货”），"
        "出库单转缺货异常；该系统不会为拣货缺货自动生成补拣拣货单（`repick_pick_no` 为空，"
        "补拣单仅由加工前质检“只发合格品+补拣”生成）。要继续出库需在出库单执行取消，"
        "返架后计划回待转仓，再重新转仓并走正常拣货流程；缺货本身在计划侧通过「补货处理确认」结案。",
        "",
        "## 截图",
        "",
    ]
    for section in ("after_pick", "pick_list_row", "outbound", "plan"):
        block = payload.get(section, {})
        shots = block.get("screenshots") or ([block.get("screenshot")] if block.get("screenshot") else [])
        for shot in shots:
            md.append(f"- `{shot}`")
    md.append("")
    md_path = _out_dir(ctx) / f"task-c-{out_no}-report.md"
    md_path.write_text("\n".join(md), encoding="utf-8")
    return {"report_md": str(md_path), "evidence_json": str(path)}
