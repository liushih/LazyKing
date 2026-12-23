"""T-18011：B2D 出库列表提货单号在发货仓为和新海外仓时显示「-」。"""

from __future__ import annotations

import json
from pathlib import Path

NOT_FORMAL = "未生成正式提货单"
DASH = "-"


def _ensure_expanded(page):
    field = page.locator('label[data-query-field-key="outboundOrderNo"] textarea:visible')
    if field.count() == 0:
        button = page.get_by_role("button", name="展开", exact=True)
        if button.count() > 0:
            button.first.click()
        field = page.locator('label[data-query-field-key="outboundOrderNo"] textarea:visible')
    field.first.wait_for(state="visible", timeout=10000)
    return field.first


def _delivery_line_text(page, row):
    headers = [th.inner_text().strip() for th in page.locator("table.picking-plan-table thead th").all()]
    if "单号" not in headers:
        raise AssertionError(f"表头缺少「单号」列：{headers}")
    cell = row.locator("td").nth(headers.index("单号"))
    for line in cell.locator(".plan-meta-line").all():
        label = line.locator(".table-meta-label").first
        if label.count() == 0:
            continue
        label_text = label.inner_text().strip()
        if label_text != "提货":
            continue
        lines = [part.strip() for part in line.inner_text().splitlines() if part.strip()]
        return " ".join(lines[1:]) if len(lines) > 1 else ""
    return None


def _check(ctx, out_no, expected_text, expected_flag, tab_status,
           expected_delivery_no=None, expected_delivery_status=None):
    page = ctx.page
    field = _ensure_expanded(page)
    ctx.watch.fill(field, out_no)
    search = page.get_by_role("button", name="搜索", exact=True).last

    def _match(response):
        url = response.url
        if "/wms/pickingPlan/list" not in url or response.status != 200:
            return False
        if tab_status == "ALL":
            return "outboundStatus=" not in url and "planTab=" not in url
        if tab_status == "WAIT_SEND":
            return "planTab=WAIT_SEND_DIRECT" in url
        return f"outboundStatus={tab_status}" in url

    with page.expect_response(_match, timeout=30000) as info:
        ctx.watch.click(search)
    payload = info.value.json()
    data = payload.get("data")
    source = data if data is not None else payload
    if isinstance(source, dict):
        rows = source.get("rows") or source.get("records") or source.get("list") or []
    elif isinstance(source, list):
        rows = source
    else:
        rows = []
    api_row = next((row for row in rows if row.get("outboundOrderNo") == out_no), None)
    if api_row is None:
        keys = list(data.keys()) if isinstance(data, dict) else type(data).__name__
        raise AssertionError(
            f"接口列表未返回 outboundOrderNo={out_no}，共 {len(rows)} 行；data={keys}；"
            f"code={payload.get('code')!r} msg={payload.get('msg')!r} topkeys={list(payload.keys())}"
        )

    flag = api_row.get("warehouseIsHxOverseas")
    if str(flag if flag is not None else "") != expected_flag:
        raise AssertionError(
            f"{out_no} 接口 warehouseIsHxOverseas 应为 {expected_flag!r}，实际 {flag!r}；"
            f"warehouseId={api_row.get('warehouseId')!r} warehouseName={api_row.get('warehouseName')!r}"
        )
    if expected_delivery_no is not None:
        actual_no = api_row.get("deliveryNo")
        if actual_no != expected_delivery_no:
            raise AssertionError(f"{out_no} 接口 deliveryNo 应为 {expected_delivery_no!r}，实际 {actual_no!r}")
    if expected_delivery_status is not None:
        actual_status = api_row.get("deliveryStatus")
        if actual_status != expected_delivery_status:
            raise AssertionError(
                f"{out_no} 接口 deliveryStatus 应为 {expected_delivery_status!r}，实际 {actual_status!r}"
            )

    row = page.locator("table.picking-plan-table tbody tr", has_text=out_no).first
    row.wait_for(state="visible", timeout=30000)
    value = _delivery_line_text(page, row)
    if value is None:
        raise AssertionError(f"{out_no} 行单号列没有「提货」行")
    if value != expected_text:
        raise AssertionError(f"{out_no} 提货行应显示 {expected_text!r}，实际 {value!r}")

    evidence_dir = Path(ctx.workspace_dir) / "browser" / "evidence" / "t18011"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{out_no}_{tab_status}"
    row.scroll_into_view_if_needed()
    row.screenshot(path=str(evidence_dir / f"{stem}_row.png"))
    page.screenshot(path=str(evidence_dir / f"{stem}_page.png"))
    (evidence_dir / f"{stem}_api.json").write_text(
        json.dumps(api_row, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary = (
        f"{out_no} | 仓={api_row.get('warehouseName')}({api_row.get('warehouseId')}) "
        f"flag={flag!r} | 接口 deliveryNo={api_row.get('deliveryNo')!r} "
        f"deliveryStatus={api_row.get('deliveryStatus')!r} | 提货行={value!r}"
    )
    print(summary)
    with (evidence_dir / "run.log").open("a", encoding="utf-8") as log:
        log.write(f"[{tab_status}] {summary}; 证据={stem}_row.png / {stem}_page.png / {stem}_api.json\n")
    return {"out_no": out_no, "value": value}


def check_hx_send_formal(ctx):
    return _check(
        ctx,
        ctx.vars.get("hx_send_no", "HD261204000025"),
        DASH,
        "1",
        "SEND",
        expected_delivery_no="DO261204001044",
        expected_delivery_status="SHIPPED",
    )


def check_hx_send_empty(ctx):
    return _check(ctx, ctx.vars.get("hx_send_empty_no", "HD261213000008"), DASH, "1", "SEND")


def check_normal_send_formal(ctx):
    return _check(
        ctx,
        ctx.vars.get("normal_send_no", "WOS26121601423"),
        "DO261216001003",
        "0",
        "SEND",
        expected_delivery_no="DO261216001003",
        expected_delivery_status="SHIPPED",
    )


def check_hx_sealed_empty(ctx):
    return _check(ctx, ctx.vars.get("hx_sealed_no", "WOS26121301485"), DASH, "1", "SEALED")


def check_normal_wait_send_pickable(ctx):
    return _check(
        ctx,
        ctx.vars.get("normal_wait_send_no", "WOS26120808101"),
        NOT_FORMAL,
        "0",
        "WAIT_SEND",
        expected_delivery_no="918076306485383256",
        expected_delivery_status="PICKABLE",
    )


def check_normal_wait_send_uploaded(ctx):
    return _check(
        ctx,
        ctx.vars.get("normal_wait_send_formal_no", "WOS26120801425"),
        "DO261208001001",
        "0",
        "WAIT_SEND",
        expected_delivery_no="DO261208001001",
        expected_delivery_status="UPLOADED",
    )


def check_normal_wait_check_empty(ctx):
    return _check(
        ctx,
        ctx.vars.get("normal_wait_check_no", "WOS26121501590"),
        NOT_FORMAL,
        "0",
        "WAIT_CHECK",
    )


def check_hx_all_formal(ctx):
    return _check(
        ctx,
        ctx.vars.get("hx_send_no", "HD261204000025"),
        DASH,
        "1",
        "ALL",
        expected_delivery_no="DO261204001044",
        expected_delivery_status="SHIPPED",
    )


def check_normal_all_formal(ctx):
    return _check(
        ctx,
        ctx.vars.get("normal_send_no", "WOS26121601423"),
        "DO261216001003",
        "0",
        "ALL",
        expected_delivery_no="DO261216001003",
        expected_delivery_status="SHIPPED",
    )


def assert_no_delivery_line(ctx):
    page = ctx.page
    table = page.locator("table.picking-plan-table")
    table.locator("tbody tr").first.wait_for(state="visible", timeout=30000)
    rows = table.locator("tbody tr").all()
    if not rows:
        raise AssertionError("当前页签列表为空，无法检查布局")
    checked = 0
    for row in rows[:5]:
        value = _delivery_line_text(page, row)
        if value is not None:
            raise AssertionError(f"当前页签不应展示提货行，实际出现：{value!r}")
        checked += 1
    print(f"当前页签检查 {checked} 行：均没有提货行")
    return {"rows": str(checked)}

