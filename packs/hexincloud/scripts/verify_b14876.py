"""B-14876 打印箱唛前端显示优化 test 环境复测。

验证点：
1. 统一打印中心「新增标签模板」选择「打印箱唛」后：条码来源/加打信息/信息位置均为「箱唛」，
   悬浮提示复用库存查询 ErpHelpTip 组件（.erp-help-tip + .erp-help-tip-tooltip）。
2. 包裹管理行操作「填写箱唛」弹窗：表头「箱唛」、行内「箱唛/包裹预填箱唛」，
   表头悬浮提示为白底共享提示样式，且不再出现「实箱箱唛」。
3. B2D 出库「已封箱」页签：列头「箱号 / 箱唛」及悬浮提示；批量操作「批量填写箱唛」
   弹窗「按箱/按批次」列头文案与悬浮提示，且不再出现「实箱箱唛」。
4. 库存查询表头提示：抽取共享组件后库存查询页表头提示仍正常显示。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

OLD = "实箱箱唛"


def _out(ctx) -> Path:
    raw = ctx.vars.get("shot_dir") or str(Path(ctx.workspace_dir) / "browser" / "evidence" / "20261220-14876")
    out = Path(raw)
    out.mkdir(parents=True, exist_ok=True)
    return out


def _say(text: str) -> None:
    print(text, flush=True)


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _check_no_old(text: str, where: str) -> None:
    _check(OLD not in (text or ""), f"{where} 仍出现「{OLD}」：{text[:500]}")


def _wait_popper(page, timeout: int = 8000):
    popper = page.locator(".el-popper.erp-help-tip-tooltip:visible").last
    popper.wait_for(state="visible", timeout=timeout)
    return popper


def _popper_info(page, popper) -> dict:
    return popper.evaluate(
        """(el) => {
          const cs = getComputedStyle(el);
          return {
            text: (el.innerText || '').trim(),
            cls: el.className,
            bg: cs.backgroundColor,
            color: cs.color,
            radius: cs.borderRadius,
            border: cs.borderColor
          };
        }"""
    )


def _hover_tip(page, tip, label: str) -> dict:
    tip.scroll_into_view_if_needed()
    tip.hover()
    popper = _wait_popper(page)
    time.sleep(0.3)
    info = _popper_info(page, popper)
    _say(f"[{label}] tooltip={json.dumps(info, ensure_ascii=False)}")
    _check(OLD not in info["text"], f"{label} 悬浮提示仍含「{OLD}」：{info['text']}")
    _check("erp-help-tip-tooltip" in info["cls"], f"{label} 未使用共享 ErpHelpTip 弹层类：{info['cls']}")
    _check(info["bg"] == "rgb(255, 255, 255)", f"{label} 弹层不是库存查询同款白底：{info['bg']}")
    return info


def _move_away(page) -> None:
    page.mouse.move(5, 5)
    time.sleep(0.35)


def verify_template_dialog(ctx):
    page = ctx.page
    out = _out(ctx)
    page.set_viewport_size({"width": 1600, "height": 1000})

    add_btn = page.locator("button", has_text="新增模板").first
    add_btn.wait_for(state="visible", timeout=20000)
    add_btn.click()
    chooser = page.locator(".el-dialog:visible", has_text="选择模板类型").last
    chooser.wait_for(state="visible", timeout=10000)
    chooser.locator("button", has_text="确定").first.click()
    dialog = page.locator(".label-template-dialog:visible").first
    dialog.wait_for(state="visible", timeout=20000)
    time.sleep(0.8)

    # 切换适用场景为「打印箱唛」
    scene = dialog.locator("label.el-radio", has_text="打印箱唛").first
    scene.wait_for(state="visible", timeout=15000)
    scene.click()
    time.sleep(0.6)

    dialog_text = dialog.inner_text()
    _check_no_old(dialog_text, "标签模板弹窗")
    _check("常用 100×100 或 100×150 mm" in dialog_text, "未切换到打印箱唛场景默认样式")

    # 条码来源
    source = dialog.locator(".source-radios").first
    source.wait_for(state="visible", timeout=15000)
    source_text = source.inner_text().strip()
    _say(f"[模板-条码来源] text={source_text!r}")
    _check("箱唛" in source_text and OLD not in source_text, f"条码来源文案不符：{source_text!r}")
    source_tip = source.locator(".box-mark-help .erp-help-tip").first
    _check(source_tip.count() == 1, "条码来源缺少共享悬浮提示 ? 图标")
    info_source = _hover_tip(page, source_tip, "模板-条码来源")
    _check("取自 B2D 出库的箱唛" in info_source["text"], f"条码来源提示内容不符：{info_source['text']}")
    page.screenshot(path=str(out / "01-template-source-tip.png"), full_page=False)
    _move_away(page)

    # 加打信息
    extra = dialog.locator(".extra-block").first
    extra.wait_for(state="visible", timeout=15000)
    extra_text = extra.inner_text()
    _say(f"[模板-加打信息] text={extra_text[:200]!r}")
    _check("箱唛" in extra_text and OLD not in extra_text, f"加打信息文案不符：{extra_text[:200]!r}")
    extra_tip = extra.locator(".box-mark-help .erp-help-tip").first
    _check(extra_tip.count() == 1, "加打信息缺少共享悬浮提示 ? 图标")
    info_extra = _hover_tip(page, extra_tip, "模板-加打信息")
    _check("取自 B2D 出库的箱唛" in info_extra["text"], f"加打信息提示内容不符：{info_extra['text']}")
    _move_away(page)

    # 信息位置表：元素名与预览文案
    rows = dialog.locator(".position-table tbody tr")
    count = rows.count()
    names = []
    previews = []
    for i in range(count):
        cell = rows.nth(i).locator(".position-element-cell")
        names.append(cell.locator(".position-element-name").inner_text().strip())
        inp = cell.locator("input.position-preview-input, .position-preview-input input")
        previews.append(inp.first.input_value() if inp.count() else "")
    canvas_texts = [t.strip() for t in dialog.locator(".label-position-item .label-position-text").all_inner_texts()]
    _say(f"[模板-信息位置] names={names} previews={previews} canvas={canvas_texts}")
    _check(any(n == "箱唛" for n in names), f"信息位置未出现「箱唛」元素：{names}")
    _check(all(OLD not in n for n in names), f"信息位置元素名仍含「{OLD}」：{names}")
    _check(any(t == "箱唛：MARK-001" for t in canvas_texts), f"标签预览箱唛文案不符：{canvas_texts}")
    _check(all(OLD not in t for t in canvas_texts), f"标签预览文案仍含「{OLD}」：{canvas_texts}")

    page.screenshot(path=str(out / "02-template-dialog.png"), full_page=False)

    # 关闭弹窗
    close = dialog.locator(".el-dialog__headerbtn").first
    if close.count() and close.is_visible():
        close.click()
    else:
        page.keyboard.press("Escape")
    time.sleep(0.6)
    return {"source_label": source_text, "extra": extra_text[:120], "position_names": names, "preview": previews}


def verify_package_dialog(ctx):
    page = ctx.page
    out = _out(ctx)
    package_no = str(ctx.vars.get("package_no") or "T18116-S6J2-PENDING")

    row = page.locator("tbody tr", has_text=package_no).first
    row.wait_for(state="visible", timeout=20000)
    row.locator(".row-action-more").click()
    menu_btn = page.locator("button", has_text="填写箱唛").last
    menu_btn.wait_for(state="visible", timeout=10000)
    menu_btn.click()

    modal = page.locator(".standard-modal:visible").last
    modal.wait_for(state="visible", timeout=20000)
    time.sleep(0.6)

    modal_text = modal.inner_text()
    _check_no_old(modal_text, "包裹填写箱唛弹窗")

    ths = modal.locator("thead th").all_inner_texts()
    ths = [t.strip() for t in ths]
    _say(f"[包裹] headers={ths}")
    box_mark_ths = [t for t in ths if "箱唛" in t]
    _check(bool(box_mark_ths), f"包裹弹窗表头缺少箱唛列：{ths}")
    _check(all(OLD not in t for t in ths), f"包裹弹窗表头仍含「{OLD}」：{ths}")

    labels = [s.strip() for s in modal.locator(".mark-editor > span").all_inner_texts()]
    _say(f"[包裹] row_labels={labels}")
    _check(bool(labels), "包裹弹窗未渲染箱唛行标签")
    _check(all(l in ("箱唛", "包裹预填箱唛") for l in labels), f"包裹弹窗行标签不符：{labels}")

    tip = modal.locator("thead th .erp-help-tip").first
    _check(tip.count() == 1, "包裹弹窗表头缺少共享提示 ? 图标")
    aria = tip.get_attribute("aria-label")
    _check(aria == "查看箱唛说明", f"包裹弹窗提示 aria-label 不符：{aria!r}")
    box = tip.bounding_box()
    _say(f"[包裹] tip_box={box}")
    _check(box is not None and 13 <= box["width"] <= 18 and 13 <= box["height"] <= 18, f"提示图标尺寸不是 15×15 圆点：{box}")
    info = _hover_tip(page, tip, "包裹-表头")
    _check("包裹预填箱唛：" in info["text"] and "箱唛：" in info["text"], f"包裹表头提示内容不符：{info['text']}")
    page.screenshot(path=str(out / "03-package-box-mark-dialog.png"), full_page=False)
    _move_away(page)

    modal.locator(".standard-modal-close").click()
    modal.wait_for(state="hidden", timeout=10000)
    return {"headers": ths, "row_labels": labels, "tooltip": info}


def verify_b2d_list_and_dialog(ctx):
    page = ctx.page
    out = _out(ctx)
    page.set_viewport_size({"width": 1600, "height": 1000})
    time.sleep(1)

    headers = [t.strip() for t in page.locator("thead th").all_inner_texts()]
    _say(f"[B2D] headers={headers}")
    box_header = next((t for t in headers if "箱号 / 箱唛" in t), None)
    _check(box_header is not None, f"B2D 列头未找到「箱号 / 箱唛」：{headers}")
    _check_no_old(" ".join(headers), "B2D 列表表头")

    page_text = page.locator("body").inner_text()
    _check_no_old(page_text, "B2D 已封箱页面")

    header_tip = page.locator("thead th .box-mark-help .erp-help-tip").first
    _check(header_tip.count() == 1, "B2D 箱唛列头缺少共享提示 ? 图标")
    info_header = _hover_tip(page, header_tip, "B2D-列头")
    _check("每箱可单独填写" in info_header["text"], f"B2D 列头提示内容不符：{info_header['text']}")
    page.screenshot(path=str(out / "04-b2d-box-mark-column.png"), full_page=False)
    _move_away(page)

    rows = page.locator("table tbody tr")
    _check(rows.count() > 0, "B2D 已封箱列表无数据")
    first = rows.first
    _say(f"[B2D] first_row={first.inner_text()[:160]!r}")
    cb = first.locator("input.standard-checkbox").first
    cb.click()
    _check(cb.is_checked(), "B2D 首行勾选失败")

    batch_btn = page.locator("button", has_text="批量操作").first
    batch_btn.hover()
    item = page.locator('[data-testid="b2d-box-mark"]')
    item.wait_for(state="visible", timeout=10000)
    item_text = item.inner_text().strip()
    _say(f"[B2D] batch_item={item_text!r}")
    _check(item_text == "批量填写箱唛", f"批量操作箱唛入口文案不符：{item_text!r}")
    item.click()

    modal = page.locator(".standard-modal:visible").last
    modal.wait_for(state="visible", timeout=20000)
    time.sleep(1.2)
    modal_text = modal.inner_text()
    _check_no_old(modal_text, "B2D 批量填写箱唛弹窗")
    _check("填写箱唛" in modal_text, "B2D 弹窗标题缺失")

    ths = [t.strip() for t in modal.locator("thead th").all_inner_texts()]
    _say(f"[B2D] BOX headers={ths}")
    _check(any(t.startswith("箱唛") for t in ths), f"B2D 按箱弹窗表头缺少箱唛列：{ths}")
    _check(all(OLD not in t for t in ths), f"B2D 按箱弹窗表头仍含「{OLD}」：{ths}")

    m_tip = modal.locator("thead th .box-mark-help .erp-help-tip").first
    _check(m_tip.count() == 1, "B2D 按箱弹窗表头缺少共享提示 ? 图标")
    info_box = _hover_tip(page, m_tip, "B2D-按箱弹窗")
    _check("每箱可单独填写" in info_box["text"], f"B2D 按箱提示内容不符：{info_box['text']}")
    page.screenshot(path=str(out / "05-b2d-box-mode-dialog.png"), full_page=False)
    _move_away(page)

    # 切到按批次，校验列头与提示
    batch_tab = modal.locator('[data-testid="box-mark-batch"]')
    batch_tab.click()
    time.sleep(1.2)
    modal_text_batch = modal.inner_text()
    _check_no_old(modal_text_batch, "B2D 按批次填写箱唛弹窗")
    ths_batch = [t.strip() for t in modal.locator("thead th").all_inner_texts()]
    _say(f"[B2D] BATCH headers={ths_batch}")
    _check(any("箱唛（按批次填写）" in t for t in ths_batch), f"B2D 按批次弹窗表头不符：{ths_batch}")
    _check(all(OLD not in t for t in ths_batch), f"B2D 按批次弹窗表头仍含「{OLD}」：{ths_batch}")
    b_tip = modal.locator("thead th .box-mark-help .erp-help-tip").first
    _check(b_tip.count() == 1, "B2D 按批次弹窗表头缺少共享提示 ? 图标")
    info_batch = _hover_tip(page, b_tip, "B2D-按批次弹窗")
    _check("该批次所有箱子" in info_batch["text"], f"B2D 按批次提示内容不符：{info_batch['text']}")
    page.screenshot(path=str(out / "06-b2d-batch-mode-dialog.png"), full_page=False)
    _move_away(page)

    modal.locator(".standard-modal-close").click()
    modal.wait_for(state="hidden", timeout=10000)
    return {"headers": headers, "box_dialog_headers": ths, "batch_dialog_headers": ths_batch, "tooltips": [info_header["text"], info_box["text"], info_batch["text"]]}


def open_inventory(ctx):
    page = ctx.page
    routes = page.evaluate("""() => {
      const app = document.querySelector('#app').__vue_app__;
      const router = app.config.globalProperties.$router;
      return router.getRoutes().map((r) => ({
        path: r.path,
        name: String(r.name ?? ''),
        title: String(r.meta?.title ?? ''),
        comp: String(r.components?.default?.__name ?? r.components?.default?.name ?? '')
      }));
    }""")
    matches = [r for r in routes if ("库存查询" in r["title"]) or ("inventory" in r["path"].lower() and "transaction" not in r["path"].lower())]
    _say(f"[库存查询] routes={json.dumps(matches, ensure_ascii=False)}")
    target = next((r for r in matches if r["title"] == "库存查询"), None)
    if target is None:
        target = next((r for r in matches if r["path"].lower().endswith("/inventory")), None)
    _check(target is not None, f"未找到库存查询路由：{matches}")
    page.evaluate("""(path) => {
      const router = document.querySelector('#app').__vue_app__.config.globalProperties.$router;
      return router.push(path);
    }""", target["path"])
    time.sleep(2)
    _say(f"[库存查询] url={page.url}")
    _check("inventory" in page.url, f"跳转库存查询失败：{page.url}")

def verify_inventory_tip(ctx):
    page = ctx.page
    out = _out(ctx)
    page.set_viewport_size({"width": 1600, "height": 1000})
    time.sleep(1.5)
    tips = page.locator("thead .erp-help-tip")
    count = tips.count()
    _say(f"[库存查询] header_tip_count={count}")
    _check(count > 0, "库存查询表头未找到共享 ErpHelpTip 图标")
    info = _hover_tip(page, tips.first, "库存查询-表头")
    _check(len(info["text"]) > 0, "库存查询表头提示为空")
    page.screenshot(path=str(out / "07-inventory-header-tip.png"), full_page=False)
    _move_away(page)
    return {"header_tip_count": count, "tooltip": info["text"]}
