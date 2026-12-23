"""加工侧页面流程的探索辅助：把弹窗/下拉结构落盘，便于写流程。"""

from __future__ import annotations

import json
from pathlib import Path


def _out_dir(ctx) -> Path:
    path = Path(ctx.workspace_dir) / "browser" / "probes"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _visible_texts(page, selector: str, limit: int = 200) -> list[str]:
    result = []
    for item in page.locator(selector).all()[:limit]:
        try:
            if not item.is_visible():
                continue
            text = item.inner_text(timeout=1000).strip()
            if text:
                result.append(text.replace("\n", " | "))
        except Exception:
            continue
    return result


def _snapshot(page) -> dict:
    modal = ""
    try:
        modal = page.locator(".standard-modal:visible").inner_text(timeout=2000)
    except Exception:
        pass
    return {
        "url": page.url,
        "modal": modal,
        "buttons": _visible_texts(page, "button"),
        "menus": _visible_texts(page, ".el-dropdown-menu, .el-popper"),
        "options": _visible_texts(page, ".el-select-dropdown__item:visible"),
        "selects": _visible_texts(page, ".standard-modal:visible .el-select"),
        "inputs": [
            {
                "type": item.get_attribute("type", timeout=1000),
                "placeholder": item.get_attribute("placeholder", timeout=1000),
                "value": item.input_value(timeout=1000),
                "visible": item.is_visible(),
            }
            for item in page.locator(".standard-modal:visible input, .standard-modal:visible textarea").all()[:80]
            if _safe(lambda: item.is_visible(), False)
        ],
        "rows": _visible_texts(page, "table tbody tr"),
    }


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:
        return default


def dump_named(ctx):
    """按步骤名落盘当前页面结构。"""
    data = _snapshot(ctx.page)
    name = (ctx.step or {}).get("name", "step")
    path = _out_dir(ctx) / f"{name}-dump.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"dump_path": str(path)}


def probe_plan_selects(ctx):
    """逐个展开加工计划新建弹窗里的 el-select，记录选项。"""
    page = ctx.page
    modal = page.locator(".standard-modal:visible")
    selects = modal.locator(".el-select")
    total = selects.count()
    result = []
    for index in range(total):
        item = selects.nth(index)
        current = _safe(lambda: item.inner_text(timeout=1000).strip(), "")
        entry = {"index": index, "current": current, "options": []}
        if current == "不需要" or current == "否":
            result.append(entry)
            continue
        try:
            item.click(timeout=3000)
            page.locator(".el-select-dropdown__item:visible").first.wait_for(state="visible", timeout=5000)
            entry["options"] = _visible_texts(page, ".el-select-dropdown__item:visible")
        except Exception as exc:
            entry["error"] = str(exc)[:200]
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        result.append(entry)
    path = _out_dir(ctx) / "plan-form-selects.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"selects_path": str(path)}


def probe_sku_dialog(ctx):
    """打开添加 SKU 弹窗并落盘结构。"""
    page = ctx.page
    page.get_by_role("button", name="添加SKU", exact=True).click()
    page.wait_for_timeout(800)
    data = _snapshot(page)
    path = _out_dir(ctx) / "plan-sku-dialog.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"sku_dialog_path": str(path)}


def debug_qc_before(ctx):
    """调试：设置加工前质检=需要，记录下拉选项与选择后的显示值。"""
    page = ctx.page
    blocks = page.locator("section.standard-modal:visible .modal-field-block")
    target = None
    for i in range(blocks.count()):
        block = blocks.nth(i)
        try:
            label = block.locator("span.filter-label").first.inner_text(timeout=500)
        except Exception:
            continue
        if "".join(label.split()).lstrip("*") == "加工前质检":
            target = block
            break
    if target is None:
        raise RuntimeError("no block")
    select = target.locator(".el-select").nth(0)
    select.click()
    options = page.locator(".el-select-dropdown__item:visible")
    options.first.wait_for(state="visible", timeout=8000)
    texts = []
    for i in range(options.count()):
        try:
            texts.append(options.nth(i).inner_text(timeout=500).strip())
        except Exception:
            texts.append("<err>")
    debug_path = _out_dir(ctx) / "qc-before-debug.json"
    debug_path.write_text(
        json.dumps({"options": texts, "count": options.count()}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    for i in range(options.count()):
        item = options.nth(i)
        if item.inner_text(timeout=500).strip() == "需要":
            item.click()
            break
    page.wait_for_timeout(500)
    shown = target.locator(".el-select__placeholder").inner_text(timeout=1000).strip()
    debug_path.write_text(
        json.dumps({"options": texts, "count": options.count(), "shown": shown}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {"shown": shown, "options": "|".join(texts)}


def probe_picking_action(ctx):
    """按出库单号过滤拣货列表，打开指定行操作（action=打印/分配拣货员/完成拣货任务）并落盘。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    action = ctx.vars.get("action") or "打印"
    # 默认页签是「已分配已打印」，新单还在「待分配」，先切到「全部」
    try:
        page.get_by_role("tab", name="全部", exact=True).click()
        page.wait_for_timeout(800)
    except Exception:
        pass
    try:
        page.get_by_role("button", name="展开", exact=True).click()
        page.wait_for_timeout(300)
    except Exception:
        pass
    page.get_by_placeholder("请输入出库单号").fill(out_no)
    page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    if action == "打印":
        row.get_by_role("button", name="打印", exact=True).click()
    elif action == "完成拣货任务":
        row.locator("input.standard-checkbox").first.check()
        page.get_by_role("button", name="完成拣货任务", exact=True).first.click()
    else:
        row.get_by_role("button", name="更多", exact=True).click()
        item = page.locator(".row-action-menu:visible").get_by_role("button", name=action, exact=True).first
        item.wait_for(state="visible", timeout=10000)
        item.click()
    page.wait_for_timeout(1200)
    data = _snapshot(page)
    path = _out_dir(ctx) / f"picking-{action}-dump.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    html_path = _out_dir(ctx) / f"picking-{action}-page.html"
    html_path.write_text(page.content(), encoding="utf-8")
    return {"dump": str(path)}


def probe_visible_filters(ctx):
    """列出当前页面可见的筛选字段。"""
    page = ctx.page
    rows = []
    for label in page.locator("label.filter-field").all():
        try:
            text = label.inner_text(timeout=500).strip().replace("\n", " ")
        except Exception:
            continue
        rows.append({"label": text, "visible": label.is_visible()})
    path = _out_dir(ctx) / "visible-filters.json"
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"path": str(path)}


def probe_picking_pick_dialog(ctx):
    """打开拣货行「拣货」弹窗并落盘。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    try:
        page.get_by_role("tab", name="全部", exact=True).click()
    except Exception:
        pass
    try:
        page.get_by_role("button", name="展开", exact=True).click()
    except Exception:
        pass
    page.get_by_placeholder("请输入出库单号").fill(out_no)
    page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    row.get_by_role("button", name="更多", exact=True).click()
    item = page.locator(".row-action-menu:visible").get_by_role("button", name="拣货", exact=True).first
    item.wait_for(state="visible", timeout=10000)
    item.click()
    page.wait_for_timeout(1500)
    data = _snapshot(page)
    path = _out_dir(ctx) / "picking-pick-dump.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (_out_dir(ctx) / "picking-pick-page.html").write_text(page.content(), encoding="utf-8")
    return {"dump": str(path)}


def probe_outbound_action(ctx):
    """加工出库页：定位行并打开「核单装箱」菜单项，落盘弹窗。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    action = ctx.vars.get("action") or "推送装箱"
    # 切到核单装箱页签
    try:
        page.get_by_role("tab", name="核单装箱", exact=True).click()
        page.wait_for_timeout(500)
    except Exception:
        try:
            page.get_by_text("核单装箱", exact=True).first.click()
            page.wait_for_timeout(500)
        except Exception:
            pass
    try:
        page.get_by_role("button", name="展开", exact=True).click()
    except Exception:
        pass
    # 按出库单号过滤（查询字段可能默认可见）
    try:
        page.get_by_placeholder("请输入出库单号").fill(out_no)
        page.get_by_role("button", name="搜索", exact=True).last.click()
    except Exception:
        pass
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    row.locator("input.standard-checkbox").first.check()
    page.get_by_role("button", name="核单装箱 ▾", exact=True).first.click()
    item = page.get_by_text(action, exact=False).last
    item.wait_for(state="visible", timeout=8000)
    item.click()
    page.wait_for_timeout(1200)
    data = _snapshot(page)
    path = _out_dir(ctx) / f"outbound-{action}-dump.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (_out_dir(ctx) / f"outbound-{action}-page.html").write_text(page.content(), encoding="utf-8")
    return {"dump": str(path)}


def probe_outbound_list(ctx):
    """抓取加工出库「待出库」页签的列表响应，落盘目标行。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    captured = {}

    def on_response(response):
        if "/processingOutbound/list" in response.url:
            try:
                captured["json"] = response.json()
            except Exception:
                captured["json"] = None

    page.on("response", on_response)
    page.locator("button.platform-status-tab").filter(has_text="待出库").first.click()
    page.wait_for_timeout(2000)
    page.remove_listener("response", on_response)
    rows = ((captured.get("json") or {}).get("rows")) or []
    hit = [r for r in rows if r.get("outNo") == out_no]
    path = _out_dir(ctx) / "outbound-list-row.json"
    path.write_text(json.dumps({"hit": hit, "total": len(rows)}, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"row_path": str(path)}


def probe_notify_button(ctx):
    """待出库页签下检查目标行可见按钮。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    page.locator("button.platform-status-tab").filter(has_text="待出库").first.click()
    page.wait_for_timeout(2000)
    rows = page.locator("table tbody tr").filter(has_text=out_no)
    count = rows.count()
    info = {"row_count": count}
    if count:
        row = rows.first
        info["row_text"] = row.inner_text(timeout=3000)
        info["buttons"] = [b.inner_text(timeout=500).strip() for b in row.locator("button").all()]
        info["notify_role_count"] = page.get_by_role("button", name="通知质检", exact=True).count()
        info["notify_text_count"] = page.get_by_text("通知质检", exact=True).count()
        info["row_html"] = row.inner_html(timeout=3000)[-3000:]
    info["js"] = [e for e in page.evaluate("performance.getEntriesByType('resource').map(r => r.name)") if "processingOutbound" in str(e)]
    info["storage"] = page.evaluate("Object.fromEntries(Object.entries(localStorage).filter(([k]) => /token|user/i.test(k)))")
    path = _out_dir(ctx) / "notify-check.json"
    path.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"check_path": str(path)}


def probe_row_menu(ctx):
    """打开指定行的「更多」菜单，落盘菜单项与行内按钮，用于核对按钮为何不渲染。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    page.locator("button.platform-status-tab").filter(has_text="待出库").first.click()
    page.wait_for_timeout(2000)
    rows = page.locator("table tbody tr").filter(has_text=out_no)
    info = {"row_count": rows.count()}
    if rows.count():
        row = rows.first
        info["row_text"] = row.inner_text(timeout=3000)
        info["row_buttons"] = [b.inner_text(timeout=500).strip() for b in row.locator("button").all()]
        more = row.locator("button.row-action-more")
        info["more_count"] = more.count()
        if more.count():
            more.first.click()
            page.wait_for_timeout(1200)
            menu = page.locator(".erp-row-action-menu-portal")
            info["menu_count"] = menu.count()
            info["menu_text"] = [m.inner_text(timeout=1500).strip() for m in menu.all()]
            info["menu_buttons"] = [b.inner_text(timeout=500).strip() for b in menu.locator("button").all()]
    info["title_10"] = page.title()
    path = _out_dir(ctx) / "row-menu-check.json"
    path.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"check_path": str(path), "menu_buttons": info.get("menu_buttons"), "row_buttons": info.get("row_buttons")}


def probe_order_action(ctx):
    """加工单列表：定位行并打开行操作，落盘弹窗。"""
    page = ctx.page
    order_no = ctx.vars["order_no"]
    action = ctx.vars.get("action") or "提交加工"
    row = page.locator("table tbody tr").filter(has_text=order_no).first
    row.wait_for(state="visible", timeout=20000)
    row.get_by_role("button", name="更多", exact=True).click()
    item = page.locator(".row-action-menu:visible").get_by_role("button", name=action, exact=True).first
    item.wait_for(state="visible", timeout=10000)
    item.click()
    page.wait_for_timeout(1500)
    data = _snapshot(page)
    path = _out_dir(ctx) / f"order-{action}-dump.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (_out_dir(ctx) / f"order-{action}-page.html").write_text(page.content(), encoding="utf-8")
    return {"dump": str(path)}


def probe_inbound_create(ctx):
    """打开加工入库「新增入库」弹窗并落盘。"""
    page = ctx.page
    page.get_by_role("button", name="新增入库", exact=True).click()
    page.wait_for_timeout(1200)
    data = _snapshot(page)
    path = _out_dir(ctx) / "inbound-create-dump.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (_out_dir(ctx) / "inbound-create-page.html").write_text(page.content(), encoding="utf-8")
    return {"dump": str(path)}


def probe_plan_qc_confirm(ctx):
    """打开加工计划「质检异常确认」并落盘。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    # 计划单号筛选，避免目标行在第二页
    field = page.locator("label.filter-field").filter(has_text="计划单号").first
    field.locator("input").fill(plan_no)
    with page.expect_response(lambda r: "/processingPlan/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=plan_no).first
    row.wait_for(state="visible", timeout=20000)
    row.get_by_role("button", name="更多", exact=True).click()
    item = page.locator(".row-action-menu:visible").get_by_role("button", name="质检异常确认", exact=True).first
    item.wait_for(state="visible", timeout=10000)
    item.click()
    page.wait_for_timeout(1200)
    data = _snapshot(page)
    path = _out_dir(ctx) / "plan-qc-confirm-dump.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    (_out_dir(ctx) / "plan-qc-confirm-page.html").write_text(page.content(), encoding="utf-8")
    return {"dump": str(path)}
