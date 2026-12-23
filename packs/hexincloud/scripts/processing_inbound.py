"""加工入库：按出库单录入完工良品并「保存并提交」，走真实业务入口。"""

from __future__ import annotations


def create_inbound_and_submit(ctx) -> None:
    page = ctx.page
    out_no = ctx.vars["out_no"]
    sku = ctx.vars.get("sku")
    good_qty = str(ctx.vars.get("good_qty", "0"))

    page.get_by_role("button", name="新增入库", exact=True).click()
    modal = page.locator(".standard-modal:visible").first
    modal.wait_for(state="visible", timeout=20000)

    # 选加工出库单：点击后打开「选择加工出库单」弹窗，搜单号再确定
    ctx.watch.click(modal.get_by_placeholder("请选择已出库且还有剩余未入数的出库单"))
    picker = page.locator(".el-dialog:visible, .standard-modal:visible").filter(has_text="选择加工出库单").last
    picker.wait_for(state="visible", timeout=20000)
    ctx.watch.fill(picker.get_by_placeholder("模糊搜索"), out_no)
    ctx.watch.click(picker.get_by_role("button", name="查询", exact=True))
    row = picker.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    ctx.watch.click(row.locator("input[type=radio]"))
    ctx.watch.click(picker.get_by_role("button", name="确定", exact=True))
    picker.wait_for(state="hidden", timeout=20000)

    # 等明细行出现后填完工良品
    row = modal.locator("table tbody tr").filter(has_text=sku).first if sku else modal.locator("table tbody tr").first
    row.wait_for(state="visible", timeout=20000)
    good_input = row.locator("input").nth(0)
    ctx.watch.fill(good_input, good_qty)

    ctx.watch.click(page.get_by_role("button", name="保存并提交", exact=True))
    confirm = page.locator(".el-message-box")
    try:
        confirm.wait_for(state="visible", timeout=4000)
        page.locator(".el-message-box__btns .el-button--primary").click()
    except Exception:
        pass
    page.locator(".el-message").filter(has_text="成功").first.wait_for(state="visible", timeout=30000)


def probe_outbound_options(ctx) -> None:
    """打开新增入库弹窗并落盘加工出库单下拉的可选项。"""
    import json
    from pathlib import Path

    page = ctx.page
    page.get_by_role("button", name="新增入库", exact=True).click()
    modal = page.locator(".standard-modal:visible").first
    modal.wait_for(state="visible", timeout=20000)
    modal.get_by_placeholder("请选择已出库且还有剩余未入数的出库单").click()
    page.wait_for_timeout(3000)
    items = [t.strip() for t in page.locator(".el-select-dropdown__item:visible").all_inner_texts()]
    dialogs = page.locator(".el-dialog:visible, .standard-modal:visible")
    out_dir = Path(ctx.workspace_dir) / "browser" / "probes"
    out_dir.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(out_dir / "inbound-outbound-options.png"))
    (out_dir / "inbound-outbound-options.html").write_text(page.content(), encoding="utf-8")
    out = out_dir / "inbound-outbound-options.json"
    out.write_text(json.dumps({
        "count": len(items),
        "items": items[:50],
        "dialogs": dialogs.count(),
        "dropdown_count": page.locator(".el-select-dropdown").count(),
        "visible_dropdown": page.locator(".el-select-dropdown:visible").count(),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
