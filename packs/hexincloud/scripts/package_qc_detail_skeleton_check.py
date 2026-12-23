"""T-16603 包裹质检详情页骨架验收。

覆盖：摘要行返回、三个 Tab、单据信息/执行信息表单网格、抽检比例可编辑、
Tab 切换保留未保存输入、明细表只在自身容器内横向滚动、质检完成单只读渲染、
暗色无白块；并保存浅色/暗色/1024 三张截图。
"""

from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse


def _shot(ctx, name: str) -> str:
    out_dir = Path(ctx.workspace_dir) / "browser" / "probes" / f"{int(time.time())}-detail-skeleton"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{name}.png"
    ctx.page.screenshot(path=str(path), full_page=False)
    return str(path)


def _open_tab(page, label: str) -> None:
    with page.expect_response(lambda r: "/oms/packageQc/list" in r.url, timeout=30000):
        page.locator(".delivery-status-tabs .delivery-status-tab", has_text=label).first.click()
    page.locator(".delivery-status-tabs .delivery-status-tab.active", has_text=label).first.wait_for(
        state="visible", timeout=15000
    )


def _rows(page):
    return page.locator("table.package-qc-table tbody tr")


def _open_first_detail(page) -> str:
    rows = _rows(page)
    if rows.count() == 0:
        raise AssertionError("当前页签没有质检单")
    with page.expect_response(
        lambda r: "/oms/packageQc/" in r.url and "/oms/packageQc/list" not in r.url, timeout=30000
    ):
        rows.first.locator(".table-link.table-link-primary").first.click()
    page.wait_for_url("**/purchase/packageQcChild/detail**", timeout=30000)
    # 单号以跳转后的 URL 为准：点行时列表可能刚好刷新，读到的行文本会过期
    qc_no = parse_qs(urlparse(page.url).query).get("qcOrderNo", [""])[0]
    if not qc_no:
        raise AssertionError(f"详情页地址里没有 qcOrderNo：{page.url}")
    page.locator(".el-form-item", has_text="质检部备注").first.wait_for(state="visible", timeout=30000)
    # 等详情接口回填：摘要行出现该单号且单据信息不再是占位符
    page.locator(".detail-summary-row", has_text=qc_no).first.wait_for(state="visible", timeout=30000)
    for _ in range(100):
        qc_no_cell = page.locator(".el-form-item", has_text="质检单号").first
        if qc_no_cell.count() > 0 and qc_no in qc_no_cell.inner_text():
            break
        page.wait_for_timeout(100)
    else:
        raise AssertionError(f"详情页没有回填质检单号 {qc_no}")
    return qc_no


def _form_item(page, label: str):
    return page.locator(".erp-detail-form .el-form-item", has_text=label).first


def _back_to_list(page) -> None:
    page.get_by_role("button", name="返回").click()
    page.wait_for_url("**/purchase/qc/packageQc**", timeout=30000)
    page.locator(".delivery-status-tab").first.wait_for(state="visible", timeout=30000)


def _assert_skeleton(page, problems: list[str]) -> None:
    if page.get_by_role("button", name="返回").count() == 0:
        problems.append("摘要行没有「返回」按钮")
    for tab in ("基本信息", "质检执行", "流转记录"):
        if page.get_by_role("tab", name=tab).count() == 0:
            problems.append(f"缺少 Tab {tab}")
    for card in ("单据信息", "执行信息", "备注"):
        if page.get_by_text(card, exact=True).count() == 0:
            problems.append(f"缺少卡片 {card}")
    for label in ("质检员", "抽检/全检", "抽检比例", "查货日期"):
        if _form_item(page, label).count() == 0:
            problems.append(f"执行信息缺少字段 {label}")
    if page.locator(".erp-detail-form-two-cols .detail-card").count() != 2:
        problems.append("基本信息首行不是两张并排卡片")


def _check_edit_state(ctx, problems: list[str]) -> dict:
    page = ctx.page
    info: dict = {}
    _open_tab(page, "待分配")
    rows = _rows(page)
    if rows.count() == 0:
        info["assign_state"] = "skipped: 待分配页签没有数据"
        return info
    info["qc_no"] = _open_first_detail(page)
    _assert_skeleton(page, problems)

    rate_item = _form_item(page, "抽检比例")
    rate_input = rate_item.locator("input")
    if rate_input.count() == 0:
        problems.append("待分配单的抽检比例不是输入框")
    else:
        rate_input.first.fill("35")
        page.get_by_role("tab", name="质检执行").click()
        page.locator(".detail-table").first.wait_for(state="visible", timeout=15000)
        page.get_by_role("tab", name="基本信息").click()
        page.locator(".el-form-item", has_text="质检部备注").first.wait_for(state="visible", timeout=15000)
        kept = rate_item.locator("input").first.input_value()
        if kept != "35":
            problems.append(f"切 Tab 后抽检比例未保留，实际 {kept!r}")
        info["tab_retention"] = kept

    page.get_by_role("tab", name="质检执行").click()
    page.locator(".detail-table").first.wait_for(state="visible", timeout=15000)
    for table in ("商品行", "疵品行"):
        if page.get_by_text(table, exact=True).count() == 0:
            problems.append(f"质检执行缺少 {table} 卡片")
    wrapped = page.locator(".detail-table-wrap").count()
    if wrapped < 2:
        problems.append(f"明细表缺少 detail-table-wrap，实际 {wrapped} 个")
    overflow = page.evaluate(
        """() => {
            const wrap = document.querySelector('.detail-table-wrap');
            const doc = document.documentElement;
            return {
                inner: wrap ? wrap.scrollWidth - wrap.clientWidth : -1,
                page: doc.scrollWidth - doc.clientWidth
            };
        }"""
    )
    info["table_overflow"] = overflow
    if overflow["page"] > 1:
        problems.append(f"1280 宽下整页出现横向滚动 {overflow['page']}px")
    if overflow["inner"] <= 0:
        problems.append("1280 宽下明细表没有产生容器内横向滚动，可能没被 wrap 住")

    info["shot_light"] = _shot(ctx, "detail-light")

    page.set_viewport_size({"width": 1024, "height": 800})
    page.wait_for_timeout(300)
    narrow = page.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    if narrow > 1:
        problems.append(f"1024 宽下整页横向溢出 {narrow}px")
    info["narrow_overflow"] = narrow
    info["shot_narrow"] = _shot(ctx, "detail-1024")
    page.set_viewport_size({"width": 1280, "height": 720})

    page.evaluate("() => document.documentElement.classList.add('dark')")
    page.wait_for_timeout(300)
    dark = page.evaluate(
        """() => {
            const footer = document.querySelector('.package-qc-footer');
            const bg = footer ? getComputedStyle(footer).backgroundColor : '';
            const body = getComputedStyle(document.body).backgroundColor;
            return {footerBg: bg, bodyBg: body};
        }"""
    )
    info["dark"] = dark
    if dark["footerBg"] in ("rgb(255, 255, 255)", "rgba(0, 0, 0, 0)"):
        if dark["footerBg"] == "rgb(255, 255, 255)":
            problems.append("暗色下页脚仍是白色背景")
    info["shot_dark"] = _shot(ctx, "detail-dark")
    page.evaluate("() => document.documentElement.classList.remove('dark')")

    _back_to_list(page)
    return info


def _check_readonly_state(ctx, problems: list[str]) -> dict:
    page = ctx.page
    info: dict = {}
    _open_tab(page, "质检完成")
    if _rows(page).count() == 0:
        info["readonly_state"] = "skipped: 质检完成页签没有数据"
        return info
    info["qc_no"] = _open_first_detail(page)
    _assert_skeleton(page, problems)

    rate_item = _form_item(page, "抽检比例")
    if rate_item.locator("input").count() > 0:
        problems.append("质检完成单的抽检比例仍然是输入框")
    rate_text = rate_item.inner_text().replace("抽检比例:", "").replace("抽检比例：", "").strip()
    if not rate_text or rate_text == "-":
        problems.append("质检完成单的抽检比例为空，可能详情没回填")
    inspector_item = _form_item(page, "质检员")
    if inspector_item.locator(".el-select").count() > 0:
        problems.append("质检完成单的质检员仍然是下拉框")
    inspector_text = inspector_item.inner_text().replace("质检员:", "").replace("质检员：", "").strip()
    if not inspector_text or inspector_text == "-":
        problems.append("质检完成单的质检员为空，可能详情没回填")
    footer_text = page.locator(".package-qc-footer").inner_text()
    for absent in ("分配", "提交结果"):
        if absent in footer_text:
            problems.append(f"质检完成单页脚仍出现「{absent}」按钮")
    info["shot_readonly"] = _shot(ctx, "detail-readonly")
    _back_to_list(page)
    return info


def _check_execute_state(ctx, problems: list[str]) -> dict:
    page = ctx.page
    info: dict = {}
    _open_tab(page, "待执行")
    if _rows(page).count() == 0:
        info["execute_state"] = "skipped: 待执行页签没有数据"
        return info
    info["qc_no"] = _open_first_detail(page)
    inspector_item = _form_item(page, "质检员")
    inspector_text = inspector_item.inner_text().replace("质检员:", "").replace("质检员：", "").strip()
    inspector_editable = inspector_item.locator(".el-select").count() > 0
    rate_editable = _form_item(page, "抽检比例").locator("input").count() > 0
    info.update({"inspector": inspector_text, "inspector_editable": inspector_editable, "rate_editable": rate_editable})
    # 编辑态应当整体一致：质检员能选 ⇔ 抽检比例能填；只读时两者都是文本
    if inspector_editable != rate_editable:
        problems.append(
            f"待执行单 {info['qc_no']} 编辑态不一致：质检员可编辑={inspector_editable}，抽检比例可编辑={rate_editable}"
        )
    _back_to_list(page)
    return info


def run(ctx) -> dict:
    page = ctx.page
    problems: list[str] = []
    result: dict = {}
    result.update(_check_edit_state(ctx, problems))
    result.update(_check_execute_state(ctx, problems))
    result.update(_check_readonly_state(ctx, problems))
    if problems:
        raise AssertionError("；".join(problems))
    return result
