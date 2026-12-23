"""加工侧页面演示流程的可复用步骤（Playwright，跑在 flow 的 ctx.page 上）。"""

from __future__ import annotations

import json
import sys
import pathlib
import time
from datetime import datetime, timedelta
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from probe_step import fetch_all

# ---------------------------------------------------------------------------
# 观看模式（--watch）支持：impl 步骤里的点击不经过 runtime 的 pacer，
# 这里自己补黄框高亮 + 按控制条速度停顿，避免演示时“瞬间跑完”。
# ---------------------------------------------------------------------------
_PACER_ORIG = {}
_LAST_HL = {"key": None, "t": 0.0}


def _watch_active(locator) -> bool:
    try:
        return bool(locator.page.evaluate("() => !!document.getElementById('__data-tools-watch')"))
    except Exception:
        return False


def _watch_speed_ms(locator) -> int:
    try:
        page = locator.page
        value = page.evaluate(
            "() => { const h=document.getElementById('__data-tools-watch');"
            " if(!h||!h.shadowRoot) return 0;"
            " const t=(h.shadowRoot.querySelector('.speed')||{}).textContent||'';"
            " const m=t.match(/[0-9]+(?:[.][0-9]+)?/); return m?parseFloat(m[0]):0; }"
        )
        # 控制条显示的是秒（如 1.5），转毫秒；读不到时退回 1200ms
        return int(value * 1000) if value else 1200
    except Exception:
        return 1200


def _watch_highlight(locator, label: str, hold_ms: int, box=None) -> None:
    try:
        page = locator.page
        if not page.evaluate("() => !!document.getElementById('__data-tools-watch')"):
            return
        box = box or locator.bounding_box()
        if not box:
            return
        page.evaluate(
            """([x,y,w,h,label,hold]) => {
                let host = document.getElementById('__dt_impl_hl');
                if (!host) {
                    host = document.createElement('div');
                    host.id = '__dt_impl_hl';
                    host.style.cssText = 'position:fixed;pointer-events:none;z-index:2147483646;';
                    document.body.appendChild(host);
                }
                host.innerHTML = '';
                const box = document.createElement('div');
                box.style.cssText = `position:fixed;left:${x-3}px;top:${y-3}px;width:${w+6}px;height:${h+6}px;`
                    + 'border:2px solid #f7b500;border-radius:4px;box-shadow:0 0 0 2px rgba(247,181,0,.25);';
                const chip = document.createElement('div');
                chip.textContent = label;
                chip.style.cssText = `position:fixed;left:${x-3}px;top:${Math.max(2,y-26)}px;`
                    + 'background:#f7b500;color:#1f1f1f;font:12px/1.6 "Microsoft YaHei",sans-serif;'
                    + 'padding:1px 8px;border-radius:4px;white-space:nowrap;';
                host.appendChild(box);
                host.appendChild(chip);
                clearTimeout(window.__dt_impl_hl_t);
                window.__dt_impl_hl_t = setTimeout(() => host.remove(), hold);
            }""",
            [box["x"], box["y"], box["width"], box["height"], label, hold_ms],
        )
    except Exception:
        pass


def _install_impl_pacer():
    try:
        from playwright.sync_api import Locator
    except Exception:
        return
    # impl 每个步骤会重新加载本模块，必须用类级标记避免重复包装
    if getattr(Locator, "_dt_pacer_installed", False):
        return
    Locator._dt_pacer_installed = True
    Locator._dt_orig = {}
    verbs = {"click": "点击", "check": "勾选", "fill": "输入", "hover": "悬停"}

    def make(name):
        original = getattr(Locator, name)

        def wrapper(self, *args, **kwargs):
            try:
                if _watch_active(self):
                    text = ""
                    try:
                        text = (self.inner_text(timeout=800) or "").strip().split("\n")[0][:24]
                    except Exception:
                        pass
                    label = f"{verbs[name]} · {text}" if text else verbs[name]
                    hold = _watch_speed_ms(self)
                    _watch_highlight(self, label, hold)
                    if hold:
                        self.page.wait_for_timeout(hold)
            except Exception:
                pass
            return original(self, *args, **kwargs)

        setattr(Locator, name, wrapper)

    for name in ("click", "check", "fill", "hover"):
        _PACER_ORIG[name] = getattr(Locator, name)
        Locator._dt_orig[name] = getattr(Locator, name)
        make(name)


_install_impl_pacer()

DEFAULT_SKU = "MT200277-BE1s-XL/XXL"
WAREHOUSE_LABEL = "厦门普货仓"
WAREHOUSE_FILTER = "厦门"
FACTORY_LABEL = "瑞羽"
TYPE_LABEL = "贴标自动化20261111"


def _modal(page):
    loc = page.locator("section.standard-modal:visible").first
    return loc


def _field_block(page, label: str):
    blocks = page.locator("section.standard-modal:visible .modal-field-block")
    want = "".join(label.split()).lstrip("*")
    for i in range(blocks.count()):
        block = blocks.nth(i)
        try:
            text = block.locator("span.filter-label").first.inner_text(timeout=1000)
        except Exception:
            continue
        got = "".join(text.split()).lstrip("*")
        if got == want:
            return block
    labels = []
    for i in range(blocks.count()):
        try:
            labels.append(blocks.nth(i).locator("span.filter-label").first.inner_text(timeout=500).strip())
        except Exception:
            continue
    raise RuntimeError(f"找不到字段块：{label}；现有 {labels}")


def _select_option(page, block, index: int, option: str, filter_text: str | None = None,
                   multiple: bool = False):
    select = block.locator(".el-select").nth(index)
    select.click()
    if filter_text:
        page.keyboard.type(filter_text, delay=20)
    options = page.locator(".el-select-dropdown__item:visible")
    options.first.wait_for(state="visible", timeout=8000)
    # 按精确文本定位（避免「需要」命中「不需要」），定位器在点击时再解析，避免过滤后列表变化导致下标失效
    target = page.locator(".el-select-dropdown:visible").get_by_text(option, exact=True).first
    try:
        target.wait_for(state="visible", timeout=10000)
    except Exception:
        target = options.filter(has_text=option).first
        target.wait_for(state="visible", timeout=5000)
    target.click()
    # 确认选择生效：下拉框显示值里应出现该选项
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        try:
            if option in select.inner_text(timeout=1000):
                break
        except Exception:
            pass
        page.wait_for_timeout(100)
    else:
        raise RuntimeError(f"选择「{option}」后下拉框未显示该值")
    if not multiple:
        _wait_dropdowns_closed(page)


def _wait_dropdowns_closed(page, timeout: float = 8):
    """等浮层完全收起（含开合动画），避免遮挡下一次点击。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if page.locator(".el-select-dropdown:visible").count() == 0:
            return
        page.wait_for_timeout(100)
    raise RuntimeError("下拉浮层未收起")


def _wait_toast(page, text: str, timeout: int = 15000):
    page.locator(".el-message").filter(has_text=text).first.wait_for(state="visible", timeout=timeout)


def _dbg(ctx, message: str):
    try:
        path = pathlib.Path(ctx.workspace_dir) / "browser" / "probes" / "complete-debug.log"
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {message}\n")
    except Exception:
        pass


def _ensure_attachment(project_dir: Path) -> Path:
    fixture = Path(project_dir) / "scripts" / "fixtures" / "demo-attachment.pdf"
    fixture.parent.mkdir(parents=True, exist_ok=True)
    if not fixture.exists():
        fixture.write_bytes(
            b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
            b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
            b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]>>endobj\n"
            b"trailer<</Root 1 0 R>>\n%%EOF\n"
        )
    return fixture


def create_plan(ctx):
    """假设「新建加工计划」弹窗已打开：填表 → 加 SKU → 上传附件 → 提交。"""
    page = ctx.page
    sku = ctx.vars.get("sku") or DEFAULT_SKU
    qty = int(ctx.vars.get("qty") or 3)
    mode = ctx.vars.get("mode") or "OUTSOURCE"
    modal = page.locator("section.standard-modal:visible").filter(has_text="新建加工计划").first
    modal.wait_for(state="visible", timeout=15000)

    # 加工方式：库内 / 委外
    _select_option(page, _field_block(page, "加工方式"), 0, "库内加工" if mode == "INNER" else "委外加工")
    # 仓库（filterable）
    _select_option(page, _field_block(page, "仓库"), 0, WAREHOUSE_LABEL, WAREHOUSE_FILTER)
    if mode != "INNER":
        factory = ctx.vars.get("factory_label") or FACTORY_LABEL
        _select_option(page, _field_block(page, "意向加工工厂"), 0, factory, factory)
    # 加工类型（multiple）：选完点标题关闭下拉，避免浮层挡住后面的质检字段
    type_block = _field_block(page, "加工类型")
    _select_option(page, type_block, 0, ctx.vars.get("type_label") or TYPE_LABEL, multiple=True)
    modal.locator(".standard-modal-header h3").first.click()
    _wait_dropdowns_closed(page)

    # 加工前质检：默认需要 → 全检 + 备注；qc_before=N 时选不需要
    before = _field_block(page, "加工前质检")
    if str(ctx.vars.get("qc_before") or "Y").upper() == "N":
        _select_option(page, before, 0, "不需要")
    else:
        _select_option(page, before, 0, "需要")
        before.locator("input[placeholder='质检备注']").fill(ctx.vars.get("qc_before_remark") or "演示-前检")
    # 加工后质检：默认需要；qc_after=N 时选不需要
    after = _field_block(page, "加工后质检")
    if str(ctx.vars.get("qc_after") or "Y").upper() == "N":
        _select_option(page, after, 0, "不需要")
    else:
        _select_option(page, after, 0, "需要")
        _select_option(page, after, 1, "加工后产品")
        after.locator("input[placeholder='质检备注']").fill(ctx.vars.get("qc_after_remark") or "演示-后检")

    # 附件（必填）：页面自动上传
    fixture = _ensure_attachment(ctx.project_dir)
    with page.expect_response(lambda r: "/resource/oss/upload" in r.url, timeout=60000):
        modal.locator("input[type=file]").first.set_input_files(str(fixture))
    modal.locator(".procplan-file-row").first.wait_for(state="visible", timeout=20000)

    # 添加 SKU
    modal.get_by_role("button", name="添加SKU", exact=True).click()
    dialog = page.locator("section.sku-select-modal:visible")
    dialog.wait_for(state="visible", timeout=15000)
    dialog.get_by_placeholder("SKU / 名称 / SPU / 属性").fill(sku)
    with page.expect_response(lambda r: "/processingPlan/sku/pick" in r.url, timeout=30000):
        dialog.get_by_role("button", name="查询", exact=True).click()
    sku_row = dialog.locator("table tbody tr").filter(has_text=sku).first
    sku_row.wait_for(state="visible", timeout=20000)
    sku_row.locator("input.standard-checkbox").check()
    dialog.locator(".standard-modal-footer .query-btn-primary").click()
    dialog.wait_for(state="hidden", timeout=15000)

    # 计划数量
    line_row = modal.locator("section.modal-section table.detail-table tbody tr").filter(has_text=sku).first
    line_row.wait_for(state="visible", timeout=15000)
    line_row.locator("input.table-input").fill(str(qty))

    # 提交 / 保存草稿
    draft = ctx.vars.get("draft") == "Y"
    button = "保存草稿" if draft else "提交"
    url_part = "/processingPlan/draft" if draft else "/processingPlan/submit"
    with page.expect_response(lambda r: url_part in r.url, timeout=60000) as info:
        modal.locator(".standard-modal-footer").get_by_role("button", name=button, exact=True).click()
    payload = info.value.json()
    plan_id = int(payload.get("data"))
    plan_no = fetch_all("hexin_wms", "select plan_no from wms_processing_plan where id=%s", (plan_id,))[0][0]
    _wait_toast(page, "草稿" if draft else "已提交")
    return {"plan_id": plan_id, "plan_no": plan_no}


def _row(page, plan_no: str):
    row = page.locator("table tbody tr").filter(has_text=plan_no).first
    row.wait_for(state="visible", timeout=20000)
    return row


def _row_menu(page, row, name: str):
    item = None
    for attempt in range(2):
        row.get_by_role("button", name="更多", exact=True).click()
        item = page.locator(".row-action-menu:visible").get_by_role("button", name=name, exact=True).first
        try:
            item.wait_for(state="visible", timeout=6000)
            break
        except Exception:
            try:
                page.keyboard.press("Escape")
                _raw_click(page.locator("body"), position={"x": 5, "y": 5})
            except Exception:
                pass
            item = None
    if item is None:
        raise RuntimeError(f"行操作未出现：{name}")
    item.click()


def approve_plan(ctx):
    """列表里按计划单号审核（行内「更多」→ 审核）。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    row = _row(page, plan_no)
    _row_menu(page, row, "审核")
    page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary").click()
    _wait_toast(page, "成功", 20000)
    return {}


def transfer_plan(ctx):
    """列表里按计划单号执行转至仓库（行内「更多」→ 转至仓库），返回出库单 id/单号。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    row = _row(page, plan_no)
    _row_menu(page, row, "转至仓库")
    dialog = page.locator("section.standard-modal:visible").filter(has_text="按 SKU 把计划商品交给仓库").first
    dialog.wait_for(state="visible", timeout=20000)
    with page.expect_response(lambda r: "/processingPlan/transfer" in r.url, timeout=60000) as info:
        dialog.locator(".standard-modal-footer .query-btn-primary").click()
    payload = info.value.json()
    data = payload.get("data") or {}
    _wait_toast(page, "加工出库单", 20000)
    return {
        "out_id": int(data.get("outboundId")),
        "out_no": data.get("outboundNo"),
    }


def _open_picking_page(page, ctx, out_no: str):
    page.goto(ctx.vars["BASE_URL"] + "/wms/outboundOps/pickingList")
    page.wait_for_load_state("domcontentloaded")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)


def _filter_picking(page, key: str, placeholder: str = "请输入出库单号", tab: str = "全部"):
    try:
        # 页面可能已经停在目标页签，点击不再发请求
        with page.expect_response(lambda r: "/wms/pickList/list" in r.url, timeout=4000):
            page.get_by_role("tab", name=tab, exact=True).click()
    except Exception:
        pass
    expand = page.get_by_role("button", name="展开", exact=True).first
    try:
        # 搜索栏第一次展开后按钮就不在了；无条件点会白等满默认超时。
        if expand.is_visible():
            expand.click()
    except Exception:
        pass
    page.get_by_placeholder(placeholder).fill(key)
    with page.expect_response(lambda r: "/wms/pickList/list" in r.url, timeout=20000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=key).first
    row.wait_for(state="visible", timeout=20000)
    return row


def assign_picker(ctx):
    """拣货列表：按出库单号找到行 → 更多 → 分配拣货员。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    pick_no = ctx.vars.get("pick_no")
    key, placeholder = (pick_no, "请输入拣货单号") if pick_no else (out_no, "请输入出库单号")
    _open_picking_page(page, ctx, out_no)
    row = _filter_picking(page, key, placeholder)
    row.get_by_role("button", name="更多", exact=True).click()
    item = page.locator(".row-action-menu:visible").get_by_role("button", name="分配拣货员", exact=True).first
    item.wait_for(state="visible", timeout=10000)
    item.click()
    dialog = page.locator(".el-dialog:visible").filter(has_text="分配拣货员").first
    dialog.wait_for(state="visible", timeout=15000)
    dialog.locator(".el-select").first.click()
    page.keyboard.type("程序猿", delay=20)
    page.locator(".el-select-dropdown:visible").get_by_text("程序猿", exact=True).first.click()
    with page.expect_response(lambda r: "/pickList/assignPicker" in r.url, timeout=30000) as info:
        dialog.get_by_role("button", name="确定", exact=True).click()
    _wait_toast(page, "已分配", 20000)
    return {"assigned": str(info.value.ok)}


def print_picking(ctx):
    """拣货列表：按出库单号找到行 → 打印 → A4 预览里「打印并进入下一环节」。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    pick_no = ctx.vars.get("pick_no")
    key, placeholder = (pick_no, "请输入拣货单号") if pick_no else (out_no, "请输入出库单号")
    if "/outboundOps/pickingList" not in page.url:
        _open_picking_page(page, ctx, out_no)
    row = _filter_picking(page, key, placeholder, ctx.vars.get("picking_tab") or "待打印")
    row.get_by_role("button", name="打印", exact=True).click()
    dialog = page.locator(".picking-a4-print-dialog:visible")
    dialog.wait_for(state="visible", timeout=30000)
    # 浏览器打印框在自动化里会阻塞；只保留页面逻辑
    page.evaluate("window.print = () => {}")
    with page.expect_response(lambda r: "/pickList/confirmQcA4" in r.url, timeout=60000):
        dialog.get_by_role("button", name="打印并进入下一环节").click()
    dialog.wait_for(state="hidden", timeout=30000)
    _wait_toast(page, "已确认打印", 20000)
    return {}


def complete_picking(ctx):
    """拣货列表：勾选行 → 完成拣货任务 → 确认（默认按待拣数）。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    pick_no = ctx.vars.get("pick_no")
    key, placeholder = (pick_no, "请输入拣货单号") if pick_no else (out_no, "请输入出库单号")
    if "/outboundOps/pickingList" not in page.url:
        _open_picking_page(page, ctx, out_no)
    row = _filter_picking(page, key, placeholder, ctx.vars.get("picking_tab") or "全部")
    row.locator("input.standard-checkbox").first.check()
    page.get_by_role("button", name="完成拣货任务", exact=True).first.click()
    dialog = page.locator(".el-dialog.picking-complete-dialog:visible")
    dialog.wait_for(state="visible", timeout=30000)
    captured = {}
    def _capture(request):
        if "/pickList/completePick" in request.url:
            captured["body"] = request.post_data
    page.on("request", _capture)
    try:
        with page.expect_response(lambda r: "/pickList/completePick" in r.url, timeout=60000) as info:
            dialog.get_by_role("button", name="确认", exact=True).click()
    finally:
        page.remove_listener("request", _capture)
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"完成拣货失败：{json.dumps(payload, ensure_ascii=False)[:300]}；请求体 {captured.get('body')}")
    dialog.wait_for(state="hidden", timeout=30000)
    return {"complete_pick": json.dumps(payload.get("data"), ensure_ascii=False)[:400]}


def pick_and_complete(ctx):
    """拣货列表：行「更多」→ 拣货 → 保存并拣货完成。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    pick_no = ctx.vars.get("pick_no")
    key, placeholder = (pick_no, "请输入拣货单号") if pick_no else (out_no, "请输入出库单号")
    if "/outboundOps/pickingList" not in page.url:
        _open_picking_page(page, ctx, out_no)
    row = _filter_picking(page, key, placeholder, ctx.vars.get("picking_tab") or "全部")
    _row_menu(page, row, "拣货")
    dialog = page.locator(".picking-task-dialog:visible")
    dialog.wait_for(state="visible", timeout=30000)
    # 弹窗里的「本次拣货数」虽然显示了待拣数，但模型初值是 0；重新填一次触发 v-model
    inputs = dialog.locator("input.el-input__inner[type=number]")
    for i in range(inputs.count()):
        item = inputs.nth(i)
        try:
            if not item.is_visible():
                continue
            value = item.input_value()
            if value:
                item.fill(value)
        except Exception:
            continue
    # 委外加工不允许「保存并拣货完成」记缺货，走【保存】：拣齐时单据自动完成
    with page.expect_response(lambda r: "/pickList/savePick" in r.url, timeout=60000) as info:
        dialog.get_by_role("button", name="保存", exact=True).click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"拣货失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    dialog.wait_for(state="hidden", timeout=30000)
    return {"pick_message": json.dumps(payload.get("data"), ensure_ascii=False)[:300]}


def _open_outbound_page(ctx, out_no: str):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOutbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    return row


def _outbound_state(out_no: str):
    rows = fetch_all(
        "hexin_wms",
        "select o.out_status, e.packing_status from wms_order_out o "
        "left join wms_processing_outbound_ext e on e.out_id = o.id where o.out_no = %s",
        (out_no,),
    )
    return rows[0] if rows else (None, None)


def push_packing(ctx):
    """加工出库：勾选行 → 核单装箱 → 推送装箱（按单）。已推送则跳过。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    if _outbound_state(out_no)[1] in ("PACKING", "BOXED"):
        return {}
    _open_outbound_page(ctx, out_no)
    with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
        page.locator("button.platform-status-tab").filter(has_text="核单装箱").first.click()
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    row.locator("input.standard-checkbox").first.check()
    page.get_by_role("button", name="核单装箱 ▾", exact=True).first.click()
    page.locator(".el-dropdown-menu:visible").get_by_text("推送装箱", exact=False).last.click()
    dialog = page.locator("section.standard-modal:visible").filter(has_text="推送装箱").first
    dialog.wait_for(state="visible", timeout=15000)
    dialog.get_by_text("请选择装箱人", exact=True).click()
    page.keyboard.type("程序猿", delay=20)
    page.locator(".el-select-dropdown:visible").get_by_text("程序猿", exact=True).first.click()
    with page.expect_response(lambda r: "/processingOutbound/openPacking" in r.url, timeout=60000) as info:
        dialog.locator(".standard-modal-footer .query-btn-primary").click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"推送装箱失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    dialog.wait_for(state="hidden", timeout=20000)
    return {}


def complete_packing(ctx):
    """加工出库：勾选行 → 一键装箱完成（可能先弹确认框）。已装箱则跳过。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    if _outbound_state(out_no)[1] == "BOXED":
        return {}
    if "/wms/processingOutbound" not in page.url:
        _open_outbound_page(ctx, out_no)
    with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
        page.locator("button.platform-status-tab").filter(has_text="核单装箱").first.click()
    seen = {}

    def _on_response(response):
        if "/processingOutbound/completePacking" in response.url:
            seen["response"] = response

    page.on("response", _on_response)
    toast = ""
    try:
        for attempt in range(2):
            row = page.locator("table tbody tr").filter(has_text=out_no).first
            row.wait_for(state="visible", timeout=20000)
            box = row.locator("input.standard-checkbox").first
            if not box.is_checked():
                box.check()
            _dbg(ctx, f"attempt={attempt} row_checked={box.is_checked()}")
            menu = page.get_by_role("button", name="核单装箱 ▾", exact=True).first
            menu.wait_for(state="visible", timeout=10000)
            menu.click()
            item = page.locator(".el-dropdown-menu:visible").get_by_text("一键装箱完成", exact=False).last
            item.wait_for(state="visible", timeout=10000)
            try:
                _dbg(ctx, f"item_text={item.inner_text(timeout=800).strip()[:40]!r}")
            except Exception:
                pass
            item.click()
            _dbg(ctx, "item_clicked")
            # 确认框可能迟到；边等确认边等接口，确认一出现就点掉
            confirmed = False
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                if "response" in seen:
                    break
                box = page.locator(".el-message-box:visible")
                if not confirmed and box.count():
                    try:
                        _dbg(ctx, "confirm_text=" + box.first.inner_text(timeout=800).replace("\n", " ")[:80])
                    except Exception:
                        pass
                    page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary").click()
                    _dbg(ctx, "confirm_primary_clicked")
                    confirmed = True
                    continue
                page.wait_for_timeout(100)
            if "response" in seen:
                break
            msgs = page.locator(".el-message")
            if msgs.count():
                try:
                    _dbg(ctx, "toast=" + msgs.first.inner_text(timeout=800).strip()[:80])
                except Exception:
                    pass
                try:
                    toast = msgs.first.inner_text(timeout=1000).strip()
                except Exception:
                    toast = ""
            _dismiss_overlays(page)
    finally:
        page.remove_listener("response", _on_response)
    if "response" not in seen:
        state = _outbound_state(out_no)
        raise RuntimeError(f"一键装箱完成未返回响应，状态={state}，提示={toast or '无'}")
    payload = seen["response"].json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"装箱完成失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def outbound_to_wait_send(ctx):
    """加工出库：核单装箱页签 → 勾选行 → 批量操作 → 转至待出库。已待出库则跳过。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    if _outbound_state(out_no)[0] == "WAIT_SEND":
        return {}
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOutbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
        page.locator("button.platform-status-tab").filter(has_text="核单装箱").first.click()
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    row.locator("input.standard-checkbox").first.check()
    seen = {}

    def _on_response(response):
        if "/processingOutbound/toWaitSend" in response.url:
            seen["response"] = response

    page.on("response", _on_response)
    try:
        page.get_by_role("button", name="批量操作", exact=False).first.click()
        page.locator(".el-dropdown-menu:visible").get_by_text("转至待出库", exact=False).last.click()
        confirm = page.locator(".el-message-box:visible")
        try:
            confirm.wait_for(state="visible", timeout=5000)
            page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary").click()
        except Exception:
            pass
        deadline = time.monotonic() + 60
        while "response" not in seen and time.monotonic() < deadline:
            page.wait_for_timeout(100)
    finally:
        page.remove_listener("response", _on_response)
    if "response" not in seen:
        raise RuntimeError("转至待出库未返回响应")
    payload = seen["response"].json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"转至待出库失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def open_wait_send_tab(ctx):
    """加工出库列表切到「待出库」页签。"""
    page = ctx.page
    if "/wms/processingOutbound" not in page.url:
        page.goto(ctx.vars["BASE_URL"] + "/wms/processingOutbound")
    with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
        page.locator("button.platform-status-tab").filter(has_text="待出库").first.click()
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    return {}


def notify_qc(ctx):
    """加工出库「待出库」行内通知质检，返回 qc_id/qc_no。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOutbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    # 补拣后单据可能还在待核单/缺货异常，按单号在全部里找
    field = page.locator("label.filter-field").filter(has_text="加工出库单").first
    field.locator("input").fill(out_no)
    with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    # 行内只直出「详情」，其余动作在「更多」菜单里
    _row_menu(page, row, "通知质检")
    with page.expect_response(lambda r: "/processingOutbound/notifyQc" in r.url, timeout=60000) as info:
        confirm = page.locator(".el-message-box:visible")
        try:
            confirm.wait_for(state="visible", timeout=3000)
            page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary").click()
        except Exception:
            pass
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"通知质检失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    qc_id = int(payload.get("data"))
    qc_no = fetch_all("hexin_oms", "select qc_order_no from oms_qc_inspection where id=%s", (qc_id,))[0][0]
    return {"qc_id": qc_id, "qc_no": qc_no}


def ship_outbound(ctx):
    """加工出库：待出库行「更多」→ 转至已出库，返回 order_id/order_no。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    if _outbound_state(out_no)[0] != "SEND":
        page.goto(ctx.vars["BASE_URL"] + "/wms/processingOutbound")
        page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
        with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
            page.locator("button.platform-status-tab").filter(has_text="待出库").first.click()
        row = page.locator("table tbody tr").filter(has_text=out_no).first
        row.wait_for(state="visible", timeout=20000)
        _row_menu(page, row, "转至已出库")
        confirm = page.locator(".el-message-box:visible")
        try:
            confirm.wait_for(state="visible", timeout=4000)
            page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary").click()
        except Exception:
            pass
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and _outbound_state(out_no)[0] != "SEND":
            page.wait_for_timeout(200)
    orders = fetch_all(
        "hexin_wms",
        "select id, order_no from wms_processing_order where out_no = %s order by id desc limit 1",
        (out_no,),
    )
    if not orders:
        raise RuntimeError("转至已出库后没有生成加工单")
    return {"order_id": int(orders[0][0]), "order_no": orders[0][1]}


def _fill_dialog_qtys(dialog):
    """按行填「本次数量」；同一行的其他数字输入（回货异常数等）置 0。

    回货弹窗里「本次数量」和「回货异常数」共用 class，不能都按 max 填。
    """
    first = dialog.locator("input[type=number]").first
    first.wait_for(state="visible", timeout=15000)
    filled = []
    rows = dialog.locator("table.detail-table tbody tr")
    row_count = rows.count()
    if row_count:
        for i in range(row_count):
            inputs = rows.nth(i).locator("input[type=number]")
            count = inputs.count()
            for j in range(count):
                item = inputs.nth(j)
                try:
                    if not item.is_visible():
                        continue
                    if j == 0:
                        maximum = item.get_attribute("max") or item.input_value()
                        if maximum:
                            item.fill(str(maximum))
                            filled.append(str(maximum))
                    else:
                        item.fill("0")
                except Exception:
                    continue
    else:
        maximum = first.get_attribute("max") or first.input_value()
        if maximum:
            first.fill(str(maximum))
            filled.append(str(maximum))
    if not any(v and v != "0" for v in filled):
        raise RuntimeError(f"提交数量未填充：{filled}")


def _order_row(page, order_no):
    # 单号可能不在第一页，先按加工单号筛选
    field = page.locator("label.filter-field").filter(has_text="加工单").first
    field.locator("input").fill(order_no)
    with page.expect_response(lambda r: "/processingOrder/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=order_no).first
    row.wait_for(state="visible", timeout=20000)
    return row


def _open_order_page(ctx):
    page = ctx.page
    if "/wms/processingOrder" not in page.url:
        page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
        page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)


def order_submit(ctx):
    """加工单：行「更多」→ 提交加工。"""
    page = ctx.page
    order_no = ctx.vars["order_no"]
    _open_order_page(ctx)
    row = _order_row(page, order_no)
    _row_menu(page, row, "提交加工")
    dialog = page.locator("section.standard-modal:visible").filter(has_text="提交加工").first
    dialog.wait_for(state="visible", timeout=20000)
    # 加工承接人员必填（默认「不修改」）
    _select_option(page, _field_block(page, "加工承接人员"), 0, "程序猿", "程序猿")
    _fill_dialog_qtys(dialog)
    captured = {}

    def _on_request(request):
        if "/processingOrder/submit" in request.url:
            captured["request"] = request.post_data

    page.on("request", _on_request)
    try:
        with page.expect_response(lambda r: "/processingOrder/submit" in r.url, timeout=60000) as info:
            dialog.locator(".standard-modal-footer .query-btn-primary").click()
    finally:
        page.remove_listener("request", _on_request)
    payload = info.value.json()
    debug = pathlib.Path(ctx.workspace_dir) / "browser" / "probes" / "order-submit-debug.json"
    debug.write_text(json.dumps({"request": captured.get("request"), "response": payload}, ensure_ascii=False, indent=2), encoding="utf-8")
    data = payload.get("data") or {}
    if payload.get("code") not in (0, 200) or not data.get("successIds") or data.get("failures"):
        raise RuntimeError(f"提交加工失败：{json.dumps(payload, ensure_ascii=False)[:400]}")
    return {}


def order_return(ctx):
    """加工单：回货登记。"""
    page = ctx.page
    order_no = ctx.vars["order_no"]
    _open_order_page(ctx)
    row = _order_row(page, order_no)
    _row_menu(page, row, "回货登记")
    dialog = page.locator("section.standard-modal:visible").filter(has_text="回货").first
    dialog.wait_for(state="visible", timeout=20000)
    _fill_dialog_qtys(dialog)
    with page.expect_response(lambda r: "/processingOrder/return" in r.url, timeout=60000) as info:
        dialog.locator(".standard-modal-footer .query-btn-primary").click()
    payload = info.value.json()
    data = payload.get("data") or {}
    if payload.get("code") not in (0, 200) or not data.get("successIds") or data.get("failures"):
        raise RuntimeError(f"回货登记失败：{json.dumps(payload, ensure_ascii=False)[:400]}")
    return {}


def order_inner_complete(ctx):
    """加工单：库内完成。"""
    page = ctx.page
    order_no = ctx.vars["order_no"]
    _open_order_page(ctx)
    row = _order_row(page, order_no)
    _row_menu(page, row, "库内完成")
    dialog = page.locator("section.standard-modal:visible").filter(has_text="库内").first
    dialog.wait_for(state="visible", timeout=20000)
    _fill_dialog_qtys(dialog)
    with page.expect_response(lambda r: "/processingOrder/innerComplete" in r.url, timeout=60000) as info:
        dialog.locator(".standard-modal-footer .query-btn-primary").click()
    payload = info.value.json()
    data = payload.get("data") or {}
    if payload.get("code") not in (0, 200) or not data.get("successIds") or data.get("failures"):
        raise RuntimeError(f"库内完成失败：{json.dumps(payload, ensure_ascii=False)[:400]}")
    return {}


def order_submit_qc(ctx):
    """加工单：勾选后工具栏「提交加工质检」，返回 qc_ids。"""
    page = ctx.page
    order_no = ctx.vars["order_no"]
    order_id = int(ctx.vars["order_id"])
    _open_order_page(ctx)
    row = _order_row(page, order_no)
    row.locator("input.standard-checkbox").first.check()
    with page.expect_response(lambda r: "/processingOrder/submitQc" in r.url, timeout=60000) as info:
        page.get_by_role("button", name="提交加工质检", exact=True).first.click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"提交加工质检失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    rows = fetch_all(
        "hexin_oms",
        "select id, qc_order_no from oms_qc_inspection "
        "where source_doc_type='process_order' and source_doc_id=%s and status<>'pkg_cancelled' order by id desc",
        (order_id,),
    )
    return {
        "qc_ids": ",".join(str(r[0]) for r in rows),
        "qc_nos": ",".join(str(r[1]) for r in rows),
        "qc_no": str(rows[0][1]) if rows else "",
    }


def inbound_create_submit(ctx):
    """加工入库：新增入库 → 选加工出库单 → 填完工良品 → 保存并提交。返回 in_id/in_no。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    order_no = ctx.vars["order_no"]
    qty = int(ctx.vars.get("qty") or 3)
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingInbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    page.get_by_role("button", name="新增入库", exact=True).click()
    dialog = page.locator("section.standard-modal:visible").filter(has_text="新增加工入库").first
    dialog.wait_for(state="visible", timeout=20000)
    # 加工出库单
    dialog.get_by_text("请选择已出库且还有剩余未入数的出库单", exact=True).click()
    page.keyboard.type(out_no, delay=20)
    page.locator(".el-select-dropdown:visible").get_by_text(out_no, exact=False).first.click()
    # 等行明细加载
    dialog.locator("input[type=number]").first.wait_for(state="visible", timeout=20000)
    # 第一行「完工良品」填本次入库数
    inputs = dialog.locator("table.detail-table tr").first.locator("input[type=number]")
    if inputs.count() == 0:
        inputs = dialog.locator("input[type=number]")
    inputs.first.fill(str(qty))
    captured = {}

    def _on_request(request):
        if "/processingInbound/save" in request.url:
            captured["request"] = request.post_data

    page.on("request", _on_request)
    try:
        with page.expect_response(lambda r: "/processingInbound/save" in r.url, timeout=60000) as info:
            dialog.get_by_role("button", name="保存并提交", exact=True).click()
    finally:
        page.remove_listener("request", _on_request)
    payload = info.value.json()
    debug = pathlib.Path(ctx.workspace_dir) / "browser" / "probes" / "inbound-save-debug.json"
    debug.write_text(json.dumps({"request": captured.get("request"), "response": payload}, ensure_ascii=False, indent=2), encoding="utf-8")
    if payload.get("code") not in (0, 200) or not payload.get("data"):
        raise RuntimeError(f"加工入库保存失败：{json.dumps(payload, ensure_ascii=False)[:400]}")
    in_ids = payload.get("data") or []
    in_id = int(in_ids[0])
    in_no = fetch_all("hexin_wms", "select in_no from wms_order_in where id=%s", (in_id,))[0][0]
    qc_rows = fetch_all(
        "hexin_oms",
        "select qc_order_no from oms_qc_inspection "
        "where source_doc_type='process_in' and source_doc_id=%s order by id desc limit 1",
        (in_id,),
    )
    return {"in_id": in_id, "in_no": in_no, "in_qc_no": qc_rows[0][0] if qc_rows else ""}


def _inbound_action(page, in_no, button_name, url_part):
    row = page.locator("table tbody tr").filter(has_text=in_no).first
    row.wait_for(state="visible", timeout=20000)
    row.locator("input.standard-checkbox").first.check()
    seen = {}

    def _on_response(response):
        if url_part in response.url:
            seen["response"] = response

    page.on("response", _on_response)
    try:
        page.get_by_role("button", name=button_name, exact=True).first.click()
        confirm = page.locator(".el-message-box:visible")
        try:
            confirm.wait_for(state="visible", timeout=4000)
            page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary").click()
        except Exception:
            pass
        deadline = time.monotonic() + 60
        while "response" not in seen and time.monotonic() < deadline:
            page.wait_for_timeout(150)
    finally:
        page.remove_listener("response", _on_response)
    if "response" not in seen:
        raise RuntimeError(f"{button_name}未返回响应")
    payload = seen["response"].json()
    data = payload.get("data") or {}
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"{button_name}失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    if isinstance(data, dict) and data.get("failures"):
        raise RuntimeError(f"{button_name}失败：{json.dumps(data.get('failures'), ensure_ascii=False)[:300]}")
    return payload


def inbound_audit(ctx):
    """加工入库：待审核行批量审核。"""
    page = ctx.page
    in_no = ctx.vars["in_no"]
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingInbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    _inbound_action(page, in_no, "批量审核", "/processingInbound/audit")
    return {}


def inbound_putaway(ctx):
    """加工入库：批量一键上架。"""
    page = ctx.page
    in_no = ctx.vars["in_no"]
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingInbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    _inbound_action(page, in_no, "批量一键上架", "/processingInbound/putawayAll")
    return {}


def order_finish(ctx):
    """加工单：勾选后工具栏「加工完成」。"""
    page = ctx.page
    order_no = ctx.vars["order_no"]
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    row = _order_row(page, order_no)
    row.locator("input.standard-checkbox").first.check()
    seen = {}

    def _on_response(response):
        if "/processingOrder/finish" in response.url:
            seen["response"] = response

    page.on("response", _on_response)
    try:
        page.locator("button.toolbar-action-btn").filter(has_text="加工完成").first.click()
        confirmed = False
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if "response" in seen:
                break
            box = page.locator(".el-message-box:visible")
            if not confirmed and box.count():
                page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary").click()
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
        raise RuntimeError(f"加工完成失败：{json.dumps(payload, ensure_ascii=False)[:400]}")
    return {}


def qc_pass(ctx):
    """包裹质检详情：分配 → 执行 → 提交合格（加工来源与订单来源通用）。"""
    return _do_qc_pass(ctx, ctx.vars["qc_no"])


def qc_pass_inbound(ctx):
    """加工入库后检：用 inbound_create_submit 返回的 in_qc_no。"""
    return _do_qc_pass(ctx, ctx.vars["in_qc_no"])


def _do_qc_pass(ctx, qc_no):
    page = ctx.page
    inspector = ctx.vars.get("inspector") or "程序猿"
    page.goto(ctx.vars["BASE_URL"] + "/purchase/qc/packageQc")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    row = page.locator("table tbody tr").filter(has_text=qc_no).first
    row.wait_for(state="visible", timeout=20000)
    row.get_by_role("button", name="详情", exact=True).click()
    page.locator(".el-form-item__label:has-text('质检部备注')").first.wait_for(state="visible", timeout=60000)
    page.get_by_text("请选择质检员", exact=True).first.click()
    page.locator(".el-select-dropdown__item:visible").first.wait_for(state="visible", timeout=8000)
    page.locator(".el-select-dropdown:visible").get_by_text(inspector, exact=True).first.click()
    with page.expect_response(lambda r: "/oms/packageQc/assign" in r.url, timeout=60000) as info:
        page.locator(".package-qc-footer .query-btn-primary").click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"质检分配失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    # 回到列表重新进详情
    page.goto(ctx.vars["BASE_URL"] + "/purchase/qc/packageQc")
    row = page.locator("table tbody tr").filter(has_text=qc_no).first
    row.wait_for(state="visible", timeout=20000)
    row.get_by_role("button", name="详情", exact=True).click()
    page.get_by_role("tab", name="质检执行").click()
    page.get_by_role("button", name="提交结果", exact=True).first.wait_for(state="visible", timeout=60000)
    with page.expect_response(lambda r: "/oms/packageQc/submit" in r.url, timeout=60000) as info:
        page.get_by_role("button", name="提交结果", exact=True).click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"提交质检结果失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def plan_status_check(ctx):
    """断言加工计划已完成。"""
    plan_no = ctx.vars["plan_no"]
    rows = fetch_all("hexin_wms", "select status from wms_processing_plan where plan_no=%s", (plan_no,))
    if not rows or rows[0][0] != "FINISHED":
        raise RuntimeError(f"计划 {plan_no} 未完成：{rows}")
    return {"plan_status": "FINISHED"}


def _open_plan_page(ctx, plan_no):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingPlan")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    field = page.locator("label.filter-field").filter(has_text="计划单号").first
    field.locator("input").fill(plan_no)
    with page.expect_response(lambda r: "/processingPlan/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=plan_no).first
    row.wait_for(state="visible", timeout=20000)
    return row


def plan_qc_confirm(ctx):
    """加工计划：质检异常确认（前检只发合格品、不补拣）。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    if int(plan_no[-3:] if plan_no[-3:].isdigit() else -1) < 0:
        pass
    row = _open_plan_page(ctx, plan_no)
    _row_menu(page, row, "质检异常确认")
    dialog = page.locator("section.standard-modal:visible").filter(has_text="质检异常确认").first
    dialog.wait_for(state="visible", timeout=20000)
    way = ctx.vars.get("way") or "只发合格品"
    dialog.get_by_text(way, exact=True).first.click()
    if ctx.vars.get("repick") == "Y":
        try:
            yes = dialog.get_by_text("是", exact=True).first
            if yes.is_visible():
                yes.click()
        except Exception:
            pass
    is_after = way in ("疵品可用", "疵品不可用")
    button = "确认后检" if is_after else "确认前检"
    url_part = "/processingPlan/qcAfterConfirm" if is_after else "/processingPlan/qcBeforeConfirm"
    with page.expect_response(lambda r: url_part in r.url, timeout=60000) as info:
        dialog.get_by_role("button", name=button, exact=True).click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"质检异常确认失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def plan_replenish(ctx):
    """加工计划：补货处理确认（不补货）。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    row = _open_plan_page(ctx, plan_no)
    _row_menu(page, row, "补货处理确认")
    dialog = page.locator("section.standard-modal:visible").filter(has_text="补货处理").first
    dialog.wait_for(state="visible", timeout=20000)
    try:
        dialog.get_by_text("确认不补货", exact=True).first.click()
    except Exception:
        pass
    with page.expect_response(lambda r: "/processingPlan/qcReplenishConfirm" in r.url, timeout=60000) as info:
        dialog.locator(".standard-modal-footer .query-btn-primary").click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"补货处理确认失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def plan_cancel(ctx):
    """加工计划：作废（含作废原因）。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    row = _open_plan_page(ctx, plan_no)
    _row_menu(page, row, "作废")
    dialog = page.locator("section.standard-modal:visible").filter(has_text="作废").first
    dialog.wait_for(state="visible", timeout=20000)
    dialog.get_by_placeholder("请填写作废原因").fill(ctx.vars.get("reason") or "演示-作废")
    with page.expect_response(lambda r: "/processingPlan/cancel" in r.url, timeout=60000) as info:
        dialog.locator(".standard-modal-footer .query-btn-primary").click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"计划作废失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def plan_terminate(ctx):
    """加工计划：终结（含终结原因）。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    row = _open_plan_page(ctx, plan_no)
    _row_menu(page, row, "终结加工计划")
    dialog = page.locator("section.standard-modal:visible").filter(has_text="终结").first
    dialog.wait_for(state="visible", timeout=20000)
    dialog.get_by_placeholder("请填写终结原因").fill(ctx.vars.get("reason") or "演示-终结")
    with page.expect_response(lambda r: "/processingPlan/terminate" in r.url, timeout=60000) as info:
        dialog.locator(".standard-modal-footer .query-btn-primary").click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"计划终结失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def return_rack_one_click(ctx):
    """返架中心：待返架行 → 打开抽屉 → 一键返架。"""
    page = ctx.page
    task_no = ctx.vars["task_no"]
    page.goto(ctx.vars["BASE_URL"] + "/wms/outboundOps/returnRack")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    with page.expect_response(lambda r: "/wms/returnRack/list" in r.url, timeout=30000):
        page.locator("button.return-rack-status-tab").filter(has_text="待返架").first.click()
    row = page.locator("table tbody tr").filter(has_text=task_no).first
    row.wait_for(state="visible", timeout=20000)
    row.locator("button.row-action-primary").first.click()
    page.get_by_role("button", name="一键返架", exact=True).first.wait_for(state="visible", timeout=20000)
    seen = {}

    def _on_response(response):
        if "/oneClickReturn" in response.url:
            seen["response"] = response

    page.on("response", _on_response)
    try:
        page.get_by_role("button", name="一键返架", exact=True).first.click()
        confirm = page.locator(".el-message-box:visible")
        try:
            confirm.wait_for(state="visible", timeout=4000)
            page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary").click()
        except Exception:
            pass
        deadline = time.monotonic() + 60
        while "response" not in seen and time.monotonic() < deadline:
            page.wait_for_timeout(150)
    finally:
        page.remove_listener("response", _on_response)
    if "response" not in seen:
        raise RuntimeError("一键返架未返回响应")
    payload = seen["response"].json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"一键返架失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def plan_submit_draft(ctx):
    """加工计划草稿：行「更多」→ 提交审核。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    row = _open_plan_page(ctx, plan_no)
    seen = {}

    def _on_response(response):
        if "/processingPlan/submit" in response.url:
            seen["response"] = response

    page.on("response", _on_response)
    try:
        _row_menu(page, row, "提交审核")
        deadline = time.monotonic() + 60
        while "response" not in seen and time.monotonic() < deadline:
            page.wait_for_timeout(150)
    finally:
        page.remove_listener("response", _on_response)
    if "response" not in seen:
        raise RuntimeError("提交审核未返回响应")
    payload = seen["response"].json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"提交审核失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def plan_reject(ctx):
    """加工计划：审核不通过（含原因）。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    row = _open_plan_page(ctx, plan_no)
    _row_menu(page, row, "驳回")
    dialog = page.locator("section.standard-modal:visible").filter(has_text="审核不通过").first
    dialog.wait_for(state="visible", timeout=20000)
    dialog.get_by_placeholder("请填写不通过原因").fill(ctx.vars.get("reason") or "演示-驳回")
    with page.expect_response(lambda r: "/processingPlan/reject" in r.url, timeout=60000) as info:
        dialog.locator(".standard-modal-footer .query-btn-primary").click()
    payload = info.value.json()
    data = payload.get("data") or {}
    if payload.get("code") not in (0, 200) or data.get("failures"):
        raise RuntimeError(f"驳回失败：{json.dumps(payload, ensure_ascii=False)[:400]}")
    return {}


def plan_edit(ctx):
    """加工计划：编辑并保存草稿。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    row = _open_plan_page(ctx, plan_no)
    _row_menu(page, row, "编辑")
    dialog = page.locator("section.standard-modal:visible").filter(has_text="编辑加工计划").first
    dialog.wait_for(state="visible", timeout=20000)
    remark = dialog.locator("input[placeholder='请输入备注']").first
    if remark.count():
        remark.fill(ctx.vars.get("remark") or "演示-编辑草稿")
    with page.expect_response(lambda r: "/processingPlan/draft" in r.url, timeout=60000) as info:
        dialog.locator(".standard-modal-footer").get_by_role("button", name="保存草稿", exact=True).click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"编辑保存失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def plan_log(ctx):
    """加工计划：打开操作日志抽屉。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    row = _open_plan_page(ctx, plan_no)
    _row_menu(page, row, "操作日志")
    page.locator(".biz-key-oper-log-drawer:visible").first.wait_for(state="visible", timeout=20000)
    return {}


def _overlay_open(page) -> bool:
    for sel in ("section.standard-modal:visible", ".el-dialog:visible", ".el-message-box:visible",
                ".el-drawer:visible", ".row-action-menu:visible"):
        if page.locator(sel).count():
            return True
    return False


def _raw_click(locator, **kwargs):
    try:
        from playwright.sync_api import Locator
        original = getattr(Locator, "_dt_orig", {}).get("click")
    except Exception:
        original = None
    if original is not None:
        return original(locator, **kwargs)
    return locator.click(**kwargs)


def _dismiss_overlays(page):
    for _ in range(4):
        if not _overlay_open(page):
            return
        clicked = False
        for sel in (
            "section.standard-modal:visible .standard-modal-close",
            ".el-dialog:visible .el-dialog__headerbtn",
            ".el-message-box:visible .el-button--default",
            ".el-drawer:visible .el-drawer__close-btn",
        ):
            loc = page.locator(sel)
            if loc.count():
                try:
                    _raw_click(loc.first)
                    clicked = True
                    break
                except Exception:
                    continue
        if not clicked:
            try:
                page.keyboard.press("Escape")
                _raw_click(page.locator("body"), position={"x": 5, "y": 5})
            except Exception:
                pass
        page.wait_for_timeout(250)


def _toolbar_menu(page, button_text, item_text):
    button = page.locator("button.toolbar-action-btn").filter(has_text=button_text).first
    if button.count() == 0:
        button = page.get_by_role("button", name=button_text, exact=False).first
    button.click()
    item = page.locator(".el-dropdown-menu:visible").get_by_text(item_text, exact=False).last
    item.wait_for(state="visible", timeout=8000)
    item.click()


def _tour(page, actions, ctx=None, tag="tour", optional=()):
    """依次执行 (打开函数, 名称)，每次打开后关闭浮层；optional 中的动作只记录不判失败。"""
    failures = []
    skipped = []
    for opener, name in actions:
        try:
            opener()
            # 等浮层或提示出现（导出、清标签这类只有 toast）
            deadline = time.monotonic() + 8
            seen = False
            while time.monotonic() < deadline:
                if _overlay_open(page) or page.locator(".el-message").count():
                    seen = True
                    break
                page.wait_for_timeout(150)
            if not seen:
                (skipped if name in optional else failures).append(name)
            _dismiss_overlays(page)
            page.wait_for_timeout(300)
        except Exception as exc:
            (skipped if name in optional else failures).append(f"{name}: {str(exc)[:80]}")
            _dismiss_overlays(page)
    if ctx is not None:
        debug = pathlib.Path(ctx.workspace_dir) / "browser" / "probes" / f"{tag}.json"
        debug.write_text(json.dumps({"failures": failures, "skipped": skipped}, ensure_ascii=False, indent=2), encoding="utf-8")
    if failures:
        raise RuntimeError("巡检未打开：" + "；".join(failures))
    return failures


def _toolbar_button(page, text):
    button = page.locator("button.toolbar-action-btn").filter(has_text=text).first
    if button.count() == 0:
        button = page.locator(".query-view-toolbar button").filter(has_text=text).first
    button.click()


def tour_outbound_actions(ctx):
    """加工出库页长尾动作巡检：标签/转派/备注/日志/打印/导出/导入装箱。"""
    page = ctx.page
    out_no = ctx.vars["out_no"]
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOutbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    # 单号可能不在第一页，先按加工出库单筛选
    field = page.locator("label.filter-field").filter(has_text="加工出库单").first
    field.locator("input").fill(out_no)
    with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    row.locator("input.standard-checkbox").first.check()
    actions = [
        (lambda: _toolbar_menu(page, "批量操作", "添加标签"), "添加标签"),
        (lambda: _toolbar_menu(page, "批量操作", "清除标签"), "清除标签"),
        (lambda: _toolbar_menu(page, "更多操作", "转派定制员"), "转派定制员"),
        (lambda: _row_menu(page, row, "仓储备注"), "仓储备注"),
        (lambda: _row_menu(page, row, "操作日志"), "操作日志"),
        (lambda: _row_menu(page, row, "下载附件"), "下载附件"),
        (lambda: _toolbar_menu(page, "导出", "出库明细"), "导出出库明细"),
        (lambda: (_toolbar_button(page, "打印"), page.locator(".el-dropdown-menu:visible").get_by_text("按单拣货单", exact=False).last.click()), "打印按单拣货单"),
    ]
    failures = _tour(page, actions, ctx, "outbound-tour", optional=("下载附件", "导出出库明细"))
    with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
        page.locator("button.platform-status-tab").filter(has_text="核单装箱").first.click()
    packing_actions = [
        (lambda: _toolbar_menu(page, "核单装箱 ▾", "导入装箱数据"), "导入装箱数据"),
        (lambda: _toolbar_menu(page, "核单装箱 ▾", "清空装箱数据"), "清空装箱数据"),
    ]
    failures += _tour(page, packing_actions, ctx, "outbound-packing-tour")
    return {"tour_failures": "|".join(failures)}


def _filter_order_row(page, order_no):
    field = page.locator("label.filter-field").filter(has_text="加工单").first
    field.locator("input").fill(order_no)
    with page.expect_response(lambda r: "/processingOrder/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=order_no).first
    row.wait_for(state="visible", timeout=20000)
    return row


def tour_order_actions(ctx):
    """加工单页长尾巡检：转派/差异确认/编辑/作废/二次加工/返单/日志/导出。"""
    page = ctx.page
    wait_no = ctx.vars.get("order_no_wait") or ctx.vars["order_no"]
    done_no = ctx.vars.get("order_no_done") or wait_no
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)

    row = _filter_order_row(page, wait_no)
    wait_actions = [
        (lambda: _row_menu(page, row, "编辑"), "编辑"),
        (lambda: _row_menu(page, row, "作废"), "作废"),
        (lambda: _row_menu(page, row, "日志"), "操作日志"),
        (lambda: _row_menu(page, row, "下载附件"), "下载附件"),
        (lambda: _toolbar_button(page, "转派加工人"), "转派加工人"),
        (lambda: _toolbar_button(page, "转派定制员"), "转派定制员"),
        (lambda: _toolbar_menu(page, "导出", "任务明细"), "导出任务明细"),
    ]
    failures = _tour(page, wait_actions, ctx, "order-wait-tour", optional=("下载附件",))

    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    row2 = _filter_order_row(page, done_no)
    done_actions = [
        (lambda: _toolbar_button(page, "差异确认"), "差异确认"),
        (lambda: _row_menu(page, row2, "二次加工"), "二次加工"),
        (lambda: _row_menu(page, row2, "返单"), "返单"),
    ]
    failures += _tour(page, done_actions, ctx, "order-done-tour")
    return {"tour_failures": "|".join(failures)}


def _filter_inbound_row(page, in_no):
    field = page.locator("label.filter-field").filter(has_text="入库单").first
    field.locator("input").fill(in_no)
    with page.expect_response(lambda r: "/processingInbound/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=in_no).first
    row.wait_for(state="visible", timeout=20000)
    return row


def tour_inbound_actions(ctx):
    """加工入库页长尾巡检：编辑/备注/打印/作废/二次加工/批量作废/导出。"""
    page = ctx.page
    in_no = ctx.vars["in_no"]
    in_no_listed = ctx.vars.get("in_no_listed") or in_no
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingInbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)

    row = _filter_inbound_row(page, in_no)
    actions = [
        (lambda: _row_menu(page, row, "编辑"), "编辑"),
        (lambda: _row_menu(page, row, "备注"), "备注"),
        (lambda: _row_menu(page, row, "打印"), "打印"),
        (lambda: _row_menu(page, row, "作废"), "作废"),
        (lambda: _toolbar_menu(page, "导出", "入库单列表"), "导出列表"),
    ]
    failures = _tour(page, actions, ctx, "inbound-tour", optional=("导出列表",))

    page.goto(ctx.vars["BASE_URL"] + "/wms/processingInbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    row2 = _filter_inbound_row(page, in_no_listed)
    row2.locator("input.standard-checkbox").first.check()
    more_actions = [
        (lambda: _row_menu(page, row2, "二次加工"), "二次加工"),
        (lambda: _toolbar_button(page, "批量作废"), "批量作废"),
    ]
    failures += _tour(page, more_actions, ctx, "inbound-more-tour")
    return {"tour_failures": "|".join(failures)}


def plan_exports(ctx):
    """加工计划：导出列表与明细（下载类动作，不校验浮层）。"""
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingPlan")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    for item in ("加工计划列表", "加工计划明细"):
        _toolbar_menu(page, "导出", item)
        page.wait_for_timeout(1000)
        _dismiss_overlays(page)
    return {}


def inbound_import_dialog(ctx):
    """加工入库：新增弹窗里的导入入库数据 / 下载模板。"""
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingInbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    page.get_by_role("button", name="新增入库", exact=True).click()
    dialog = page.locator("section.standard-modal:visible").filter(has_text="新增加工入库").first
    dialog.wait_for(state="visible", timeout=20000)
    for name in ("下载模板", "导入入库数据"):
        try:
            dialog.get_by_role("button", name=name, exact=True).click()
            page.wait_for_timeout(800)
        except Exception:
            pass
    _dismiss_overlays(page)
    return {}


def smoke_downloads(ctx):
    """打印/导出的下载冒烟：点开每个菜单项，记录下载或提示，不校验文件内容。"""
    page = ctx.page
    page.evaluate("window.print = () => {}")
    tab = ctx.vars.get("tab")
    if tab:
        with page.expect_response(lambda r: "/list" in r.url, timeout=30000):
            page.locator("button.platform-status-tab").filter(has_text=tab).first.click()
    downloads = []
    page.on("download", lambda d: downloads.append(d.suggested_filename))
    targets = ctx.vars.get("targets") or ""
    results = []
    for item in [x.strip() for x in targets.split(",") if x.strip()]:
        try:
            _toolbar_menu(page, ctx.vars.get("menu") or "打印", item)
            deadline = time.monotonic() + int(ctx.vars.get("wait_s") or 8)
            seen = False
            while time.monotonic() < deadline:
                if _overlay_open(page) or page.locator(".el-message").count() or downloads:
                    seen = True
                    break
                page.wait_for_timeout(150)
            results.append(f"{item}:{'ok' if seen else 'miss'}")
            _dismiss_overlays(page)
        except Exception as exc:
            results.append(f"{item}:err({str(exc)[:40]})")
            _dismiss_overlays(page)
    debug = pathlib.Path(ctx.workspace_dir) / "browser" / "probes" / "download-smoke.json"
    debug.write_text(json.dumps({"results": results, "downloads": downloads}, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"smoke_results": "|".join(results), "downloads": ",".join(downloads)}


def order_diff_confirm(ctx):
    """加工单：勾选行 → 工具栏「差异确认」→ 填原因。"""
    page = ctx.page
    order_no = ctx.vars["order_no"]
    _open_order_page(ctx)
    row = _order_row(page, order_no)
    row.locator("input.standard-checkbox").first.check()
    with page.expect_response(lambda r: "/processingOrder/diffConfirm" in r.url, timeout=60000) as info:
        page.locator("button.toolbar-action-btn").filter(has_text="差异确认").first.click()
        dialog = page.locator("section.standard-modal:visible").filter(has_text="差异确认").first
        dialog.wait_for(state="visible", timeout=20000)
        dialog.get_by_placeholder("必填，最多 150 字").fill(ctx.vars.get("reason") or "演示-差异确认")
        _fill_dialog_qtys(dialog)
        dialog.locator(".standard-modal-footer .query-btn-primary").click()
    payload = info.value.json()
    data = payload.get("data") or {}
    if payload.get("code") not in (0, 200) or data.get("failures"):
        raise RuntimeError(f"差异确认失败：{json.dumps(payload, ensure_ascii=False)[:400]}")
    return {}


def _order_child_dialog(page, kind_text):
    dialog = page.locator("section.standard-modal:visible").filter(has_text=kind_text).first
    dialog.wait_for(state="visible", timeout=20000)
    _fill_dialog_qtys(dialog)
    dialog.locator(".standard-modal-footer .query-btn-primary").click()


def order_second_process(ctx):
    """加工单：行「更多」→ 二次加工。"""
    page = ctx.page
    order_no = ctx.vars["order_no"]
    _open_order_page(ctx)
    row = _order_row(page, order_no)
    _row_menu(page, row, "二次加工")
    with page.expect_response(lambda r: "/processingOrder/secondProcess" in r.url, timeout=60000) as info:
        _order_child_dialog(page, "二次加工")
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"二次加工失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def order_reissue(ctx):
    """加工单：行「更多」→ 返单。"""
    page = ctx.page
    order_no = ctx.vars["order_no"]
    _open_order_page(ctx)
    row = _order_row(page, order_no)
    _row_menu(page, row, "返单")
    with page.expect_response(lambda r: "/processingOrder/reIssue" in r.url, timeout=60000) as info:
        _order_child_dialog(page, "返单")
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"返单失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def order_cancel(ctx):
    """加工单：行「更多」→ 作废（原因选填）。"""
    page = ctx.page
    order_no = ctx.vars["order_no"]
    _open_order_page(ctx)
    row = _order_row(page, order_no)
    _row_menu(page, row, "作废")
    dialog = page.locator("section.standard-modal:visible").filter(has_text="作废").first
    dialog.wait_for(state="visible", timeout=20000)
    try:
        dialog.get_by_placeholder("行内作废选填，最多 150 字").fill(ctx.vars.get("reason") or "演示-作废")
    except Exception:
        pass
    with page.expect_response(lambda r: "/processingOrder/cancel" in r.url, timeout=60000) as info:
        dialog.locator(".standard-modal-footer .query-btn-primary").click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"加工单作废失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    return {}


def approve_plan_debug(ctx):
    """审核计划并打印接口业务码（调试用）。"""
    page = ctx.page
    plan_no = ctx.vars["plan_no"]
    row = _row(page, plan_no)
    _row_menu(page, row, "审核")
    with page.expect_response(lambda r: "/processingPlan/approve" in r.url, timeout=60000) as info:
        page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary").click()
    body = info.value.json()
    data = body.get("data") or {}
    if int(body.get("code", -1)) != 200 or data.get("failures"):
        raise RuntimeError(f"审核结果：{str(body)[:800]}")
    _wait_toast(page, "成功", 20000)


def assert_inventory(ctx):
    """按加工计划校验库存汇总的已拣/已占/缺货（不经过页面，直接核对 wms_inventory_summary）。"""
    from decimal import Decimal

    plan_no = ctx.vars["plan_no"]
    rows = fetch_all("hexin_wms",
                     "select warehouse_id from wms_processing_plan where plan_no=%s", (plan_no,))
    if not rows:
        raise AssertionError(f"加工计划不存在：{plan_no}")
    wh = int(rows[0][0])
    sku = ctx.vars.get("sku")
    if not sku:
        sku = fetch_all(
            "hexin_wms",
            "select l.sku from wms_processing_plan_line l join wms_processing_plan p on p.id=l.plan_id "
            "where p.plan_no=%s order by l.id limit 1", (plan_no,))[0][0]
    inv = fetch_all(
        "hexin_wms",
        "select qty_available, qty_allocated, qty_picked, qty_shortage from wms_inventory_summary "
        "where warehouse_id=%s and sku=%s and del_flag='0'", (wh, sku))
    if not inv:
        raise AssertionError(f"库存行不存在：warehouse={wh} sku={sku}")
    avail, alloc, picked, shortage = inv[0]
    print(f"[inventory] {sku} wh={wh} 可用={avail} 已占={alloc} 已拣={picked} 缺货={shortage}", flush=True)

    def _check(name, actual, expect):
        if expect is None or str(expect) == "":
            return
        if Decimal(str(actual)) != Decimal(str(expect)):
            raise AssertionError(f"{name} 不符：期望 {expect}，实际 {actual}（{sku} wh={wh}）")

    _check("已拣", picked, ctx.vars.get("expect_picked"))
    _check("已占", alloc, ctx.vars.get("expect_allocated"))
    _check("缺货", shortage, ctx.vars.get("expect_shortage"))
    return {"picked": str(picked), "allocated": str(alloc), "available": str(avail)}


def check_picked_detail(ctx):
    """库存查询：按 SKU 打开「已拣数量」穿透明细，断言存在指定拣货单/数量的加工行。"""
    page = ctx.page
    sku = ctx.vars["sku"]
    expect_qty = ctx.vars.get("expect_qty")
    picking_no = ctx.vars.get("picking_no")

    page.goto(ctx.vars["BASE_URL"] + "/wms/stock/inventory")
    page.wait_for_load_state("domcontentloaded")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)

    # 展开查询区并填 SKU
    expand = page.get_by_role("button", name="展开", exact=True).first
    try:
        if expand.is_visible():
            expand.click()
    except Exception:
        pass
    field = page.locator("label.filter-field").filter(has_text="SKU").first
    inp = field.locator("input").first
    try:
        inp.wait_for(state="visible", timeout=3000)
    except Exception:
        if expand.is_visible():
            expand.click()
        inp.wait_for(state="visible", timeout=10000)
    inp.fill(sku)
    with page.expect_response(lambda r: "/inventorySummary/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()

    row = page.locator("table tbody tr").filter(has_text=sku).first
    row.wait_for(state="visible", timeout=20000)

    headers = page.locator("table thead th")
    idx = None
    for i in range(headers.count()):
        try:
            if "已拣" in headers.nth(i).inner_text():
                idx = i
                break
        except Exception:
            continue
    if idx is None:
        raise AssertionError("库存列表找不到「已拣」列")
    # 同一 SKU 可能有多仓库存行；取已拣数 > 0（有穿透链接）的那一行
    rows = page.locator("table tbody tr").filter(has_text=sku)
    link = None
    for i in range(rows.count()):
        cand = rows.nth(i).locator("td").nth(idx).locator("button.qty-detail-link").first
        try:
            cand.wait_for(state="visible", timeout=1500)
            link = cand
            break
        except Exception:
            continue
    if link is None:
        raise AssertionError(f"库存列表里 {sku} 没有已拣数大于 0 的行（无法打开明细）")
    link.click()

    dialog = page.locator(".standard-modal.inventory-qty-detail-modal:visible").first
    dialog.wait_for(state="visible", timeout=15000)
    # 等明细接口返回（弹窗先显示「加载中…」）
    try:
        dialog.get_by_text("加载中").first.wait_for(state="hidden", timeout=20000)
    except Exception:
        pass
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if dialog.locator("table tbody tr").count() > 0:
            break
        page.wait_for_timeout(200)
    title = dialog.locator("h3").first.inner_text().strip()
    body = dialog.inner_text()
    print(f"[picked-detail] {title} :: {body[:200]}", flush=True)
    if expect_qty is not None and expect_qty != "":
        dlg_rows = dialog.locator("table tbody tr")
        matched = False
        for i in range(dlg_rows.count()):
            text = dlg_rows.nth(i).inner_text()
            if str(expect_qty) in text.split() or f" {expect_qty}" in text or text.strip().endswith(str(expect_qty)):
                matched = True
                break
        if not matched:
            raise AssertionError(f"已拣明细里没有数量为 {expect_qty} 的行：{body[:300]}")
    if picking_no:
        if picking_no not in body:
            raise AssertionError(f"已拣明细里没有拣货单 {picking_no}：{body[:300]}")
    dialog.locator(".standard-modal-close").first.click()
    return {"title": title}


def submit_qc_with_defect(ctx):
    """加工来源包裹质检：分配 → 执行 → 录入疵品行件数 → 提交结果（用于前检疵品链路）。"""
    page = ctx.page
    qc_no = ctx.vars["qc_no"]
    defect_qty = str(ctx.vars.get("defect_qty") or "1")
    inspector = ctx.vars.get("inspector") or "程序猿"
    base = ctx.vars["BASE_URL"]

    page.goto(base + "/purchase/qc/packageQc")
    page.wait_for_load_state("domcontentloaded")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    row = page.locator("table tbody tr").filter(has_text=qc_no).first
    row.wait_for(state="visible", timeout=20000)
    row.get_by_role("button", name="详情").click()
    page.locator(".el-form-item__label:has-text('质检部备注')").wait_for(state="visible", timeout=180000)

    if page.get_by_text("请选择质检员", exact=True).count() > 0:
        page.get_by_text("请选择质检员", exact=True).click()
        page.locator(".el-select-dropdown__item:visible").filter(has_text=inspector).first.click()
        page.locator(".package-qc-footer .query-btn-primary").click()
        page.get_by_text("待执行", exact=False).first.wait_for(state="visible", timeout=30000)
        page.goto(base + "/purchase/qc/packageQc")
        page.locator("table tbody tr").filter(has_text=qc_no).first.wait_for(state="visible", timeout=30000)
        page.locator("table tbody tr").filter(has_text=qc_no).first.get_by_role("button", name="详情").click()
    page.get_by_role("tab", name="质检执行").click()
    page.get_by_role("button", name="提交结果").wait_for(state="visible", timeout=180000)

    # 添加疵品行 → 选不良品分类 → 点数量标签录各 SKU 件数
    page.get_by_role("button", name="添加疵品行", exact=True).click()
    page.wait_for_timeout(300)
    page.locator("td .standard-select").last.click()
    page.locator(".el-select-dropdown:visible .el-select-dropdown__item").first.click()
    page.locator("button.qc-defect-count-tag").last.click()
    dlg = page.locator(".standard-modal:visible").filter(has_text="填写疵品数").first
    dlg.wait_for(state="visible", timeout=15000)
    inp = dlg.locator("table tbody tr input.table-input").first
    inp.fill(defect_qty)
    dlg.locator(".standard-modal-footer button").last.click()

    page.get_by_role("button", name="提交结果").click()
    page.get_by_text("完成", exact=False).first.wait_for(state="visible", timeout=60000)
    return {"qc_no": qc_no}
