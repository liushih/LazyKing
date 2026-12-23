"""T-18064 test 环境页面核验：展示 B2D 已封箱/待发货的按箱、按批次装箱明细预览。"""

from __future__ import annotations

import json
from pathlib import Path

NOT_PACK_NO = "WOS26121701740"


def _evidence_dir(ctx) -> Path:
    path = Path(ctx.workspace_dir) / "browser" / "evidence" / "t18064"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _shot(ctx, name: str) -> None:
    path = _evidence_dir(ctx) / name
    ctx.page.screenshot(path=str(path), full_page=False)
    print(f"截图：{path}")


def _ensure_field(page, key: str):
    field = page.locator(f'label[data-query-field-key="{key}"] textarea:visible')
    if field.count() == 0:
        button = page.get_by_role("button", name="展开", exact=True)
        if button.count() > 0:
            ctx_btn = button.last
            ctx_btn.click()
        field = page.locator(f'label[data-query-field-key="{key}"] textarea:visible')
    field.first.wait_for(state="visible", timeout=10000)
    return field.first


def _switch_tab(ctx, tab_key: str, url_match: str) -> None:
    page = ctx.page
    btn = page.locator(f"button.erp-view-tabs__item[data-tab-key='{tab_key}']")
    btn.wait_for(state="visible", timeout=15000)
    with page.expect_response(
        lambda r: "/wms/pickingPlan/list" in r.url and url_match in r.url and r.status == 200,
        timeout=30000,
    ):
        ctx.watch.click(btn)
    page.wait_for_timeout(800)


def _search_order(ctx, out_no: str, url_match: str) -> None:
    page = ctx.page
    field = _ensure_field(page, "outboundOrderNo")
    ctx.watch.fill(field, out_no)
    search = page.get_by_role("button", name="搜索", exact=True).last
    with page.expect_response(
        lambda r: "/wms/pickingPlan/list" in r.url and url_match in r.url and r.status == 200,
        timeout=30000,
    ):
        ctx.watch.click(search)
    page.wait_for_timeout(600)
    row = page.locator("table.picking-plan-table tbody tr", has_text=out_no).first
    row.wait_for(state="visible", timeout=30000)


def _check_row(ctx, out_no: str) -> None:
    page = ctx.page
    row = page.locator("table.picking-plan-table tbody tr", has_text=out_no).first
    row.wait_for(state="visible", timeout=30000)
    checkbox = row.locator("input.standard-checkbox").first
    if checkbox.is_checked():
        return
    checkbox.evaluate("el => el.click()")
    page.wait_for_function("el => el.checked", arg=checkbox.element_handle(), timeout=5000)
    print(f"已勾选 {out_no}")


def _open_dialog_btn(ctx, label: str) -> None:
    page = ctx.page
    btn = page.get_by_role("button", name=label, exact=True).first
    btn.wait_for(state="visible", timeout=10000)
    with page.expect_response(
        lambda r: "/wms/printTask/packDetail/preview" in r.url and r.status == 200,
        timeout=30000,
    ):
        ctx.watch.click(btn)
    page.locator("section.standard-modal:has(.pack-detail-body)").wait_for(state="visible", timeout=20000)


def _dialog_text(page) -> str:
    return page.locator("section.standard-modal:has(.pack-detail-body)").inner_text()


def _close_dialog(ctx) -> None:
    page = ctx.page
    cancel = page.locator("section.standard-modal:has(.pack-detail-body) [data-cancel]")
    if cancel.count() > 0 and cancel.first.is_visible():
        ctx.watch.click(cancel.first)
    page.locator("section.standard-modal:has(.pack-detail-body)").wait_for(state="hidden", timeout=10000)


def sealed_list(ctx):
    page = ctx.page
    out_no = ctx.vars.get("sealed_no", NOT_PACK_NO)
    _switch_tab(ctx, "SEALED", "outboundStatus=SEALED")
    _search_order(ctx, out_no, "outboundStatus=SEALED")
    _check_row(ctx, out_no)
    for label in ("打印装箱明细（按箱）", "打印装箱明细（批次）"):
        if page.get_by_role("button", name=label, exact=True).count() == 0:
            raise AssertionError(f"已封箱页签缺少按钮：{label}")
    _shot(ctx, "01-已封箱-列表入口.png")
    return {"out_no": out_no}


def sealed_box_preview(ctx):
    page = ctx.page
    _open_dialog_btn(ctx, "打印装箱明细（按箱）")
    dialog = page.locator("section.standard-modal:has(.pack-detail-body)")
    # 按箱当前有 2 个启用模板，先出现模板选择
    options = dialog.locator(".pack-option")
    options.first.wait_for(state="visible", timeout=15000)
    template_texts = [t.strip().replace("\n", " ") for t in options.all_inner_texts()]
    _shot(ctx, "02-已封箱-按箱-选择模板.png")
    ctx.watch.click(dialog.locator(".standard-modal-footer .query-btn-primary"))
    dialog.locator(".pack-detail-body > .pack-paper").wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(600)
    captions = []
    pages = []
    captions.append(dialog.locator(".pack-caption").inner_text().replace("\n", " "))
    pages.append(dialog.locator(".pack-detail-body > .pack-paper").inner_text())
    _shot(ctx, "03-已封箱-按箱-预览-箱1.png")
    next_btn = dialog.locator("[data-next]")
    if next_btn.count() > 0 and not next_btn.first.is_disabled():
        ctx.watch.click(next_btn.first)
        page.wait_for_timeout(600)
        captions.append(dialog.locator(".pack-caption").inner_text().replace("\n", " "))
        pages.append(dialog.locator(".pack-detail-body > .pack-paper").inner_text())
        _shot(ctx, "04-已封箱-按箱-预览-箱2.png")
    _close_dialog(ctx)
    for i, (cap, paper) in enumerate(zip(captions, pages), 1):
        print(f"按箱第{i}页 caption: {cap}")
        print(f"按箱第{i}页 paper:\n{paper[:1200]}")
    return {"templates": template_texts, "captions": captions}


def sealed_batch_preview(ctx):
    page = ctx.page
    _open_dialog_btn(ctx, "打印装箱明细（批次）")
    dialog = page.locator("section.standard-modal:has(.pack-detail-body)")
    # 批次只有 1 个启用模板，应直接进入预览
    dialog.locator(".pack-detail-body > .pack-paper").wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(600)
    caption = dialog.locator(".pack-caption").inner_text().replace("\n", " ")
    paper = dialog.locator(".pack-detail-body > .pack-paper").inner_text()
    _shot(ctx, "05-已封箱-按批次-预览.png")
    print(f"按批次 caption: {caption}")
    print(f"按批次 paper:\n{paper[:1600]}")
    _close_dialog(ctx)
    return {"caption": caption}


def wait_send_list(ctx):
    page = ctx.page
    out_no = ctx.vars.get("wait_send_no", "WOS26121701742")
    _switch_tab(ctx, "WAIT_SEND", "planTab=WAIT_SEND_DIRECT")
    _search_order(ctx, out_no, "planTab=WAIT_SEND_DIRECT")
    _check_row(ctx, out_no)
    for label in ("打印装箱明细（按箱）", "打印装箱明细（批次）"):
        if page.get_by_role("button", name=label, exact=True).count() == 0:
            raise AssertionError(f"待发货页签缺少按钮：{label}")
    _shot(ctx, "06-待发货-列表入口.png")
    return {"out_no": out_no}


def wait_send_box_preview(ctx):
    page = ctx.page
    _open_dialog_btn(ctx, "打印装箱明细（按箱）")
    dialog = page.locator("section.standard-modal:has(.pack-detail-body)")
    options = dialog.locator(".pack-option")
    options.first.wait_for(state="visible", timeout=15000)
    ctx.watch.click(dialog.locator(".standard-modal-footer .query-btn-primary"))
    dialog.locator(".pack-detail-body > .pack-paper").wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(600)
    caption = dialog.locator(".pack-caption").inner_text().replace("\n", " ")
    paper = dialog.locator(".pack-detail-body > .pack-paper").inner_text()
    _shot(ctx, "07-待发货-按箱-预览.png")
    print(f"待发货按箱 caption: {caption}")
    print(f"待发货按箱 paper:\n{paper[:1200]}")
    _close_dialog(ctx)
    return {"caption": caption}


def wait_send_batch_preview(ctx):
    page = ctx.page
    _open_dialog_btn(ctx, "打印装箱明细（批次）")
    dialog = page.locator("section.standard-modal:has(.pack-detail-body)")
    dialog.locator(".pack-detail-body > .pack-paper").wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(600)
    caption = dialog.locator(".pack-caption").inner_text().replace("\n", " ")
    paper = dialog.locator(".pack-detail-body > .pack-paper").inner_text()
    _shot(ctx, "08-待发货-按批次-预览.png")
    print(f"待发货按批次 caption: {caption}")
    print(f"待发货按批次 paper:\n{paper[:1200]}")
    _close_dialog(ctx)
    return {"caption": caption}
