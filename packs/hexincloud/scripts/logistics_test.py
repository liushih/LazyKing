"""库内调拨物流判定页面自动化测试（仅页面操作；数据库只读校验）。"""

from __future__ import annotations

import json
import os
import re
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import psycopg

import sys as _sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))
from _project_paths import env_file, workspace_dir

ENV_FILE = env_file()
DB_NAMES = {"wms": "hexin_wms", "oms": "hexin_oms", "masterdata": "hexin_masterdata"}


def say(ctx, text: str) -> None:
    logger = getattr(ctx, "logger", None)
    if logger is not None:
        logger.info(text)
    print(text, flush=True)


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _env_values() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip()
    return values


def db_select(kind: str, sql: str, params: tuple = ()):
    """只读查询 test 库。"""
    values = _env_values()
    conn = psycopg.connect(
        host=values["TEST_HOST"],
        port=values["TEST_PORT"],
        user=values["TEST_USER"],
        password=values["TEST_PASSWORD"],
        dbname=DB_NAMES[kind],
        connect_timeout=10,
        options="-c default_transaction_read_only=on",
    )
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    finally:
        conn.close()


def wait_until(page, predicate, timeout_ms: int = 20000, step_ms: int = 250):
    waited = 0
    while waited <= timeout_ms:
        try:
            value = predicate()
        except Exception:
            value = None
        if value:
            return value
        page.wait_for_timeout(step_ms)
        waited += step_ms
    return predicate()


def _visible_messages(page) -> list[str]:
    try:
        return [t.strip() for t in page.locator(".el-message").all_inner_texts() if t.strip()]
    except Exception:
        return []


def wait_toast(page, contains: str, timeout_ms: int = 15000) -> str:
    def _find():
        for text in _visible_messages(page):
            if contains in text:
                return text
        return None

    text = wait_until(page, _find, timeout_ms=timeout_ms)
    check(bool(text), f"未出现提示「{contains}」，当前消息={_visible_messages(page)}，URL={page.url}")
    return text


def _field_by_label(page, label: str, root=None):
    scope = root or page
    labels = scope.locator(".el-form-item, .filter-field, .modal-field")
    count = labels.count()
    for idx in range(count):
        item = labels.nth(idx)
        try:
            label_loc = item.locator(".el-form-item__label, .filter-label").first
            if label_loc.count() == 0:
                continue
            text = re.sub(r"\s+", "", label_loc.inner_text()).replace("*", "").split("：")[0]
            if text == label:
                return item
        except Exception:
            continue
    raise AssertionError(f"未找到标签为「{label}」的字段")


def _visible_option_texts(page, field):
    # 只读取属于当前聚焦 select 的可见下拉项
    poppers = page.locator(".el-select__popper:visible, .el-popper:visible")
    texts = []
    target_idx = None
    for p_idx in range(poppers.count()):
        pop = poppers.nth(p_idx)
        items = pop.locator(".el-select-dropdown__item:visible")
        items_texts = [re.sub(r"\s+", " ", t).strip() for t in items.all_inner_texts()]
        if items_texts:
            texts.extend(items_texts)
    return texts


def _pick_select_by_field(page, field, option_text: str, exact: bool = True):
    wrapper = field.locator(".el-select__wrapper").first
    wrapper.wait_for(state="visible", timeout=15000)
    wrapper.click()
    page.wait_for_timeout(200)
    combo = field.locator("input[role='combobox']").first
    controls = None
    if combo.count():
        controls = combo.get_attribute("aria-controls")
        try:
            if combo.is_editable():
                combo.fill(option_text)
                page.wait_for_timeout(300)
        except Exception:
            pass
    scope = page.locator(f"#{controls}") if controls else page.locator(".el-select__popper:visible").last
    target = None
    texts = []
    for attempt in range(40):
        items = scope.locator(".el-select-dropdown__item:visible")
        texts = [re.sub(r"\s+", " ", t).strip() for t in items.all_inner_texts()]
        for idx, text in enumerate(texts):
            if (exact and text == option_text) or (not exact and option_text in text):
                target = items.nth(idx)
                break
        if target is not None:
            break
        page.wait_for_timeout(250)
    if target is None:
        raise AssertionError(f"下拉未找到选项「{option_text}」，当前下拉选项={texts[:80]}，controls={controls}")
    target.click()
    page.keyboard.press("Escape")

def _click_query(page):
    # 页面过滤区查询按钮
    btn = page.locator(".transfer-demand-query-panel .query-btn-primary").last
    if btn.count() == 0:
        btn = page.get_by_role("button", name="查询", exact=True).last
    btn.click()


def _wait_list_response(page, timeout=30000):
    with page.expect_response(
        lambda r: "/wms/transferDemand/list" in r.url and r.request.method in ("GET", "POST"),
        timeout=timeout,
    ) as info:
        yield info


def open_transfer_demand_list(ctx):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    with page.expect_response(lambda r: "/wms/transferDemand/list" in r.url, timeout=30000):
        page.goto(f"{base}/wms/WMS/transferDemand", wait_until="domcontentloaded")
    page.locator("[data-testid='transfer-demand-table']").wait_for(state="visible", timeout=30000)
    return base


def filter_demand_by_no(page, demand_no: str):
    input_box = page.locator("[data-testid='transfer-demand-search-input']")
    input_box.wait_for(state="visible", timeout=15000)
    input_box.fill(demand_no)
    with page.expect_response(lambda r: "/wms/transferDemand/list" in r.url, timeout=30000):
        input_box.press("Enter")
    row = page.locator("table[data-testid='transfer-demand-table'] tbody tr").filter(has_text=demand_no).first
    row.wait_for(state="visible", timeout=20000)
    return row


def open_row_menu_and_click(page, row, action_text: str):
    inline = row.locator("button").filter(has_text=action_text).first
    wait_until(page, lambda: inline.count() > 0 and inline.is_visible(), timeout_ms=3000, step_ms=100)
    if inline.count() and inline.is_visible():
        inline.click()
        return
    more = row.locator("button.row-action-more, button", has_text="更多").first
    if more.count() == 0:
        more = row.locator("button.row-action-more").first
    more.wait_for(state="visible", timeout=10000)
    more.click()
    menu = page.locator(".erp-row-action-menu-portal:visible, .row-action-menu:visible").last
    menu.wait_for(state="visible", timeout=10000)
    action = menu.locator("button").filter(has_text=action_text).first
    action.wait_for(state="visible", timeout=10000)
    action.click()


def create_internal_demand(ctx, out_wh_name: str, in_wh_name: str, sku: str, remark: str, transfer_type_label: str = "库内调拨") -> dict:
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    open_transfer_demand_list(ctx)
    with page.expect_response(lambda r: "/masterdata/access/warehouse" in r.url, timeout=30000):
        page.locator("[data-testid='transfer-demand-create']").click()
    page.get_by_text("新建调拨需求单", exact=True).wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(500)

    _pick_select_by_field(page, _field_by_label(page, "调拨类型"), transfer_type_label)
    _pick_select_by_field(page, _field_by_label(page, "调出仓库"), out_wh_name)
    in_field = _field_by_label(page, "调入仓库")
    in_text = in_field.inner_text()
    if in_wh_name not in in_text:
        _pick_select_by_field(page, in_field, in_wh_name, exact=False)
    else:
        normalized_in_text = re.sub(r"\s+", " ", in_text).strip()
        say(ctx, f"[{transfer_type_label}] 调入仓库自动带出：{normalized_in_text}")

    remark_box = _field_by_label(page, "备注").locator("textarea").first
    remark_box.fill(remark)

    add_btn = page.locator("[data-testid='transfer-demand-add-sku']")
    check(add_btn.is_enabled(), "添加商品按钮不可用（调拨类型/仓库未选全？）")
    say(ctx, f"[debug] 选择仓库完成，add_btn={add_btn.inner_text()}")
    with page.expect_response(
        lambda r: "/wms/transferDemand/sourceStock" in r.url and r.request.method == "POST",
        timeout=30000,
    ):
        add_btn.click()
    drawer = page.locator(".sku-add-drawer").last
    drawer.wait_for(state="visible", timeout=15000)
    # 等初始全量库存分页加载完成，搜索按钮可用
    search_btn = drawer.get_by_role("button", name="搜索", exact=True)
    wait_until(page, lambda: search_btn.is_enabled(), timeout_ms=30000)
    page.wait_for_timeout(500)

    sku_field = _field_by_label(page, "SKU", root=drawer)
    sku_field.locator("input").first.fill(sku)
    search_ok = False
    for attempt in range(4):
        with page.expect_response(
            lambda r: "/wms/transferDemand/sourceStock" in r.url and r.request.method == "POST",
            timeout=30000,
        ) as search_info:
            search_btn.click()
        sr = search_info.value
        try:
            body = sr.json()
        except Exception:
            body = {}
        rows_n = len(body.get("rows") or [])
        total = body.get("total")
        say(ctx, f"选品搜索第{attempt + 1}次：code={body.get('code')} msg={body.get('msg')} total={total} rows={rows_n}")
        if body.get("code") == 200 and rows_n > 0:
            search_ok = True
            break
        if body.get("code") == 500 and "服务未找到" in str(body.get("msg", "")):
            page.wait_for_timeout(800)
            continue
        break
    check(search_ok, f"选品搜索未返回 SKU {sku} 的数据")
    row = page.locator("table.sku-drawer-table tbody tr").filter(has_text=sku).first
    row.wait_for(state="visible", timeout=15000)
    checkbox = row.locator("input.standard-checkbox").first
    if not checkbox.is_checked():
        checkbox.check()
    drawer.get_by_role("button", name="加入调拨商品", exact=True).click()
    say(ctx, "[debug] 已点加入调拨商品")
    page.locator(".transfer-demand-form-lines-table tbody tr").filter(has_text=sku).first.wait_for(
        state="visible", timeout=15000
    )
    say(ctx, "[debug] 明细行出现")
    close_btn = drawer.locator(".sku-drawer-footer").get_by_role("button", name="关闭", exact=True)
    close_btn.click()
    page.locator(".sku-add-drawer").wait_for(state="hidden", timeout=15000)
    say(ctx, "[debug] 抽屉关闭，准备提交，按钮：" + str([b.inner_text() for b in page.locator("button").all() if "提交" in b.inner_text()]))
    submit_btn = page.locator(".transfer-demand-form-footer-bar").get_by_role("button", name="提交", exact=True)
    say(ctx, f"[debug] submit_btn count={submit_btn.count()} visible={submit_btn.first.is_visible() if submit_btn.count() else None} url={page.url}")

    with page.expect_response(
        lambda r: "/wms/transferDemand" in r.url and r.request.method == "POST" and not r.url.rstrip("/").endswith("/submit"),
        timeout=30000,
    ) as save_info:
        submit_btn.click()
    save_resp = save_info.value
    # 提交紧接着调用 /submit；等待返回列表
    page.wait_for_url(re.compile(r"/wms/WMS/transferDemand(\?|$)"), timeout=30000)
    page.locator("[data-testid='transfer-demand-table']").wait_for(state="visible", timeout=30000)
    say(ctx, f"新建并提交调拨需求完成：{save_resp.url}")

    ctx.page.wait_for_timeout(500)
    rows = db_select(
        "wms",
        "select id, demand_no, status, out_warehouse_id, in_warehouse_id, transfer_type, remark "
        "from wms_transfer_demand where remark=%s and del_flag='0' order by id desc limit 1",
        (remark,),
    )
    check(bool(rows), f"未在库中查到备注 {remark} 的调拨需求单")
    demand_id, demand_no, status, out_wh, in_wh, ttype, _ = rows[0]
    say(ctx, f"调拨需求单 {demand_no} id={demand_id} status={status} out={out_wh} in={in_wh} type={ttype}")
    return {"demand_id": str(demand_id), "demand_no": demand_no, "status": status}


def approve_and_transfer(ctx, demand: dict) -> dict:
    page = ctx.page
    open_transfer_demand_list(ctx)
    demand_no = demand["demand_no"]
    row = filter_demand_by_no(page, demand_no)
    open_row_menu_and_click(page, row, "审核通过")
    dialog = page.locator(".el-dialog:visible").filter(has_text="审核通过").first
    dialog.wait_for(state="visible", timeout=15000)
    with page.expect_response(
        lambda r: f"/wms/transferDemand/{demand['demand_id']}/approve" in r.url and r.request.method == "POST",
        timeout=30000,
    ):
        dialog.locator("button.el-button--primary").last.click()
    wait_toast(page, "审核通过")
    say(ctx, f"调拨需求 {demand_no} 审核通过")

    # 审核后刷新列表，定位并转仓
    row = filter_demand_by_no(page, demand_no)
    with page.expect_response(
        lambda r: f"/wms/transferDemand/{demand['demand_id']}/transferPrepare" in r.url and r.request.method == "GET",
        timeout=30000,
    ):
        open_row_menu_and_click(page, row, "转至仓库")
    dialog = page.locator("[data-testid='transfer-warehouse-dialog']")
    dialog.wait_for(state="visible", timeout=15000)
    dialog.locator("table.transfer-warehouse-table tbody tr").first.wait_for(state="visible", timeout=15000)
    confirm_btn = dialog.get_by_role("button", name="确认转仓", exact=True)
    wait_until(page, lambda: confirm_btn.is_enabled(), timeout_ms=10000)
    with page.expect_response(
        lambda r: f"/wms/transferDemand/{demand['demand_id']}/transferSubmit" in r.url and r.request.method == "POST",
        timeout=30000,
    ) as submit_info:
        confirm_btn.click()
    body = submit_info.value.json()
    wait_toast(page, "转仓成功")
    out_no = (body.get("data") or {}).get("outNo") or ""
    check(bool(out_no), f"转仓响应未返回出库单号：{body}")
    say(ctx, f"调拨需求 {demand_no} 转仓成功，出库单 {out_no}")
    return {"out_no": out_no, "transfer_response": body}


def open_transfer_outbound_list(ctx):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    with page.expect_response(lambda r: "/wms/pickingPlan/list" in r.url, timeout=30000):
        page.goto(f"{base}/wms/outbound/outboundTransfer", wait_until="domcontentloaded")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    return base


def filter_plan_by_out_nos(page, out_nos):
    if isinstance(out_nos, str):
        out_nos = [out_nos]
    expand = page.get_by_role("button", name="展开", exact=True)
    if expand.count() and expand.first.is_visible():
        expand.first.click()
    field = page.locator("[data-query-field-key='outboundOrderNo'] textarea").first
    field.wait_for(state="visible", timeout=15000)
    field.fill("\n".join(out_nos))
    with page.expect_response(lambda r: "/wms/pickingPlan/list" in r.url, timeout=30000):
        page.locator(".picking-plan-query-panel .query-btn-primary").last.click()
    for out_no in out_nos:
        row = page.locator("table tbody tr").filter(has_text=out_no).first
        row.wait_for(state="visible", timeout=20000)
    return page.locator("table tbody tr").filter(has_text=out_nos[0]).first


def filter_plan_by_out_no(page, out_no: str):
    return filter_plan_by_out_nos(page, [out_no])


def open_transfer_outbound_wait_send(ctx):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    with page.expect_response(lambda r: "/wms/pickingPlan/list" in r.url, timeout=30000):
        page.goto(f"{base}/wms/outbound/outboundTransfer", wait_until="domcontentloaded")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    tab = page.get_by_role("tab", name=re.compile(r"^待发货"))
    tab.first.click()
    page.wait_for_timeout(800)
    return base


def select_plan_rows(page, out_nos: list[str]) -> dict[str, object]:
    rows = {}
    for out_no in out_nos:
        row = page.locator("table tbody tr").filter(has_text=out_no).first
        row.wait_for(state="visible", timeout=20000)
        checkbox = row.locator("input[type=checkbox]").first
        if not checkbox.is_checked():
            checkbox.check()
        rows[out_no] = row
    return rows


def do_direct_ship(ctx, out_no):
    page = ctx.page
    out_nos = [out_no] if isinstance(out_no, str) else list(out_no)
    select_plan_rows(page, out_nos)
    with page.expect_response(
        lambda r: "/wms/pickingPlan/delivery/internalTransferShip" in r.url and r.request.method == "POST",
        timeout=30000,
    ) as ship_info:
        ship_btn = page.locator("button:visible").filter(has_text="转已发货").first
        ship_btn.wait_for(state="visible", timeout=15000)
        ship_btn.click()
        confirm = page.locator(".el-message-box:visible").last
        confirm.wait_for(state="visible", timeout=15000)
        confirm.locator(".el-message-box__btns .el-button--primary").last.click()
    resp_body = ship_info.value.json()
    wait_toast(page, "转已发货成功")
    return resp_body


def fill_transfer_logistics(ctx, out_no: str, waybill: str):
    page = ctx.page
    select_plan_rows(page, [out_no])
    page.locator("[data-testid='fill-transfer-logistics-btn']").click()
    dlg = page.locator("[data-testid='fill-transfer-logistics-dialog']:visible").last
    dlg.wait_for(state="visible", timeout=15000)
    dlg.locator(".el-select__wrapper").first.click()
    page.wait_for_timeout(500)
    item = page.locator(
        ".el-select-popper:visible .el-select-dropdown__item:visible, "
        ".el-select__popper:visible .el-select-dropdown__item:visible, "
        ".el-select-dropdown:visible .el-select-dropdown__item:visible"
    ).first
    item.wait_for(state="visible", timeout=15000)
    type_text = item.inner_text().strip()
    item.click()
    waybill_input = page.locator(
        "[data-testid='fill-logistics-waybill-input'] input, input[data-testid='fill-logistics-waybill-input']"
    ).first
    waybill_input.fill(waybill)
    with page.expect_response(
        lambda r: "/wms/pickingPlan/fillTransferLogistics" in r.url and r.request.method in ("POST", "PUT"),
        timeout=30000,
    ) as fill_info:
        page.locator("[data-testid='fill-logistics-submit-btn']").click()
    body = fill_info.value.json()
    wait_toast(page, "填写物流成功")
    dlg.wait_for(state="hidden", timeout=15000)
    say(ctx, f"[logistics] {out_no} 选择物流方式={type_text} 单号={waybill} 响应={body}")
    return body


def query_out(ctx, out_no: str):
    rows = db_select(
        "wms",
        "select id, out_no, out_status, logistics_type_id, tracking_no, send_time, out_type2 "
        "from wms_order_out where out_no=%s and del_flag='0'",
        (out_no,),
    )
    check(bool(rows), f"库中未查到出库单 {out_no}")
    return rows[0], [d[0] for d in db_select(
        "wms",
        "select column_name from information_schema.columns where table_name='wms_order_out'",
    )]


def verify_outbound_row(ctx, out_no: str, expected_status: str, expected_logistics_blank: bool | None = None):
    rows, cols = query_out(ctx, out_no)
    if "waybill_no" not in cols:
        # 兼容实际列名
        pass
    return rows


def _new_transfer_to_wait_send(ctx, tag: str, transfer_type_label: str, out_wh: str, in_wh: str, sku: str):
    ts = datetime.now().strftime("%H%M%S%f")[:-3]
    remark = f"AUTO-{tag}-{ts}"
    demand = create_internal_demand(ctx, out_wh, in_wh, sku, remark, transfer_type_label=transfer_type_label)
    result = approve_and_transfer(ctx, demand)
    out_no = result["out_no"]
    status_row = db_select("wms", "select out_status, out_type2 from wms_order_out where out_no=%s and del_flag='0'", (out_no,))
    check(bool(status_row), f"{tag} 未查到新出库单 {out_no}")
    out_status, out_type2 = status_row[0]
    pick_no = None
    if out_status == "WAIT_PICK":
        pick = advance_picking_to_send(ctx, out_no)
        pick_no = pick["pick_no"]
        out_status = pick["out_status"]
    say(ctx, f"[{tag}] 需求单={demand['demand_no']} 出库单={out_no} 拣货单={pick_no} 出库状态={out_status} out_type2={out_type2}")
    check(out_status == "WAIT_SEND", f"{tag} 出库状态应为 WAIT_SEND，实际 {out_status}")
    return {"demand": demand, "out_no": out_no, "pick_no": pick_no, "remark": remark, "ts": ts, "out_type2": out_type2}


def case_t7(ctx):
    data = _new_transfer_to_wait_send(ctx, "T7", "疵品调拨", "厦门普货仓", "库内疵品仓",
                                      str(ctx.vars.get("sku") or "MT190172-WH1-S"))
    out_no = data["out_no"]
    _wait_send_out_row(ctx, out_no)
    toast = _blocked_fill_logistics_defective(ctx, out_no)
    _verify_out(ctx, out_no, "WAIT_SEND", None)
    resp = do_direct_ship(ctx, out_no)
    _verify_out(ctx, out_no, "SEND", None)
    in_no = _verify_inbound(ctx, out_no, 971)
    return {"case": "T7", "demand": data["demand"]["demand_no"], "out_no": out_no, "pick_no": data["pick_no"],
            "in_no": in_no, "out_type2": data["out_type2"], "blocked_toast": toast, "ship_response": resp}


def case_t8(ctx):
    page = ctx.page
    data_a = _new_transfer_to_wait_send(ctx, "T8A", "库内调拨", "厦门普货仓", "厦门定制仓",
                                        str(ctx.vars.get("sku_a") or "MT230194-BK1-XS/S"))
    data_b = _new_transfer_to_wait_send(ctx, "T8B", "疵品调拨", "厦门普货仓", "库内疵品仓",
                                        str(ctx.vars.get("sku_b") or "ACb53021-BK01b-OS-1"))
    out_a, out_b = data_a["out_no"], data_b["out_no"]
    open_transfer_outbound_wait_send(ctx)
    filter_plan_by_out_nos(page, [out_a, out_b])
    page.locator("[data-testid='fill-transfer-logistics-btn']").wait_for(state="visible", timeout=15000)
    resp = do_direct_ship(ctx, [out_a, out_b])
    _verify_out(ctx, out_a, "SEND", None)
    _verify_out(ctx, out_b, "SEND", None)
    in_a = _verify_inbound(ctx, out_a, 563)
    in_b = _verify_inbound(ctx, out_b, 971)
    return {"case": "T8", "internal": {"demand": data_a["demand"]["demand_no"], "out_no": out_a, "pick_no": data_a["pick_no"], "in_no": in_a},
            "defective": {"demand": data_b["demand"]["demand_no"], "out_no": out_b, "pick_no": data_b["pick_no"], "in_no": in_b},
            "ship_response": resp}


def case_t9(ctx):
    page = ctx.page
    data_a = _new_transfer_to_wait_send(ctx, "T9A", "库内调拨", "厦门整单仓", "厦门普货仓",
                                        str(ctx.vars.get("sku_a") or "YD250038-RD2c-L"))
    data_b = _new_transfer_to_wait_send(ctx, "T9B", "疵品调拨", "厦门普货仓", "库内疵品仓",
                                        str(ctx.vars.get("sku_b") or "ACb53021-BK01b-OS-1"))
    out_a, out_b = data_a["out_no"], data_b["out_no"]

    open_transfer_outbound_wait_send(ctx)
    filter_plan_by_out_nos(page, [out_a, out_b])
    select_plan_rows(page, [out_a, out_b])
    page.locator("button:visible").filter(has_text="转已发货").first.click()
    block_toast = wait_toast(page, f"请先填写物流方式和物流单号：{out_a}")
    check(page.locator(".el-message-box:visible").count() == 0, "混合缺物流拦截时不应出现确认框")
    say(ctx, f"[T9] 混合缺物流拦截提示={block_toast}")
    _verify_out(ctx, out_a, "WAIT_SEND", None)
    _verify_out(ctx, out_b, "WAIT_SEND", None)

    waybill = f"TEST-T9-{data_a['ts']}"
    open_transfer_outbound_wait_send(ctx)
    filter_plan_by_out_no(page, out_a)
    fill_resp = fill_transfer_logistics(ctx, out_a, waybill)
    _verify_out(ctx, out_a, "WAIT_SEND", waybill)
    _verify_out(ctx, out_b, "WAIT_SEND", None)

    open_transfer_outbound_wait_send(ctx)
    filter_plan_by_out_nos(page, [out_a, out_b])
    resp = do_direct_ship(ctx, [out_a, out_b])
    _verify_out(ctx, out_a, "SEND", waybill)
    _verify_out(ctx, out_b, "SEND", None)
    return {"case": "T9", "internal": {"demand": data_a["demand"]["demand_no"], "out_no": out_a, "pick_no": data_a["pick_no"], "waybill": waybill},
            "defective": {"demand": data_b["demand"]["demand_no"], "out_no": out_b, "pick_no": data_b["pick_no"]},
            "blocked_toast": block_toast, "fill_response": fill_resp, "ship_response": resp}


def _new_internal_to_wait_send(ctx, tag: str, out_wh: str, in_wh: str, sku: str):
    return _new_transfer_to_wait_send(ctx, tag, "库内调拨", out_wh, in_wh, sku)


def _blocked_fill_logistics_defective(ctx, out_no: str):
    page = ctx.page
    select_plan_rows(page, [out_no])
    page.locator("[data-testid='fill-transfer-logistics-btn']").click()
    toast = wait_toast(page, "疵品调拨无需填写物流，请剔除后再操作")
    check(page.locator("[data-testid='fill-transfer-logistics-dialog']:visible").count() == 0, "疵品调拨不应打开填写物流弹窗")
    say(ctx, f"[{out_no}] 疵品调拨填写物流拦截提示={toast}")
    return toast


def _blocked_direct_ship(ctx, out_no: str):
    page = ctx.page
    select_plan_rows(page, [out_no])
    ship_btn = page.locator("button:visible").filter(has_text="转已发货").first
    ship_btn.wait_for(state="visible", timeout=15000)
    ship_btn.click()
    toast = wait_toast(page, f"请先填写物流方式和物流单号：{out_no}")
    check(page.locator(".el-message-box:visible").count() == 0, "缺物流拦截时不应出现确认框")
    say(ctx, f"[{out_no}] 缺物流拦截提示={toast}")
    return toast


def sign_transfer_package(ctx, out_no: str):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    with page.expect_response(lambda r: "/wms/transferPackageReceive/list" in r.url, timeout=30000):
        page.goto(f"{base}/wms/inbound/transferPackageReceive", wait_until="domcontentloaded")
    page.locator("#transferPackageReceiveTablePanel table tbody tr").first.wait_for(state="visible", timeout=30000)
    _pick_select_by_field(page, _field_by_label(page, "调拨类型"), "库内调拨")
    box = page.locator("[data-query-field-key='outNo'] textarea").first
    box.fill(out_no)
    with page.expect_response(
        lambda r: "/wms/transferPackageReceive/list" in r.url and r.request.method == "POST",
        timeout=30000,
    ):
        page.locator(".query-btn-primary").last.click()
    row = page.locator("#transferPackageReceiveTablePanel table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    cb = row.locator("input.standard-checkbox").first
    if not cb.is_checked():
        cb.check()
    page.locator("button:visible").filter(has_text=re.compile(r"^签收$")).first.click()
    modal = page.locator("section.standard-modal.form-modal:visible").last
    modal.wait_for(state="visible", timeout=15000)
    with page.expect_response(
        lambda r: "/wms/transferPackageReceive/receive" in r.url and r.request.method in ("POST", "PUT"),
        timeout=30000,
    ):
        modal.locator(".standard-modal-footer .query-btn-primary").click()
    wait_toast(page, "签收成功")
    say(ctx, f"[{out_no}] 包裹签收完成")
    return True


def _verify_inbound(ctx, out_no: str, wh_id: int):
    rows = db_select(
        "wms",
        "select in_no, in_status, in_type, in_type2, warehouse_id from wms_order_in "
        "where relation_no=%s and del_flag='0' order by id desc",
        (out_no,),
    )
    check(bool(rows), f"出库单 {out_no} 未生成入库单")
    in_no, status, in_type, in_type2, warehouse_id = rows[0]
    check(str(warehouse_id) == str(wh_id), f"入库单 {in_no} 仓库应为 {wh_id}，实际 {warehouse_id}")
    say(ctx, f"[{out_no}] 入库单 {in_no} 状态={status} 类型={in_type}/{in_type2} 仓库={warehouse_id}")
    return in_no


def _verify_out(ctx, out_no: str, expect_status: str, waybill: str | None = None):
    row, _ = query_out(ctx, out_no)
    _id, _no, out_status, logistics_type_id, tracking_no, _send_time, out_type2 = row
    say(ctx, f"[{out_no}] DB 状态={out_status} 物流方式={logistics_type_id} 物流单号={tracking_no} out_type2={out_type2}")
    check(out_status == expect_status, f"出库单 {out_no} 状态应为 {expect_status}，实际 {out_status}")
    if waybill is not None:
        check(str(tracking_no or "") == waybill, f"出库单 {out_no} 物流单号应为 {waybill}，实际 {tracking_no}")
        check(bool(logistics_type_id), f"出库单 {out_no} 物流方式未保存")
    else:
        check(not logistics_type_id and not str(tracking_no or "").strip(), f"出库单 {out_no} 物流字段应为空，实际 {logistics_type_id}/{tracking_no}")
    return row


def _wait_send_out_row(ctx, out_no: str):
    page = ctx.page
    open_transfer_outbound_wait_send(ctx)
    filter_plan_by_out_no(page, out_no)
    page.locator("[data-testid='fill-transfer-logistics-btn']").wait_for(state="visible", timeout=15000)


def case_t1(ctx):
    data = _new_internal_to_wait_send(ctx, "T1", "厦门普货仓", "厦门定制仓", str(ctx.vars.get("sku") or "MT200067-SK3-L2"))
    out_no = data["out_no"]
    _wait_send_out_row(ctx, out_no)
    resp = do_direct_ship(ctx, out_no)
    _verify_out(ctx, out_no, "SEND", None)
    in_no = _verify_inbound(ctx, out_no, 563)
    demand_row = db_select("wms", "select demand_no, status from wms_transfer_demand where id=%s", (data["demand"]["demand_id"],))[0]
    say(ctx, f"T1 需求单={demand_row}")
    return {"case": "T1", "demand": data["demand"]["demand_no"], "out_no": out_no, "pick_no": data["pick_no"],
            "in_no": in_no, "ship_response": resp}


def case_t2(ctx):
    data = _new_internal_to_wait_send(ctx, "T2", "厦门普货仓", "厦门定制仓", str(ctx.vars.get("sku") or "MT200277-BE1s-XL/XXL"))
    out_no = data["out_no"]
    waybill = f"TEST-T2-{data['ts']}"
    _wait_send_out_row(ctx, out_no)
    fill_resp = fill_transfer_logistics(ctx, out_no, waybill)
    resp = do_direct_ship(ctx, out_no)
    _verify_out(ctx, out_no, "SEND", waybill)
    in_no = _verify_inbound(ctx, out_no, 563)
    return {"case": "T2", "demand": data["demand"]["demand_no"], "out_no": out_no, "pick_no": data["pick_no"],
            "in_no": in_no, "waybill": waybill, "fill_response": fill_resp, "ship_response": resp}


def case_t3(ctx):
    data = _new_internal_to_wait_send(ctx, "T3", "厦门整单仓", "厦门普货仓", str(ctx.vars.get("sku") or "NY230019-GN3f-XXL"))
    out_no = data["out_no"]
    _wait_send_out_row(ctx, out_no)
    toast = _blocked_direct_ship(ctx, out_no)
    _verify_out(ctx, out_no, "WAIT_SEND", None)
    return {"case": "T3", "demand": data["demand"]["demand_no"], "out_no": out_no, "pick_no": data["pick_no"],
            "blocked_toast": toast}


def case_t4(ctx):
    data = _new_internal_to_wait_send(ctx, "T4", "厦门整单仓", "厦门普货仓", str(ctx.vars.get("sku") or "MT230387-SK4s-XXL"))
    out_no = data["out_no"]
    waybill = f"TEST-T4-{data['ts']}"
    _wait_send_out_row(ctx, out_no)
    toast = _blocked_direct_ship(ctx, out_no)
    _verify_out(ctx, out_no, "WAIT_SEND", None)
    fill_resp = fill_transfer_logistics(ctx, out_no, waybill)
    resp = do_direct_ship(ctx, out_no)
    _verify_out(ctx, out_no, "SEND", waybill)
    sign_transfer_package(ctx, out_no)
    in_no = _verify_inbound(ctx, out_no, 565)
    return {"case": "T4", "demand": data["demand"]["demand_no"], "out_no": out_no, "pick_no": data["pick_no"],
            "in_no": in_no, "waybill": waybill, "blocked_toast": toast, "fill_response": fill_resp, "ship_response": resp}


def case_t6(ctx):
    out_no = str(ctx.vars["OUT_NO"])
    waybill = str(ctx.vars.get("WAYBILL") or f"TEST-T6-{int(time.time()) % 1000000000}")
    _wait_send_out_row(ctx, out_no)
    toast = _blocked_direct_ship(ctx, out_no)
    _verify_out(ctx, out_no, "WAIT_SEND", None)
    fill_resp = fill_transfer_logistics(ctx, out_no, waybill)
    resp = do_direct_ship(ctx, out_no)
    _verify_out(ctx, out_no, "SEND", waybill)
    sign_transfer_package(ctx, out_no)
    in_no = _verify_inbound(ctx, out_no, 565)
    return {"case": "T6", "out_no": out_no, "in_no": in_no, "waybill": waybill,
            "blocked_toast": toast, "fill_response": fill_resp, "ship_response": resp}


def _picking_list_open_and_filter(page, base: str, pick_no: str):
    with page.expect_response(lambda r: "/wms/pickList/list" in r.url, timeout=30000):
        page.goto(f"{base}/wms/outboundOps/pickingList", wait_until="domcontentloaded")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    page.get_by_role("tab", name="全部", exact=True).click()
    page.wait_for_timeout(300)
    expand = page.get_by_role("button", name="展开", exact=True).first
    if expand.count() and expand.is_visible():
        expand.click()
        page.wait_for_timeout(300)
    no_field = _field_by_label(page, "拣货单号")
    no_field.locator("input, textarea").first.fill(pick_no)
    with page.expect_response(lambda r: "/wms/pickList/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    row = page.locator("table tbody tr").filter(has_text=pick_no).first
    row.wait_for(state="visible", timeout=20000)
    return row


def _picking_row_more_click(page, row, action_text: str):
    more = row.get_by_role("button", name="更多", exact=True).first
    more.wait_for(state="visible", timeout=10000)
    more.click()
    menu = page.locator(".row-action-menu:visible, .erp-row-action-menu-portal:visible").last
    menu.wait_for(state="visible", timeout=10000)
    item = menu.get_by_role("button", name=action_text, exact=True).first
    item.wait_for(state="visible", timeout=10000)
    check(item.is_enabled(), f"拣货单操作「{action_text}」不可用，title={item.get_attribute('title')}")
    item.click()


def advance_picking_to_send(ctx, out_no: str, pick_no: str | None = None):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    if not pick_no:
        rows = db_select(
            "wms",
            "select picking_order_no, picker, shipping_mode, picking_method, packing_status "
            "from wms_picking_plan where outbound_order_no=%s and del_flag='0' "
            "and picking_order_no is not null and picking_order_no<>'' order by id desc limit 1",
            (out_no,),
        )
        check(bool(rows), f"未查到出库单 {out_no} 对应的拣货计划")
        pick_no = rows[0][0]
        say(ctx, f"[pick] {out_no} 拣货单 {pick_no} plan={rows[0][1:]}")

    def _stage():
        rs = db_select(
            "wms",
            "select work_stage, picking_status from wms_picking_order where picking_order_no=%s and del_flag='0' order by id desc limit 1",
            (pick_no,),
        )
        return rs[0] if rs else (None, None)

    def _out_status():
        rs = db_select("wms", "select out_status from wms_order_out where out_no=%s and del_flag='0'", (out_no,))
        return rs[0][0] if rs else None

    stage, pstatus = _stage()
    say(ctx, f"[pick] 初始 work_stage={stage} picking_status={pstatus} out_status={_out_status()}")

    if stage == "WAIT_ASSIGN":
        row = _picking_list_open_and_filter(page, base, pick_no)
        _picking_row_more_click(page, row, "分配拣货员")
        dlg = page.locator(".el-dialog.assign-picker-dialog:visible").last
        dlg.wait_for(state="visible", timeout=15000)
        wrapper = dlg.locator(".el-select__wrapper").first
        wrapper.click()
        page.wait_for_timeout(300)
        item = page.locator(".el-select-popper:visible .el-select-dropdown__item:visible, .el-select__popper:visible .el-select-dropdown__item:visible, .el-select-dropdown:visible .el-select-dropdown__item:visible").first
        item.wait_for(state="visible", timeout=15000)
        picker_text = item.inner_text().strip()
        item.click()
        say(ctx, f"[pick] 选择拣货人 {picker_text}")
        with page.expect_response(
            lambda r: "/wms/pickList/assignPicker" in r.url and r.request.method == "POST",
            timeout=30000,
        ):
            dlg.get_by_role("button", name="确定", exact=True).click()
        wait_toast(page, "已分配")
        wait_until(page, lambda: _stage()[0] == "WAIT_PRINT", timeout_ms=15000)
        stage, pstatus = _stage()
        say(ctx, f"[pick] 分配后 work_stage={stage} picking_status={pstatus}")

    if stage == "WAIT_PRINT":
        row = _picking_list_open_and_filter(page, base, pick_no)
        print_btn = row.get_by_role("button", name="打印", exact=True).first
        print_btn.wait_for(state="visible", timeout=15000)
        print_btn.click()
        dlg = page.locator(".el-dialog.picking-a4-print-dialog:visible").last
        dlg.wait_for(state="visible", timeout=20000)
        wait_until(page, lambda: dlg.locator(".a4-preview-scroll .el-loading-mask").count() == 0, timeout_ms=30000)
        next_btn = dlg.get_by_role("button", name="打印并进入下一环节", exact=True).first
        next_btn.wait_for(state="visible", timeout=20000)
        wait_until(page, lambda: next_btn.is_enabled(), timeout_ms=30000)
        with page.expect_response(
            lambda r: "/wms/pickingPlan/printAdvance" in r.url and r.request.method == "POST",
            timeout=30000,
        ):
            next_btn.click()
        wait_until(page, lambda: _stage()[0] == "ASSIGNED_PRINTED", timeout_ms=20000)
        dlg.wait_for(state="hidden", timeout=20000)
        stage, pstatus = _stage()
        say(ctx, f"[pick] A4打印后 work_stage={stage} picking_status={pstatus} out_status={_out_status()}")

    if stage in ("ASSIGNED_PRINTED", "PDA_PUSHED"):
        row = _picking_list_open_and_filter(page, base, pick_no)
        row.locator("input.standard-checkbox").first.check()
        page.get_by_role("button", name="完成拣货任务", exact=True).first.click()
        dlg = page.locator(".el-dialog.picking-complete-dialog:visible").last
        dlg.wait_for(state="visible", timeout=20000)
        wait_until(page, lambda: dlg.locator(".complete-dialog-body .el-loading-mask").count() == 0, timeout_ms=30000)
        dlg.locator(".complete-detail-table tbody tr").first.wait_for(state="visible", timeout=20000)
        with page.expect_response(
            lambda r: "/wms/pickList/completePick" in r.url and r.request.method == "POST",
            timeout=30000,
        ):
            dlg.locator(".picking-complete-dialog-footer").get_by_role("button", name="确认", exact=True).click()
        wait_toast(page, "操作成功")
        dlg.wait_for(state="hidden", timeout=15000)
        wait_until(page, lambda: _stage()[1] not in ("WAIT_PICK", "PICKING", None), timeout_ms=15000)
        say(ctx, f"[pick] 完成拣货后 work_stage/picking_status={_stage()} out_status={_out_status()}")

    return {"pick_no": pick_no, "picking": _stage(), "out_status": _out_status()}


def create_unsourced_return(ctx, sku: str, remark: str, tracking_no: str) -> dict:
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    with page.expect_response(lambda r: "/wms/orderIn/returnInbound/warehouseOptions" in r.url, timeout=30000):
        page.goto(f"{base}/wms/orderInChild/unsourcedReturn?from=/wms/returns/returnList", wait_until="domcontentloaded")
    page.get_by_text("新建无源退件", exact=True).wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(500)
    _pick_select_by_field(page, _field_by_label(page, "入库仓库"), "厦门普货仓")
    _field_by_label(page, "是否质检").get_by_text("需要", exact=True).click()
    _field_by_label(page, "物流单号").locator("input").first.fill(tracking_no)
    _field_by_label(page, "备注").locator("textarea").first.fill(remark)
    quick = page.locator("input[aria-label='快速添加SKU']")
    quick.wait_for(state="visible", timeout=15000)
    quick.fill(sku)
    quick.press("Enter")
    row = page.locator("table.unsourced-return-goods-table tbody tr").filter(has_text=sku).first
    row.wait_for(state="visible", timeout=20000)
    say(ctx, f"[return] 已添加 SKU {sku} 行文本={re.sub(chr(92)+'s+', ' ', row.inner_text()).strip()[:120]}")
    with page.expect_response(
        lambda r: "/wms/orderIn/returnInbound" in r.url and r.request.method == "POST" and r.url.rstrip("/").endswith("/returnInbound"),
        timeout=30000,
    ) as create_info:
        page.get_by_role("button", name="提交审核", exact=True).click()
    body = create_info.value.json()
    wait_until(page, lambda: any("提交成功" in m for m in _visible_messages(page)) or page.get_by_text("提交待恢复", exact=False).count() > 0, timeout_ms=10000)
    data = body.get("data") or {}
    in_id = str(data.get("id") or "")
    check(bool(in_id), f"无源退件创建响应缺少 id：{body}")
    rows = db_select(
        "wms",
        "select id, in_no, in_status, in_type2, is_qc, warehouse_id, qc_inspection_id, remark "
        "from wms_order_in where id=%s",
        (in_id,),
    )
    check(bool(rows), f"库中未查到无源退件入库单 id={in_id}")
    in_no, in_status, in_type2, is_qc, wh_id, qc_id, _remark = rows[0][1:]
    say(ctx, f"[return] 新建成功 ID={in_id} 入库单={in_no} 状态={in_status} 类型={in_type2} is_qc={is_qc} 仓={wh_id} qcId={qc_id}")
    return {
        "id": in_id, "in_no": in_no, "status": in_status, "qc_id": qc_id,
        "tracking_no": tracking_no, "remark": remark,
        "submission_pending": data.get("submissionPending"),
        "integration_notice": data.get("integrationNotice"),
    }


def case_return_new(ctx):
    ts = datetime.now().strftime("%H%M%S%f")[:-3]
    remark = f"AUTO-T5RET-{ts}"
    data = create_unsourced_return(ctx, str(ctx.vars.get("sku") or "MT200067-SK3-L2"), remark, f"TEST-RET-{ts}")
    result = {"return": data}
    return result


def case_retry_return(ctx):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    in_id = str(ctx.vars["IN_ID"])
    page.goto(f"{base}/wms/orderInChild/unsourcedReturn?id={in_id}&from=/wms/returns/returnList", wait_until="domcontentloaded")
    page.wait_for_timeout(1500)
    btn = page.get_by_role("button", name="重试提交", exact=True)
    if btn.count() and btn.is_visible():
        with page.expect_response(
            lambda r: f"/wms/orderIn/returnInbound/{in_id}/retrySubmission" in r.url and r.request.method == "POST",
            timeout=30000,
        ) as resp_info:
            btn.click()
        body = resp_info.value.json()
        say(ctx, f"[retry] response code={body.get('code')} msg={body.get('msg')} submissionPending={(body.get('data') or {}).get('submissionPending')} notice={(body.get('data') or {}).get('integrationNotice')}")
        page.wait_for_timeout(1500)
        say(ctx, f"[retry] page text pending={page.get_by_text('提交待恢复', exact=False).count()} toast={_visible_messages(page)}")
        return {"retry_response": body, "page_text": page.locator("body").inner_text()[:400]}
    return {"message": "no retry button", "buttons": [b.inner_text() for b in page.locator("button:visible").all()]}


def demo_unsourced_pending(ctx):
    ts = datetime.now().strftime("%H%M%S%f")[:-3]
    remark = f"DEMO-UNSOURCED-{ts}"
    tracking_no = f"DEMO-RET-{ts}"
    data = create_unsourced_return(ctx, str(ctx.vars.get("sku") or "MT200067-SK3-L2"), remark, tracking_no)
    page = ctx.page
    pending = page.get_by_text("提交待恢复", exact=False)
    pending.wait_for(state="visible", timeout=10000)
    body_text = page.locator("body").inner_text()
    say(ctx, f"[demo] 新建响应 id={data['id']} 入库单={data['in_no']} status={data['status']} submissionPending={data.get('submission_pending')} integrationNotice={data.get('integration_notice')}")
    say(ctx, f"[demo] 页面提示={' | '.join(line.strip() for line in body_text.splitlines() if '提交待恢复' in line or '已登记' in line)}")
    check(data.get("submission_pending") is True, f"新建响应未返回 submissionPending=true：{data}")
    check(page.get_by_text("提交待恢复", exact=False).count() > 0, f"页面未出现提交待恢复提示")
    return {"IN_ID": str(data["id"]), "IN_NO": str(data["in_no"]), "DEMO_REMARK": remark}


def demo_unsourced_retry(ctx):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    in_id = str(ctx.vars["IN_ID"])
    page.goto(f"{base}/wms/orderInChild/unsourcedReturn?id={in_id}&from=/wms/returns/returnList", wait_until="domcontentloaded")
    btn = page.get_by_role("button", name="重试提交", exact=True)
    btn.wait_for(state="visible", timeout=20000)
    with page.expect_response(
        lambda r: f"/wms/orderIn/returnInbound/{in_id}/retrySubmission" in r.url and r.request.method == "POST",
        timeout=30000,
    ) as resp_info:
        btn.click()
    body = resp_info.value.json()
    data = body.get("data") or {}
    pending = page.get_by_text("提交待恢复", exact=False)
    pending.wait_for(state="visible", timeout=10000)
    say(ctx, f"[demo] 重试提交响应 code={body.get('code')} msg={body.get('msg')} submissionPending={data.get('submissionPending')} integrationNotice={data.get('integrationNotice')}")
    say(ctx, f"[demo] 重试后页面仍显示提交待恢复，url={page.url}")
    check(body.get("code") in (200, "200", 0, "0"), f"重试接口异常：{body}")
    check(data.get("submissionPending") is True, f"重试响应未保持 submissionPending=true：{body}")
    check(page.get_by_text("提交待恢复", exact=False).count() > 0, f"重试后页面未显示提交待恢复提示")
    return {"IN_ID": in_id}


def guide_unsourced_pages(ctx):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = workspace_dir() / "browser" / "probes" / f"unsourced-return-guide-{ts}"
    outdir.mkdir(parents=True, exist_ok=True)

    page.goto(f"{base}/wms/returns/returnList", wait_until="domcontentloaded")
    new_entry = page.get_by_text("新建无源退件", exact=True).first
    new_entry.wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(800)
    page.screenshot(path=str(outdir / "01-return-list.png"))

    with page.expect_response(lambda r: "/wms/orderIn/returnInbound/warehouseOptions" in r.url, timeout=30000):
        new_entry.click()
    page.wait_for_timeout(800)
    _pick_select_by_field(page, _field_by_label(page, "入库仓库"), "厦门普货仓")
    _field_by_label(page, "是否质检").get_by_text("需要", exact=True).click()
    _field_by_label(page, "物流单号").locator("input").first.fill(f"MANUAL-RET-{ts}")
    _field_by_label(page, "备注").locator("textarea").first.fill(f"MANUAL-UNSOURCED-{ts}")
    quick = page.locator("input[aria-label='快速添加SKU']")
    quick.wait_for(state="visible", timeout=15000)
    quick.fill("MT200067-SK3-L2")
    quick.press("Enter")
    page.locator("table.unsourced-return-goods-table tbody tr").filter(has_text="MT200067-SK3-L2").first.wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(300)
    page.screenshot(path=str(outdir / "02-form-filled.png"))

    with page.expect_response(
        lambda r: "/wms/orderIn/returnInbound" in r.url and r.request.method == "POST" and r.url.rstrip("/").endswith("/returnInbound"),
        timeout=30000,
    ) as create_info:
        page.get_by_role("button", name="提交审核", exact=True).click()
    body = create_info.value.json()
    page.get_by_text("提交待恢复", exact=False).wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(500)
    page.screenshot(path=str(outdir / "03-after-submit.png"))

    retry = page.get_by_role("button", name="重试提交", exact=True)
    retry.wait_for(state="visible", timeout=15000)
    retry.scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    page.screenshot(path=str(outdir / "04-retry-button.png"))
    in_id = str((body.get("data") or {}).get("id") or "")
    with page.expect_response(
        lambda r: f"/wms/orderIn/returnInbound/{in_id}/retrySubmission" in r.url and r.request.method == "POST",
        timeout=30000,
    ) as retry_info:
        retry.click()
    retry_body = retry_info.value.json()
    page.get_by_text("提交待恢复", exact=False).wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(500)
    page.screenshot(path=str(outdir / "05-after-retry.png"))
    say(ctx, f"GUIDE_DIR={outdir} ID={in_id} submit_pending={(body.get('data') or {}).get('submissionPending')} retry_pending={(retry_body.get('data') or {}).get('submissionPending')}")
    return {"guide_dir": str(outdir), "IN_ID": in_id}


def _other_qc_open_list(ctx, qc_no: str):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    with page.expect_response(lambda r: "/oms/otherInboundQc/list" in r.url, timeout=30000):
        page.goto(f"{base}/purchase/qc/otherInboundQc", wait_until="domcontentloaded")
    page.locator("#otherInboundQcTablePanel table tbody tr").first.wait_for(state="visible", timeout=30000)
    field = _field_by_label(page, "质检单号").locator("input").first
    field.fill(qc_no)
    with page.expect_response(lambda r: "/oms/otherInboundQc/list" in r.url, timeout=30000):
        field.press("Enter")
    row = page.locator("#otherInboundQcTablePanel table tbody tr").filter(has_text=qc_no).first
    row.wait_for(state="visible", timeout=20000)
    return row


def _other_qc_row_more(page, row, action_text: str):
    more = row.get_by_role("button", name="更多", exact=True).first
    more.wait_for(state="visible", timeout=10000)
    more.click()
    menu = page.locator(".erp-row-action-menu-portal:visible, .row-action-menu:visible").last
    menu.wait_for(state="visible", timeout=10000)
    item = menu.get_by_role("button", name=action_text, exact=True).first
    item.wait_for(state="visible", timeout=10000)
    item.click()


def advance_other_inbound_qc(ctx, qc_id: str, qc_no: str, accepted: int = 0, defective: int = 1):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    state = db_select("oms", "select status, related_defect_confirm_no, related_purchase_dispute_no from oms_qc_inspection where id=%s", (int(qc_id),))
    check(bool(state), f"未查到其他入库质检单 {qc_id}")
    status, cpjc_no, zyd_no = state[0]
    say(ctx, f"[other-qc] 初始 QC={qc_no} status={status} cpjc={cpjc_no} dispute={zyd_no}")

    if status == "to_assign":
        row = _other_qc_open_list(ctx, qc_no)
        _other_qc_row_more(page, row, "分配")
        dlg = page.locator(".el-dialog:visible").filter(has_text="分配质检员").last
        dlg.wait_for(state="visible", timeout=15000)
        dlg.locator(".el-select__wrapper").first.click()
        page.wait_for_timeout(500)
        item = page.locator(
            ".el-select-popper:visible .el-select-dropdown__item:visible, "
            ".el-select__popper:visible .el-select-dropdown__item:visible, "
            ".el-select-dropdown:visible .el-select-dropdown__item:visible"
        ).first
        item.wait_for(state="visible", timeout=15000)
        inspector = item.inner_text().strip()
        item.click()
        with page.expect_response(
            lambda r: "/oms/otherInboundQc/assign" in r.url and r.request.method in ("POST", "PUT"),
            timeout=30000,
        ):
            dlg.get_by_role("button", name="确定", exact=True).click()
        wait_toast(page, "分配成功")
        say(ctx, f"[other-qc] 已分配质检员={inspector}")
        wait_until(page, lambda: db_select("oms", "select status from oms_qc_inspection where id=%s", (int(qc_id),))[0][0] == "to_execute", timeout_ms=15000)
        status = "to_execute"

    if status == "to_execute":
        row = _other_qc_open_list(ctx, qc_no)
        row.get_by_role("button", name="编辑", exact=True).first.click()
        page.get_by_text("其他入库质检编辑", exact=True).wait_for(state="visible", timeout=20000)
        wait_until(page, lambda: page.locator("table.other-inbound-qc-table tbody tr .qty-input input").count() >= 2, timeout_ms=20000)
        tr = page.locator("table.other-inbound-qc-table tbody tr").first
        tr.wait_for(state="visible", timeout=20000)
        qty_inputs = tr.locator(".qty-input input")
        check(qty_inputs.count() >= 2, f"质检明细数量输入框应至少 2 个，实际 {qty_inputs.count()}")
        qty_inputs.nth(0).fill(str(accepted))
        qty_inputs.nth(0).press("Tab")
        qty_inputs.nth(1).fill(str(defective))
        qty_inputs.nth(1).press("Tab")
        page.wait_for_timeout(300)
        if defective > 0:
            upload_span = tr.locator(".defect-image-upload")
            upload_span.wait_for(state="visible", timeout=10000)
            defect_img = workspace_dir() / "browser" / "probes" / "defect-test.png"
            with page.expect_response(
                lambda r: "/oss/upload" in r.url or "/resource/access/oss" in r.url,
                timeout=30000,
            ) as up_info:
                upload_span.locator("input[type=file]").set_input_files(str(defect_img))
            up_body = up_info.value.json()
            check(str(up_body.get("code")) == "200", f"疵品图片上传失败: {up_body}")
            say(ctx, f"[other-qc] 已上传疵品图片 ossId={up_body.get('data', {}).get('ossId')}")
            page.wait_for_timeout(500)
        with page.expect_response(
            lambda r: f"/oms/otherInboundQc/submitResult/{qc_id}" in r.url and r.request.method == "POST",
            timeout=30000,
        ) as submit_info:
            page.get_by_role("button", name="提交结果", exact=True).click()
        body = submit_info.value.json()
        say(ctx, f"[other-qc] 提交结果响应 code={body.get('code')} msg={body.get('msg')}")
        wait_toast(page, "已提交结果")
        wait_until(page, lambda: db_select("oms", "select status from oms_qc_inspection where id=%s", (int(qc_id),))[0][0] in ("pending_bind", "defect_inout_confirm"), timeout_ms=15000)
        status = db_select("oms", "select status from oms_qc_inspection where id=%s", (int(qc_id),))[0][0]
        say(ctx, f"[other-qc] 提交结果后状态={status}")

    if status == "pending_bind":
        row = _other_qc_open_list(ctx, qc_no)
        _other_qc_row_more(page, row, "疵品绑定")
        modal = page.locator("section.standard-modal.bind-modal:visible").last
        modal.wait_for(state="visible", timeout=15000)
        modal.locator(".bind-pane-btn").first.wait_for(state="visible", timeout=15000)
        wait_until(page, lambda: modal.locator(".bind-pane-btn").first.is_enabled(), timeout_ms=20000)
        modal.get_by_role("button", name="一键绑定", exact=True).click()
        page.wait_for_timeout(500)
        with page.expect_response(
            lambda r: r.url.split("?")[0].endswith("/bindDefect") and r.request.method == "POST",
            timeout=30000,
        ) as bind_info:
            modal.get_by_role("button", name="确定", exact=True).click()
        body = bind_info.value.json()
        say(ctx, f"[other-qc] 绑定疵品供应商请求 {bind_info.value.url} 响应 code={body.get('code')} msg={body.get('msg')}")
        wait_toast(page, "绑定成功")
        modal.wait_for(state="hidden", timeout=15000)
        wait_until(page, lambda: bool(db_select("oms", "select related_defect_confirm_no from oms_qc_inspection where id=%s", (int(qc_id),))[0][0]), timeout_ms=15000)

    final = db_select("oms", "select status, related_defect_confirm_no, related_purchase_dispute_no from oms_qc_inspection where id=%s", (int(qc_id),))[0]
    say(ctx, f"[other-qc] 完成 QC={qc_no} status={final[0]} cpjc={final[1]} dispute={final[2]}")
    return {"qc_id": qc_id, "qc_no": qc_no, "status": final[0], "cpjc_no": final[1], "dispute_no": final[2]}


def create_logistics_return_qc(ctx, tracking_no: str):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    with page.expect_response(lambda r: "/wms/orderIn/" in r.url and "/list" in r.url, timeout=30000):
        page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    page.wait_for_timeout(500)
    btn = page.get_by_role("button", name="物流退包", exact=True).first
    btn.wait_for(state="visible", timeout=20000)
    btn.click()
    modal = page.locator("section.logistics-return-modal:visible").last
    modal.wait_for(state="visible", timeout=15000)
    modal.locator("#logisticsReturnTracking").fill(tracking_no)
    with page.expect_response(lambda r: "/wms/orderIn/logisticsReturn/preview" in r.url, timeout=30000) as prev_info:
        modal.get_by_role("button", name="查询", exact=True).click()
    prev_body = prev_info.value.json()
    cands = prev_body.get("data") or []
    say(ctx, f"[logistics-return] tracking={tracking_no} preview={json.dumps(cands, ensure_ascii=False)[:1500]}")
    check(bool(cands), f"物流退包查询无候选 tracking={tracking_no}")
    creatable = [c for c in cands if c.get("creatable")]
    check(bool(creatable), f"物流退包无可用候选 tracking={tracking_no}")
    row = creatable[0]
    check(bool(row.get("defectInsideWarehouseId")), f"发货仓未绑定库内疵品仓 tracking={tracking_no}")
    # 默认选中第一个可创建行；若有多行则点选第一行
    radio = modal.locator("table.logistics-return-table tbody tr").filter(has_text=str(row.get("outNo"))).locator("input[type=radio]").first
    if not radio.is_checked():
        radio.check()
    modal.get_by_role("radio", name="需要", exact=True).check()
    qty_inputs = modal.locator("input.logistics-return-qty")
    # 未选质检时每行两个数量框(本次数量/合格数)；选需要质检后只保留本次数量
    wait_until(page, lambda: modal.locator("input.logistics-return-qty").count() == len(row.get("lines") or []), timeout_ms=5000)
    for idx, line in enumerate(row.get("lines") or []):
        qty = int(line.get("remainderQty") or 0)
        qty_inputs.nth(idx).fill(str(qty))
        qty_inputs.nth(idx).dispatch_event("input")
    page.wait_for_timeout(300)
    with page.expect_response(
        lambda r: "/wms/orderIn/logisticsReturn" in r.url and r.request.method == "POST",
        timeout=30000,
    ) as create_info:
        modal.get_by_role("button", name="创建入库单", exact=True).click()
    body = create_info.value.json()
    say(ctx, f"[logistics-return] 创建响应 code={body.get('code')} msg={body.get('msg')} data={body.get('data')}")
    check(str(body.get("code")) == "200", f"物流退包创建失败: {body}")
    in_no = (body.get("data") or {}).get("inNo")
    check(bool(in_no), f"创建响应缺少 inNo: {body}")
    page.wait_for_timeout(500)
    rows = db_select("wms", "select id, in_no, in_status, is_qc, qc_inspection_id, warehouse_id, in_type2 from wms_order_in where in_no=%s and del_flag='0'", (in_no,))
    check(bool(rows), f"未查到物流退包入库单 {in_no}")
    in_id, in_no, in_status, is_qc, qc_id, wh_id, in_type2 = rows[0]
    qc_rows = db_select("oms", "select id, qc_order_no, status, inspection_category from oms_qc_inspection where id=%s", (int(qc_id),)) if qc_id else []
    qc_no = qc_rows[0][1] if qc_rows else None
    say(ctx, f"[logistics-return] 创建成功 inNo={in_no} inStatus={in_status} isQc={is_qc} qcId={qc_id} qcNo={qc_no} wh={wh_id} type2={in_type2}")
    return {"in_id": str(in_id), "in_no": in_no, "qc_id": str(qc_id), "qc_no": qc_no, "tracking_no": tracking_no, "out_no": row.get("outNo")}


def case_logistics_return(ctx):
    return create_logistics_return_qc(ctx, str(ctx.vars["TRACKING_NO"]))


def confirm_cpjc(ctx, confirm_no: str, return_method: str | None = None, logistics_company: str | None = None, logistics_no: str | None = None):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    with page.expect_response(lambda r: "/wms/defectInOutConfirm/list" in r.url, timeout=30000):
        page.goto(f"{base}/wms/inbound/defectInOutConfirm", wait_until="domcontentloaded")
    page.locator("table.defect-in-out-table tbody tr").first.wait_for(state="visible", timeout=30000)
    expand = page.get_by_role("button", name="展开", exact=True).first
    if expand.count() and expand.is_visible():
        expand.click()
        page.wait_for_timeout(300)
    field = _field_by_label(page, "疵品进出ID").locator("textarea, input").first
    field.fill(confirm_no)
    with page.expect_response(lambda r: "/wms/defectInOutConfirm/list" in r.url, timeout=30000):
        page.locator(".query-btn-primary").first.click()
    row = page.locator("table.defect-in-out-table tbody tr").filter(has_text=confirm_no).first
    row.wait_for(state="visible", timeout=20000)
    with page.expect_response(lambda r: "/confirmDetail" in r.url, timeout=30000):
        row.locator("[data-testid='defect-in-out-confirm-btn']").first.click()
    dlg = page.locator("[data-testid='defect-in-out-confirm-dialog']:visible").last
    dlg.wait_for(state="visible", timeout=20000)
    wait_until(page, lambda: dlg.locator(".defect-in-out-confirm-table tbody tr").count() > 0, timeout_ms=15000)
    say(ctx, f"[cpjc] 打开确认弹窗 confirmNo={confirm_no}")
    return_block = dlg.locator(".defect-in-out-return-block")
    if return_block.count() > 0:
        check(bool(return_method), f"CPJC {confirm_no} 需要填写退回信息，但未提供 return_method")
        method_sel = return_block.locator("[data-testid='defect-in-out-return-method']").first
        method_sel.locator(".el-select__wrapper").click()
        page.wait_for_timeout(400)
        opt = page.locator(".el-select-dropdown__item:visible").filter(has_text=return_method).first
        opt.wait_for(state="visible", timeout=10000)
        opt.click()
        if logistics_company:
            return_block.locator("[data-testid='defect-in-out-return-logistics-company'] input, input[data-testid='defect-in-out-return-logistics-company']").first.fill(logistics_company)
        if logistics_no:
            return_block.locator("[data-testid='defect-in-out-return-logistics-no'] input, input[data-testid='defect-in-out-return-logistics-no']").first.fill(logistics_no)
        say(ctx, f"[cpjc] 已填退回信息 method={return_method} company={logistics_company} no={logistics_no}")
    with page.expect_response(
        lambda r: "/wms/defectInOutConfirm/" in r.url and r.url.split("?")[0].endswith("/confirm") and r.request.method == "POST",
        timeout=120000,
    ) as info:
        dlg.locator("[data-testid='defect-in-out-confirm-submit']").click()
    resp = info.value
    say(ctx, f"[cpjc] 确认请求 {resp.request.method} {resp.url} -> HTTP {resp.status}")
    try:
        body = resp.json()
    except Exception:
        body = {"raw": resp.text()[:1000]}
    say(ctx, f"[cpjc] 确认响应 status={resp.status} code={body.get('code')} msg={body.get('msg')} data={body.get('data')}")
    check(str(body.get("code")) == "200", f"CPJC 确认失败: {body}")
    page.wait_for_timeout(800)
    result_dlg = page.locator("section.standard-modal:visible").filter(has_text="疵品确认结果")
    if result_dlg.count() > 0:
        say(ctx, f"[cpjc] 疵品确认结果弹窗: {result_dlg.first.inner_text().strip()[:200]}")
        result_dlg.first.get_by_role("button", name="关闭", exact=True).last.click()
        result_dlg.first.wait_for(state="hidden", timeout=10000)
    else:
        try:
            wait_toast(page, "确认成功")
        except Exception:
            toast_text = page.locator(".el-message:visible").all_inner_texts()
            say(ctx, f"[cpjc] 未捕获确认成功 toast，当前提示={toast_text}")
    cpjc_id = db_select("wms", "select id, execute_status, dispute_order_id, dispute_process_id, transfer_demand_no, purchase_dispute_no from wms_defect_in_out_confirm where confirm_no=%s", (confirm_no,))
    check(bool(cpjc_id), f"未找到 CPJC {confirm_no}")
    say(ctx, f"[cpjc] 确认后 DB confirmNo={confirm_no} id={cpjc_id[0][0]} status={cpjc_id[0][1]} dispute_id={cpjc_id[0][2]} process_id={cpjc_id[0][3]} demand={cpjc_id[0][4]} dispute_no={cpjc_id[0][5]}")
    return {"confirm_no": confirm_no, "id": cpjc_id[0][0], "status": cpjc_id[0][1], "dispute_id": cpjc_id[0][2], "dispute_no": cpjc_id[0][5]}


def process_dispute_return_repair(ctx, dispute_no: str, return_address: str = "福建省厦门市测试返修地址1号", contact_name: str = "返修测试联系人", contact_phone: str = "13800000000"):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    with page.expect_response(lambda r: "/oms/purchaseDispute/list" in r.url, timeout=30000):
        page.goto(f"{base}/purchase/aftersaleDispute/oms", wait_until="domcontentloaded")
    page.locator("table.dispute-order-table tbody tr").first.wait_for(state="visible", timeout=30000)
    expand = page.get_by_role("button", name="展开", exact=True).first
    if expand.count() and expand.is_visible():
        expand.click()
        page.wait_for_timeout(300)
    qfield = _field_by_label(page, "采购争议单号").locator("input, textarea").first
    qfield.fill(dispute_no)
    with page.expect_response(lambda r: "/oms/purchaseDispute/list" in r.url, timeout=30000):
        page.locator(".dispute-order-query-panel .query-btn-primary").last.click()
    row = page.locator("table.dispute-order-table tbody tr").filter(has_text=dispute_no).first
    row.wait_for(state="visible", timeout=20000)
    with page.expect_response(lambda r: "/oms/purchaseDispute/" in r.url and "/process" not in r.url, timeout=30000):
        row.locator("[data-testid='dispute-order-btn-process']").click()
    modal = page.locator("section.standard-modal.dispute-process-modal:visible").last
    modal.wait_for(state="visible", timeout=20000)
    modal.locator(".el-loading-mask").wait_for(state="hidden", timeout=20000) if modal.locator(".el-loading-mask").count() else None
    page.wait_for_timeout(400)
    # 处理方式选择退货返修
    dispose_field = _field_by_label(modal, "处理方式")
    dispose_field.locator(".el-select__wrapper").first.click()
    page.wait_for_timeout(400)
    opt = page.locator(".el-select-dropdown__item:visible").filter(has_text="退货返修").first
    opt.wait_for(state="visible", timeout=10000)
    opt.click()
    page.wait_for_timeout(1200)
    # 等待退货地址预填（异步读取供应商档案）
    addr_field = _field_by_label(modal, "退货地址").locator("input").first
    contact_field = _field_by_label(modal, "联系人").locator("input").first
    phone_field = _field_by_label(modal, "联系电话").locator("input").first
    wait_until(page, lambda: bool(addr_field.input_value().strip()), timeout_ms=5000) if False else None
    page.wait_for_timeout(1000)
    if not addr_field.input_value().strip():
        addr_field.fill(return_address)
    if not contact_field.input_value().strip():
        contact_field.fill(contact_name)
    if not phone_field.input_value().strip():
        phone_field.fill(contact_phone)
    say(ctx, f"[dispute] 退货地址={addr_field.input_value()} 联系人={contact_field.input_value()} 电话={phone_field.input_value()}")
    # 确认商品明细已选中
    goods_rows = modal.locator(".dispute-process-table tbody tr")
    wait_until(page, lambda: goods_rows.count() > 0, timeout_ms=10000)
    selected_count = modal.locator(".dispute-process-table tbody tr .el-checkbox.is-checked").count()
    if selected_count == 0:
        modal.locator(".dispute-process-table thead .el-checkbox").first.click()
        page.wait_for_timeout(300)
        selected_count = modal.locator(".dispute-process-table tbody tr .el-checkbox.is-checked").count()
    check(selected_count > 0, "商品处置明细未选中")
    say(ctx, f"[dispute] 已选商品行数={selected_count}")
    with page.expect_response(
        lambda r: "/oms/purchaseDispute/" in r.url and r.url.split("?")[0].endswith("/process") and r.request.method == "POST",
        timeout=30000,
    ) as proc_info:
        modal.locator(".standard-modal-footer .query-btn-primary").last.click()
    proc_body = proc_info.value.json()
    say(ctx, f"[dispute] 处理响应 code={proc_body.get('code')} msg={proc_body.get('msg')} data={proc_body.get('data')}")
    check(str(proc_body.get("code")) == "200", f"采购争议处理失败: {proc_body}")
    wait_toast(page, "处理成功")
    modal.wait_for(state="hidden", timeout=15000)
    handle_ids = (proc_body.get("data") or {}).get("handleIds") or []
    check(bool(handle_ids), f"处理响应缺少 handleIds: {proc_body}")
    rows = db_select("oms", "select id, handle_no, dispose_method, processed_qty_total, bind_repair_qty, transfer_no, transfer_demand_no, transfer_out_no, transfer_in_no, defect_confirm_no from oms_purchase_dispute_handle where id=%s", (int(handle_ids[0]),))
    cols = db_select("oms", "select string_agg(column_name, ', ' order by ordinal_position) from information_schema.columns where table_name='oms_purchase_dispute_handle'")
    say(ctx, f"[dispute] 处理单 handleId={handle_ids[0]} row={rows[0] if rows else None}")
    return {"dispute_no": dispute_no, "handle_id": str(handle_ids[0]), "handle_row": rows[0] if rows else None, "handle_columns": cols[0][0] if cols else ""}


def bind_repair(ctx, dispute_no: str, in_warehouse_name: str):
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    with page.expect_response(lambda r: "/oms/purchaseDispute/list" in r.url, timeout=30000):
        page.goto(f"{base}/purchase/aftersaleDispute/oms", wait_until="domcontentloaded")
    page.locator("table.dispute-order-table tbody tr").first.wait_for(state="visible", timeout=30000)
    expand = page.get_by_role("button", name="展开", exact=True).first
    if expand.count() and expand.is_visible():
        expand.click()
        page.wait_for_timeout(300)
    _field_by_label(page, "采购争议单号").locator("input, textarea").first.fill(dispute_no)
    with page.expect_response(lambda r: "/oms/purchaseDispute/list" in r.url, timeout=30000):
        page.locator(".dispute-order-query-panel .query-btn-primary").last.click()
    row = page.locator("table.dispute-order-table tbody tr").filter(has_text=dispute_no).first
    row.wait_for(state="visible", timeout=20000)
    with page.expect_response(lambda r: "/logs" in r.url and "/oms/purchaseDispute/" in r.url, timeout=30000):
        row.locator("[data-testid='dispute-order-btn-log']").click()
    modal = page.locator("section.standard-modal.dispute-log-modal:visible").last
    modal.wait_for(state="visible", timeout=20000)
    wait_until(page, lambda: modal.locator(".dispute-log-table tbody tr").count() > 0, timeout_ms=15000)
    log_row = modal.locator(".dispute-log-table tbody tr").filter(has_text="退货返修").first
    if log_row.count() == 0:
        log_row = modal.locator(".dispute-log-table tbody tr").first
    bind_btn = log_row.get_by_role("button", name="绑定返修", exact=True).first
    bind_btn.wait_for(state="visible", timeout=10000)
    wait_until(page, lambda: bind_btn.is_enabled(), timeout_ms=5000)
    with page.expect_response(lambda r: "/oms/purchaseDispute/handle/" in r.url and "/bindRepair" not in r.url, timeout=30000):
        bind_btn.click()
    sel = modal.locator(".bind-repair-wh-select").first
    sel.wait_for(state="visible", timeout=20000)
    page.get_by_text("操作返修调拨", exact=True).wait_for(state="visible", timeout=15000)
    wait_until(page, lambda: modal.locator(".dispute-log-table tbody tr").count() > 0, timeout_ms=15000)
    current = sel.inner_text().strip()
    say(ctx, f"[bind-repair] 当前调入仓显示={current} 目标={in_warehouse_name}")
    if in_warehouse_name not in current:
        sel.locator(".el-select__wrapper").click()
        page.wait_for_timeout(300)
        input_el = sel.locator("input").first
        try:
            input_el.fill(in_warehouse_name)
        except Exception:
            page.keyboard.type(in_warehouse_name)
        page.wait_for_timeout(500)
        opt = page.locator(".el-select-dropdown__item:visible").filter(has_text=in_warehouse_name).first
        opt.wait_for(state="visible", timeout=10000)
        opt_text = opt.inner_text().strip()
        opt.click()
        say(ctx, f"[bind-repair] 已选调入仓={opt_text}")
    page.wait_for_timeout(400)
    checked = modal.locator(".dispute-log-table tbody tr .el-checkbox.is-checked").count()
    if checked == 0:
        modal.locator(".dispute-log-table thead .el-checkbox").first.click()
        page.wait_for_timeout(300)
        checked = modal.locator(".dispute-log-table tbody tr .el-checkbox.is-checked").count()
    check(checked > 0, "绑定返修商品未勾选")
    with page.expect_response(
        lambda r: "/oms/purchaseDispute/handle/" in r.url and r.url.split("?")[0].endswith("/bindRepair") and r.request.method == "POST",
        timeout=30000,
    ) as bind_info:
        modal.locator(".standard-modal-footer .query-btn-primary").last.click()
    body = bind_info.value.json()
    say(ctx, f"[bind-repair] 提交响应 code={body.get('code')} msg={body.get('msg')} data={body.get('data')}")
    check(str(body.get("code")) == "200", f"绑定返修失败: {body}")
    wait_toast(page, "绑定返修成功")
    page.wait_for_timeout(500)
    return {"dispute_no": dispute_no, "in_warehouse_name": in_warehouse_name, "bind_response": body.get("data")}


def case_bind_repair(ctx):
    return bind_repair(ctx, str(ctx.vars["DISPUTE_NO"]), str(ctx.vars["IN_WAREHOUSE"]))


def case_process_dispute(ctx):
    return process_dispute_return_repair(ctx, str(ctx.vars["DISPUTE_NO"]))


def case_cpjc_confirm(ctx):
    return confirm_cpjc(
        ctx,
        str(ctx.vars["CPJC_NO"]),
        return_method=str(ctx.vars.get("RETURN_METHOD") or "") or None,
        logistics_company=str(ctx.vars.get("LOGISTICS_COMPANY") or "") or None,
        logistics_no=str(ctx.vars.get("LOGISTICS_NO") or "") or None,
    )


def case_qc_advance(ctx):
    return advance_other_inbound_qc(ctx, str(ctx.vars["QC_ID"]), str(ctx.vars["QC_NO"]))


def run_case(ctx):
    case = str(ctx.vars["case"]).upper()
    say(ctx, f"=== 开始 {case} ===")
    if case == "T1":
        result = case_t1(ctx)
    elif case == "T2":
        result = case_t2(ctx)
    elif case == "T3":
        result = case_t3(ctx)
    elif case == "T4":
        result = case_t4(ctx)
    elif case == "T7":
        result = case_t7(ctx)
    elif case == "T8":
        result = case_t8(ctx)
    elif case == "T9":
        result = case_t9(ctx)
    elif case == "T6":
        result = case_t6(ctx)
    elif case == "RETURN_NEW":
        result = case_return_new(ctx)
    elif case == "RETRY_RETURN":
        result = case_retry_return(ctx)
    elif case == "QC_ADVANCE":
        result = case_qc_advance(ctx)
    elif case == "CPJC_CONFIRM":
        result = case_cpjc_confirm(ctx)
    elif case == "LOGISTICS_RETURN":
        result = case_logistics_return(ctx)
    elif case == "PROCESS_DISPUTE":
        result = case_process_dispute(ctx)
    elif case == "BIND_REPAIR":
        result = case_bind_repair(ctx)
    elif case == "PICKFLOW":
        result = advance_picking_to_send(ctx, str(ctx.vars["OUT_NO"]))
    elif case == "SIGNONLY":
        out_no = str(ctx.vars["OUT_NO"])
        sign_transfer_package(ctx, out_no)
        in_no = _verify_inbound(ctx, out_no, 565)
        result = {"out_no": out_no, "in_no": in_no}
    elif case == "SHIPONLY":
        page = ctx.page
        out_no = str(ctx.vars["OUT_NO"])
        _wait_send_out_row(ctx, out_no)
        resp = do_direct_ship(ctx, out_no)
        _verify_out(ctx, out_no, "SEND", str(ctx.vars["WAYBILL"]) if ctx.vars.get("WAYBILL") else None)
        result = {"out_no": out_no, "ship_response": resp, "db": query_out(ctx, out_no)[0]}
    elif case == "SHIPSAME":
        page = ctx.page
        out_no = str(ctx.vars["OUT_NO"])
        open_transfer_outbound_wait_send(ctx)
        row = filter_plan_by_out_no(page, out_no)
        page.locator("[data-testid='fill-transfer-logistics-btn']").wait_for(state="visible", timeout=15000)
        resp = do_direct_ship(ctx, out_no)
        result = {"out_no": out_no, "ship_response": resp, "db": query_out(ctx, out_no)[0]}
        say(ctx, f"SHIPSAME DB={result['db']}")
    else:
        raise AssertionError(f"未实现用例 {case}")
    say(ctx, json.dumps(result, ensure_ascii=False, default=str))
    return result
