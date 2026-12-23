"""T-17707 页面实操辅助：加工装箱完成/清空在海外仓单据上的拦截。"""

MSG = "ERP系统禁止海外仓作业"


def _open_packing_tab(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOutbound")
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)
    with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
        ctx.watch.click(page.locator("button.platform-status-tab").filter(has_text="核单装箱").first)


def _run(ctx, item_text, api_suffix):
    page = ctx.page
    out_no = ctx.vars["out_no"]
    _open_packing_tab(ctx)
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    checkbox = row.locator("input.standard-checkbox").first
    if not checkbox.is_checked():
        checkbox.check()
    ctx.watch.click(page.get_by_role("button", name="核单装箱 ▾", exact=True).first)
    item = page.locator(".el-dropdown-menu:visible").get_by_text(item_text, exact=False).last

    seen = {}

    def _on_response(response):
        if api_suffix in response.url:
            seen["response"] = response

    page.on("response", _on_response)
    try:
        ctx.watch.click(item)
        confirm = page.locator(".el-message-box:visible")
        try:
            confirm.wait_for(state="visible", timeout=5000)
            ctx.watch.click(page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary"))
        except Exception:
            pass
        deadline = __import__("time").monotonic() + 60
        while "response" not in seen and __import__("time").monotonic() < deadline:
            page.wait_for_timeout(100)
    finally:
        page.remove_listener("response", _on_response)

    assert "response" in seen, f"{item_text} 未返回接口响应"
    payload = seen["response"].json()
    assert payload.get("code") in (0, 200), f"{item_text} 接口失败：{payload}"
    failures = (payload.get("data") or {}).get("failures") or []
    reasons = [str(item.get("reason") or "") for item in failures]
    assert any(MSG in reason for reason in reasons), f"{item_text} 未被海外仓拦截：{payload}"
    return {"reasons": reasons}


def complete_packing_guard(ctx):
    return _run(ctx, "一键装箱完成", "/processingOutbound/completePacking")


def clear_packing_guard(ctx):
    return _run(ctx, "清空装箱数据", "/processingOutbound/clearPacking")


def _open_group_box_tab(ctx, box_no):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/outbound/outboundB2c")
    page.locator(".picking-plan-status-tabs").wait_for(state="visible", timeout=30000)
    with page.expect_response(lambda r: "/firstLegGroupPack/box/list" in r.url, timeout=30000):
        ctx.watch.click(page.locator(".picking-plan-status-tabs .delivery-status-tab").filter(has_text="待组包").first)
    row = page.locator("table tbody tr").filter(has_text=box_no).first
    row.wait_for(state="visible", timeout=20000)
    checkbox = row.locator("input.standard-checkbox").first
    if not checkbox.is_checked():
        checkbox.check()
    return row


def group_guard(ctx):
    """待组包页签：勾选海外仓箱子 → 组包弹窗 → 确认组包被拦截。"""
    page = ctx.page
    box_no = ctx.vars["box_no"]
    _open_group_box_tab(ctx, box_no)
    ctx.watch.click(page.locator("[data-testid=first-leg-group-btn]"))
    dialog = page.locator("[data-testid=first-leg-group-dialog]")
    dialog.wait_for(state="visible", timeout=15000)
    ctx.watch.click(page.locator("[data-testid=first-leg-group-logistics-select]"))
    option = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").first
    option.wait_for(state="visible", timeout=15000)
    ctx.watch.click(option)
    ctx.watch.fill(page.locator("[data-testid=first-leg-group-tracking-input] input, input[data-testid=first-leg-group-tracking-input]").first, "T17707TEST")
    seen = {}

    def _on_response(response):
        if "/firstLegGroupPack/group" in response.url and "/groupOrder" not in response.url:
            seen["response"] = response

    page.on("response", _on_response)
    try:
        ctx.watch.click(page.locator("[data-testid=first-leg-group-submit]"))
        deadline = __import__("time").monotonic() + 30
        while "response" not in seen and __import__("time").monotonic() < deadline:
            page.wait_for_timeout(100)
    finally:
        page.remove_listener("response", _on_response)
    assert "response" in seen, "组包未返回接口响应"
    payload = seen["response"].json()
    assert payload.get("code") not in (0, 200) and MSG in str(payload.get("msg")), f"组包未被拦截：{payload}"
    return {"msg": payload.get("msg")}


def prepare_transfer_filter(ctx):
    page = ctx.page
    field = page.locator(".filter-field[data-query-field-key='transferTime']")
    try:
        field.wait_for(state="visible", timeout=1500)
    except Exception:
        expand = page.get_by_role("button", name="展开", exact=True)
        if expand.count() == 0:
            expand = page.get_by_text("展开", exact=True)
        ctx.watch.click(expand.last)
        field.wait_for(state="visible", timeout=15000)
    field.hover()
    close_icon = field.locator(".el-range__close-icon")
    if close_icon.count() > 0 and close_icon.first.is_visible():
        ctx.watch.click(close_icon.first)


def check_row_checkbox(ctx):
    out_no = ctx.vars.get("check_no") or ctx.vars.get("out_no")
    page = ctx.page
    row = page.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=15000)
    checkbox = row.locator("input.standard-checkbox").first
    if checkbox.is_checked():
        return
    checkbox.evaluate("el => el.click()")
    page.wait_for_function("el => el.checked", arg=checkbox.element_handle(), timeout=5000)


def select_waybill_id_type_order_no(ctx):
    page = ctx.page
    select = page.locator(".waybill-query-panel .dimension-select").first
    ctx.watch.click(select)
    option = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(has_text="物流订单号").first
    option.wait_for(state="visible", timeout=15000)
    ctx.watch.click(option)
    page.locator(".waybill-query-panel .dimension-select").first.wait_for(state="visible", timeout=5000)
    return {"selected": "物流订单号"}


def api_guard(ctx):
    """用当前页面登录态调用原接口，断言被海外仓拦截。"""
    page = ctx.page
    token = page.evaluate("localStorage.getItem('Admin-Token')")
    assert token, "页面登录态不存在"
    path = ctx.vars["api_path"]
    method = ctx.vars.get("api_method") or "POST"
    body = ctx.vars.get("api_body") or "{}"
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    url = path if path.startswith("http") else base + "/" + path.lstrip("/")
    client_id = None
    seen = {}

    def _capture_client(request):
        value = request.headers.get("clientid")
        if value:
            seen["clientid"] = value

    page.on("request", _capture_client)
    try:
        page.reload(wait_until="domcontentloaded")
        deadline = __import__("time").monotonic() + 15
        while "clientid" not in seen and __import__("time").monotonic() < deadline:
            page.wait_for_timeout(100)
    finally:
        page.remove_listener("request", _capture_client)
    client_id = seen.get("clientid")
    assert client_id, "未能从页面请求中取得客户端ID"
    headers = {
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json;charset=utf-8",
        "Content-Language": "zh_CN",
        "clientid": client_id,
    }
    extra = ctx.vars.get("api_headers")
    if extra and extra != "{}":
        headers.update(__import__("json").loads(extra))
    resp = page.request.fetch(
        url,
        method=method,
        headers=headers,
        data=None if method == "GET" else body,
    )
    try:
        payload = resp.json()
    except Exception:
        payload = {"text": resp.text()[:120]}
    msg = str((payload or {}).get("msg") or "")
    diag = f"url={resp.url} status={resp.status} ct={resp.headers.get('content-type')}"
    data_expect = ctx.vars.get("api_expect_data") or ""
    if data_expect:
        data = (payload or {}).get("data") if isinstance(payload, dict) else None
        is_empty = data is None or data == "" or data == [] or data == {}
        if data_expect == "empty":
            assert is_empty, f"期望 data 为空：{diag} {payload}"
        elif data_expect == "not_empty":
            assert not is_empty, f"期望 data 非空：{diag} {payload}"
    if ctx.vars.get("api_expect") == "allowed":
        assert MSG not in msg, f"国内仓被海外仓拦截：{payload}"
        expected = ctx.vars.get("api_expect_msg") or ""
        if expected:
            assert expected in msg, f"返回不符合预期：{diag} {payload}"
    else:
        assert MSG in msg, f"接口未被海外仓拦截：{diag} {payload}"
    return {"status": resp.status, "msg": msg}


def reject_box_guard(ctx):
    """待组包页签：勾选海外仓箱子 → 驳回箱被拦截。"""
    page = ctx.page
    box_no = ctx.vars["box_no"]
    _open_group_box_tab(ctx, box_no)
    seen = {}

    def _on_response(response):
        if "/firstLegGroupPack/rejectBox" in response.url:
            seen["response"] = response

    page.on("response", _on_response)
    try:
        ctx.watch.click(page.locator("[data-testid=first-leg-reject-box-btn]"))
        confirm = page.locator(".el-message-box:visible")
        confirm.wait_for(state="visible", timeout=10000)
        ctx.watch.click(page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary"))
        deadline = __import__("time").monotonic() + 30
        while "response" not in seen and __import__("time").monotonic() < deadline:
            page.wait_for_timeout(100)
    finally:
        page.remove_listener("response", _on_response)
    assert "response" in seen, "驳回箱未返回接口响应"
    payload = seen["response"].json()
    assert payload.get("code") not in (0, 200) and MSG in str(payload.get("msg")), f"驳回箱未被拦截：{payload}"
    return {"msg": payload.get("msg")}
