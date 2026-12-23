"""领用出库页面操作的共用实现：审批、出库、交接、取单号。"""

from __future__ import annotations

from pathlib import Path


def _modal(page):
    return page.locator(".standard-modal").first


def _field(page, label: str):
    return page.locator(".modal-field").filter(has=page.locator(".filter-label", has_text=label)).first


def ensure_approved(ctx):
    """详情页若还停在待审批，点「审批申请」并通过；已审批则跳过。"""
    page = ctx.page
    page.locator(".requisition-content").wait_for(state="visible", timeout=20000)
    approve = page.get_by_role("button", name="审批申请", exact=True)
    try:
        approve.first.wait_for(state="visible", timeout=5000)
    except Exception:
        # 已审批：详情按钮区会直接出现「分次出库」
        page.get_by_role("button", name="分次出库", exact=True).wait_for(
            state="visible", timeout=20000
        )
        return {"approved": False}
    approve.first.click()
    page.wait_for_selector(".standard-modal", state="visible", timeout=15000)
    approve_radio = _modal(page).locator(".el-radio__input input[value='true']")
    if not approve_radio.is_checked():
        _modal(page).get_by_text("通过", exact=True).click()
    reason = _modal(page).locator("input.filter-control").last
    if reason.count() and reason.is_visible():
        reason.fill("adapter 浏览器测试审批")
    page.get_by_role("button", name="确认审批申请", exact=True).click()
    page.wait_for_selector(".standard-modal", state="hidden", timeout=30000)
    page.get_by_role("button", name="分次出库", exact=True).wait_for(
        state="visible", timeout=30000
    )
    return {"approved": True}


def read_outbound_no(ctx):
    """从「出库与交接」页签里取第一条领用出库单号（LYC...）。"""
    import re

    page = ctx.page
    page.get_by_role("button", name="出库与交接", exact=True).click()
    page.wait_for_selector("table.detail-table", state="visible", timeout=15000)
    text = page.locator(".requisition-content").inner_text(timeout=10000)
    match = re.search(r"LYC\d+", text)
    if not match:
        raise RuntimeError("出库与交接里没有 LYC 出库单号")
    return {"out_no": match.group(0)}


def handover(ctx):
    """交接凭证：填签收人并上传图片，确认。"""
    page = ctx.page
    page.get_by_role("button", name="交接凭证", exact=True).first.click()
    page.wait_for_selector(".standard-modal", state="visible", timeout=15000)
    modal = _modal(page)
    field = _field(page, "签收人")
    field.locator("input").fill("adapter")
    fixture = Path(ctx.project_dir) / "browser" / "fixtures" / "defect.png"
    if not fixture.exists():
        raise RuntimeError(f"缺少交接凭证图片：{fixture}")
    modal.locator("input[type=file]").set_input_files(str(fixture))
    page.wait_for_timeout(800)
    page.get_by_role("button", name="确认交接凭证", exact=True).click()
    page.wait_for_selector(".standard-modal", state="hidden", timeout=30000)
    return {"handover": True}


def bind_picker(ctx):
    """窗口「绑定拣货员」：选第一个可用拣货人并确定。"""
    page = ctx.page
    dialog = page.locator(".el-dialog").filter(has_text="绑定拣货人").first
    dialog.wait_for(state="visible", timeout=15000)
    dialog.locator(".el-select__wrapper").first.click()
    item = page.locator(".el-select-dropdown__item:visible").first
    item.wait_for(state="visible", timeout=15000)
    item.click(force=True)
    dialog.locator("button.el-button--primary").last.click()
    dialog.wait_for(state="hidden", timeout=30000)
    return {"picker_bound": True}


def read_picking_order_no(ctx):
    """打印后切到拣货中，从出库单号所在行取拣货单号（PK...）。"""
    import re

    page = ctx.page
    out_no = str(ctx.vars.get("out_no") or "")
    if not out_no:
        raise RuntimeError("缺少 out_no")
    with page.expect_response(lambda r: "outboundStatus=PICKING" in r.url, timeout=15000):
        page.get_by_role("tab", name="拣货中").click()
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=15000)
    match = re.search(r"PK\d+", row.inner_text())
    if not match:
        raise RuntimeError("拣货中行里没有拣货单号")
    return {"picking_order_no": match.group(0)}


def _env(ctx, key: str) -> str:
    import os
    from pathlib import Path as _Path

    value = os.environ.get(key, "")
    if value:
        return value
    env_file = _Path(ctx.local_dir) / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
    return ""


def switch_account(ctx):
    """在当前页面切到指定账号（applicant/admin），用于申请人与审批人分离的链路。"""
    page = ctx.page
    role = str(ctx.vars.get("role") or "applicant")
    if role == "applicant":
        username = _env(ctx, "HEXIN_REQ_USERNAME")
        password = _env(ctx, "HEXIN_REQ_PASSWORD")
    else:
        username = _env(ctx, "HEXIN_USERNAME")
        password = _env(ctx, "HEXIN_PASSWORD")
    if not username or not password:
        raise RuntimeError(f"缺少 {role} 账号，检查个人 .env")
    page.evaluate("() => { localStorage.clear(); sessionStorage.clear(); }")
    base = str(ctx.vars.get("BASE_URL") or "").rstrip("/")
    page.goto(f"{base}/login", wait_until="domcontentloaded")
    switch = page.get_by_role("button", name="使用账号密码登录")
    if switch.count() and switch.first.is_visible():
        switch.first.click()
    page.get_by_placeholder("手机号").fill(username)
    page.get_by_placeholder("密码").fill(password)
    page.get_by_role("button", name="登 录").click()
    page.wait_for_url("**/index**", timeout=30000)
    return {"login_role": role}


def _form_field(page, label: str):
    return page.locator(".modal-field").filter(has=page.locator(".filter-label", has_text=label)).first


def _last_options(page):
    return page.locator(".el-popper:visible").last.locator(".el-select-dropdown__item")


def _click_option(item):
    item.wait_for(state="attached", timeout=15000)
    item.evaluate("el => el.click()")


def _pick(page, label: str, option: str):
    field = _form_field(page, label)
    field.locator(".el-select__wrapper").click()
    item = _last_options(page).filter(has_text=option).first
    _click_option(item)
    page.keyboard.press("Escape")


def _pick_first(page, label: str):
    field = _form_field(page, label)
    if field.locator(".el-select__selected-item:not(.el-select__placeholder)").count():
        return
    field.locator(".el-select__wrapper").click()
    _click_option(_last_options(page).first)
    page.keyboard.press("Escape")


def fill_apply_form(ctx):
    """新建部门领用申请：选责任人/公司/部门/来源仓/研发，加一条 SKU，填用途并保存提交。"""
    page = ctx.page
    purpose = str(ctx.vars.get("purpose") or "adapter 浏览器测试")
    quantity = str(ctx.vars.get("quantity") or "2")
    responsible = str(ctx.vars.get("responsible_name") or "刘师豪")
    warehouse = str(ctx.vars.get("warehouse_name") or "厦门普货仓")
    page.get_by_text("新增领用申请", exact=True).wait_for(timeout=20000)

    _pick(page, "领用类型", "部门领用")
    _pick(page, "责任人", responsible)
    _pick(page, "所属公司", str(ctx.vars.get("company_name") or "和新集团"))
    _pick_first(page, "部门")
    _pick(page, "是否研发", "否")
    _pick(page, "来源仓", warehouse)

    page.get_by_text("先选来源仓，再搜索SKU", exact=True).click()
    _click_option(_last_options(page).first)
    page.locator("table.detail-table tbody input").first.fill(quantity)
    _form_field(page, "用途").locator("input").fill(purpose)

    page.get_by_role("button", name="保存并提交").click()
    page.get_by_text("已提交审批", exact=False).wait_for(timeout=30000)
    return {"applied": True, "role": "admin"}
