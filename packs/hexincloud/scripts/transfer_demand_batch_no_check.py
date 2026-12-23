"""调拨需求单列表批量单号查询复测：检查 POST 列表请求、调拨需求单号与调拨损失出库单号查询。"""

from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DEMAND_API = "/wms/transferDemand/list"
LOSS_API = "/wms/transferLoss/list"
CN_COMMA_MSG = "多个单号请用英文逗号、空格或换行分隔"
MAX_MSG = "最多支持 200 个单号"


def _say(ctx, text: str) -> None:
    logger = getattr(ctx, "logger", None)
    if logger is not None:
        logger.info(text)
    print(text, flush=True)


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _is_main_request(req, api: str) -> bool:
    if req.method != "POST" or api not in req.url:
        return False
    parsed = urlparse(req.url)
    query = parse_qs(parsed.query)
    return query.get("pageSize", [""])[0] == "20"


def _capture_post(page, api: str, action, timeout=30000):
    with page.expect_response(lambda r: _is_main_request(r.request, api), timeout=timeout) as info:
        action()
    return info.value


def _request_summary(resp):
    req = resp.request
    parsed = urlparse(req.url)
    query = parse_qs(parsed.query)
    body = {}
    if req.post_data:
        try:
            body = json.loads(req.post_data)
        except Exception:
            body = {"_raw": req.post_data}
    return {
        "method": req.method,
        "path": parsed.path,
        "query": {k: v[0] for k, v in query.items()},
        "body": body,
    }


def _fill_field(page, field_key: str, value: str):
    box = page.locator(f"[data-query-field-key='{field_key}'] textarea")
    count = box.count()
    _check(count == 1, f"{field_key} 筛选输入框应唯一，实际 {count} 个")
    box.fill(value)


def _click_query(page):
    btn = page.locator(".query-btn-primary")
    _check(btn.count() >= 1, "未找到查询按钮")
    btn.last.click()


def _query_and_capture(page, api: str, field_key: str, value: str):
    _fill_field(page, field_key, value)
    resp = _capture_post(page, api, lambda: _click_query(page))
    return resp, _request_summary(resp), resp.json()


def _clear_create_time_range(page):
    picker = page.locator("[data-query-field-key='createTimeRange'] .standard-date-picker").first
    _check(picker.count() == 1, "未找到创建时间筛选控件")
    picker.hover()
    close = picker.locator(".el-range__close-icon").first
    _check(close.count() == 1, "未找到创建时间清空按钮")
    close.click()


def _pick_two(rows, row_field: str):
    values = []
    for row in rows:
        value = row.get(row_field)
        if isinstance(value, str):
            value = value.strip()
            if value and value not in values:
                values.append(value)
        if len(values) >= 2:
            break
    return values


def _assert_initial(page, resp, api: str, label: str):
    summary = _request_summary(resp)
    body = resp.json()
    _check(resp.status == 200, f"{label}首屏列表响应状态异常：{resp.status}")
    _check(summary["method"] == "POST", f"{label}列表接口应为 POST，实际 {summary['method']}")
    _check(summary["query"].get("pageNum") == "1", f"{label} pageNum 应在 query 串：{summary['query']}")
    _check(summary["query"].get("pageSize") == "20", f"{label} pageSize 应在 query 串：{summary['query']}")
    for key in ("demandNoKeyword", "demandNoKeywords", "outNoKeyword", "outNoKeywords"):
        _check(key not in summary["body"], f"{label}初始查询 body 不应出现 {key}：{summary['body']}")
    rows = body.get("rows") or []
    _check(len(rows) > 0, f"{label}首屏无数据")
    return summary, body, rows


def _assert_chip(page, text: str):
    chip = page.locator(".query-chip", has_text=text)
    chip.first.wait_for(state="visible", timeout=5000)


def _assert_cn_comma_blocked(page, ctx, api: str, field_key: str, raw: str, label: str):
    count = {"requests": 0}

    def count_request(req):
        if _is_main_request(req, api):
            count["requests"] += 1

    page.on("request", count_request)
    try:
        _fill_field(page, field_key, raw)
        _click_query(page)
        msg = page.locator(".el-message", has_text=CN_COMMA_MSG)
        msg.first.wait_for(state="visible", timeout=5000)
        page.wait_for_timeout(800)
    finally:
        page.remove_listener("request", count_request)
    msg_text = msg.first.inner_text().strip()
    _check(CN_COMMA_MSG in msg_text, f"{label}中文逗号提示不符合预期：{msg_text}")
    _check(count["requests"] == 0, f"{label}中文逗号拦截时仍发出了 {count['requests']} 次列表请求")
    _say(ctx, f"{label}中文逗号拦截通过：{msg_text}")
    _fill_field(page, field_key, "")


def _assert_max_blocked(page, ctx, api: str, field_key: str, label: str):
    too_many = ",".join(f"DM{i:03d}" for i in range(201))
    count = {"requests": 0}

    def count_request(req):
        if _is_main_request(req, api):
            count["requests"] += 1

    page.on("request", count_request)
    try:
        _fill_field(page, field_key, too_many)
        _click_query(page)
        msg = page.locator(".el-message", has_text=MAX_MSG)
        msg.first.wait_for(state="visible", timeout=5000)
        page.wait_for_timeout(800)
    finally:
        page.remove_listener("request", count_request)
    msg_text = msg.first.inner_text().strip()
    _check(MAX_MSG in msg_text, f"{label}超限提示不符合预期：{msg_text}")
    _check(count["requests"] == 0, f"{label}超限拦截时仍发出了 {count['requests']} 次列表请求")
    _say(ctx, f"{label}超 200 拦截通过：{msg_text}")
    _fill_field(page, field_key, "")


def _test_field(page, ctx, api: str, field: dict, values: list[str], table_selector: str, include_max: bool = False):
    dom_key = field["dom"]
    raw_key = field["raw"]
    list_key = field["list"]
    label = field["label"]
    row_field = field["row"]
    a, b = values
    cases = []

    # 单值：沿用原字段模糊查询
    resp, summary, body = _query_and_capture(page, api, dom_key, a)
    _check(resp.status == 200, f"{label}单值查询状态异常：{resp.status}")
    _check(summary["method"] == "POST", f"{label}单值查询应为 POST")
    _check(summary["body"].get(raw_key) == a, f"{label}单值应写入 {raw_key}={a}：{summary['body']}")
    _check(list_key not in summary["body"], f"{label}单值时不应传 {list_key}：{summary['body']}")
    single_rows = body.get("rows") or []
    _check(len(single_rows) >= 1, f"{label}单值查询无结果：{a}")
    _check(any(a in str(r.get(row_field) or "") for r in single_rows), f"{label}单值结果未包含 {a}")
    _assert_chip(page, f"{label}：{a}")
    _say(ctx, f"{label}单值查询通过：{a} 命中 {len(single_rows)} 行")
    cases.append({
        "name": f"{label}单值查询",
        "pass": True,
        "input": a,
        "body": summary["body"],
        "rows": len(single_rows),
    })

    # 多值：英文逗号、空格、换行组合输入；去重保序后走 *Keywords 精确 IN
    raw_input = f" {a} , {b}\n{a}  {b} "
    resp, summary, body = _query_and_capture(page, api, dom_key, raw_input)
    _check(resp.status == 200, f"{label}多值查询状态异常：{resp.status}")
    _check(summary["method"] == "POST", f"{label}多值查询应为 POST")
    _check(raw_key not in summary["body"], f"{label}多值时不应传单值字段 {raw_key}：{summary['body']}")
    _check(summary["body"].get(list_key) == [a, b], f"{label}多值解析结果应为 [{a}, {b}]：{summary['body']}")
    multi_rows = body.get("rows") or []
    returned = {str(r.get(row_field) or "").strip() for r in multi_rows}
    _check(a in returned and b in returned, f"{label}多值结果未同时命中 {a}、{b}：{returned}")
    _check(returned <= {a, b}, f"{label}多值结果含集合外单号：{returned}")
    _assert_chip(page, f"{label}（多）：2 个")
    table_text = page.locator(table_selector).locator("tbody").inner_text()
    _check(a in table_text and b in table_text, f"{label}多值查询后列表未展示 {a}、{b}")
    _say(ctx, f"{label}多值查询通过：输入={raw_input!r} -> body={list_key}={summary['body'][list_key]}，命中 {len(multi_rows)} 行，Chip=（多）：2 个")
    cases.append({
        "name": f"{label}多值批量精确查询",
        "pass": True,
        "input": raw_input,
        "body": summary["body"],
        "rows": len(multi_rows),
        "returned": sorted(returned),
    })

    # 中文逗号拦截
    _assert_cn_comma_blocked(page, ctx, api, dom_key, f"{a}，{b}", label)
    cases.append({"name": f"{label}中文逗号拦截", "pass": True, "input": f"{a}，{b}"})

    if include_max:
        _assert_max_blocked(page, ctx, api, dom_key, label)
        cases.append({"name": f"{label}超 200 拦截", "pass": True})

    _fill_field(page, dom_key, "")
    return cases


def verify_all(ctx):
    page = ctx.page
    results = {"url": page.url, "cases": []}

    # 1. 首屏：POST、分页在 query 串、筛选条件在 JSON body
    initial_resp = _capture_post(page, DEMAND_API, lambda: page.reload(wait_until="domcontentloaded"), timeout=60000)
    initial_summary, initial_body, rows = _assert_initial(page, initial_resp, DEMAND_API, "调拨需求单列表")
    _say(ctx, f"调拨需求单首屏 POST 校验通过：url={initial_resp.url} query={initial_summary['query']} body={json.dumps(initial_summary['body'], ensure_ascii=False)} total={initial_body.get('total')}")
    results["cases"].append({
        "name": "调拨需求单首屏列表请求",
        "pass": True,
        "method": initial_summary["method"],
        "query": initial_summary["query"],
        "body": initial_summary["body"],
        "status": initial_resp.status,
        "total": initial_body.get("total"),
    })

    # 默认近 30 天；数据不足或不足一页时清空创建时间，保证多单号样本与翻页可测
    if len(rows) < 2 or _pick_two(rows, "demandNo").__len__() < 2 or int(initial_body.get("total") or 0) <= 20:
        _clear_create_time_range(page)
        resp = _capture_post(page, DEMAND_API, lambda: _click_query(page))
        summary, body, rows = _assert_initial(page, resp, DEMAND_API, "清空创建时间后调拨需求单列表")
        _check(resp.status == 200, "清空创建时间后查询状态异常")
        _say(ctx, f"清空创建时间后查询通过：total={body.get('total')} rows={len(rows)}")
        results["cases"].append({
            "name": "调拨需求单清空创建时间后 POST 查询",
            "pass": True,
            "method": summary["method"],
            "query": summary["query"],
            "body": summary["body"],
            "total": body.get("total"),
        })
        initial_body = body

    demand_values = _pick_two(rows, "demandNo")
    _check(len(demand_values) >= 2, f"调拨需求单列表有效调拨需求单号不足 2 个：{demand_values}")

    demand_field = {
        "dom": "demandNoKeyword",
        "raw": "demandNoKeyword",
        "list": "demandNoKeywords",
        "label": "调拨需求单号",
        "row": "demandNo",
    }
    results["cases"].extend(
        _test_field(page, ctx, DEMAND_API, demand_field, demand_values, "[data-testid='transfer-demand-table']", include_max=True)
    )

    # 2. 调拨损失页签：POST、出库单号与调拨需求单号
    loss_tab = page.locator("[role='tab'][data-tab-key='TRANSFER_LOSS']")
    _check(loss_tab.count() == 1, "未找到调拨损失页签")
    loss_resp = _capture_post(page, LOSS_API, lambda: loss_tab.click())
    loss_summary, loss_body, loss_rows = _assert_initial(page, loss_resp, LOSS_API, "调拨损失列表")
    _say(ctx, f"调拨损失首屏 POST 校验通过：url={loss_resp.url} query={loss_summary['query']} body={json.dumps(loss_summary['body'], ensure_ascii=False)} total={loss_body.get('total')}")
    results["cases"].append({
        "name": "调拨损失首屏列表请求",
        "pass": True,
        "method": loss_summary["method"],
        "query": loss_summary["query"],
        "body": loss_summary["body"],
        "status": loss_resp.status,
        "total": loss_body.get("total"),
    })

    out_values = _pick_two(loss_rows, "outNo")
    loss_demand_values = _pick_two(loss_rows, "demandNo")
    if len(out_values) < 2 or len(loss_demand_values) < 2:
        picker = page.locator("[data-query-field-key='createTimeRange'] .standard-date-picker").first
        picker.hover()
        close = picker.locator(".el-range__close-icon").first
        if close.count() == 1 and close.is_visible():
            close.click()
            loss_resp = _capture_post(page, LOSS_API, lambda: _click_query(page))
            loss_summary, loss_body, loss_rows = _assert_initial(page, loss_resp, LOSS_API, "清空创建时间后调拨损失列表")
            _say(ctx, f"清空创建时间后调拨损失查询通过：total={loss_body.get('total')} rows={len(loss_rows)}")
            out_values = _pick_two(loss_rows, "outNo")
            loss_demand_values = _pick_two(loss_rows, "demandNo")

    _check(len(out_values) >= 2, f"调拨损失列表有效出库单号不足 2 个：{out_values}")
    _check(len(loss_demand_values) >= 2, f"调拨损失列表有效调拨需求单号不足 2 个：{loss_demand_values}")

    out_field = {
        "dom": "lossOutNoKeyword",
        "raw": "outNoKeyword",
        "list": "outNoKeywords",
        "label": "出库单号",
        "row": "outNo",
    }
    results["cases"].extend(
        _test_field(page, ctx, LOSS_API, out_field, out_values, "[data-testid='transfer-loss-table']")
    )

    loss_demand_field = {
        "dom": "demandNoKeyword",
        "raw": "demandNoKeyword",
        "list": "demandNoKeywords",
        "label": "调拨需求单号",
        "row": "demandNo",
    }
    results["cases"].extend(
        _test_field(page, ctx, LOSS_API, loss_demand_field, loss_demand_values, "[data-testid='transfer-loss-table']")
    )

    # 3. 回到调拨需求页签，验证翻页仍为 POST 且分页参数走 query 串
    all_tab = page.locator("[role='tab'][data-tab-key='ALL']")
    _check(all_tab.count() == 1, "未找到全部页签")
    _capture_post(page, DEMAND_API, lambda: all_tab.click())
    _fill_field(page, "demandNoKeyword", "")
    # 清空后点击查询获取总数与下一页
    refresh_resp = _capture_post(page, DEMAND_API, lambda: _click_query(page))
    refresh_summary = _request_summary(refresh_resp)
    refresh_body = refresh_resp.json()
    _check(refresh_summary["method"] == "POST", "清空筛选后查询应为 POST")
    total = refresh_body.get("total")
    next_btn = page.locator("button.page-btn[aria-label='下一页']")
    _check(next_btn.count() == 1, "未找到下一页按钮")
    if total is not None and int(total) > 20:
        _check(next_btn.is_enabled(), "有下一页数据但下一页按钮不可用")
        next_resp = _capture_post(page, DEMAND_API, lambda: next_btn.click())
        next_summary = _request_summary(next_resp)
        next_body = next_resp.json()
        _check(next_resp.status == 200, f"翻页响应状态异常：{next_resp.status}")
        _check(next_summary["method"] == "POST", f"翻页请求应为 POST，实际 {next_summary['method']}")
        _check(next_summary["query"].get("pageNum") == "2", f"翻页 pageNum 应为 2：{next_summary['query']}")
        _check(next_summary["query"].get("pageSize") == "20", f"翻页 pageSize 应为 20：{next_summary['query']}")
        _check(next_body.get("total") == total, f"翻页后 total 不一致：{next_body.get('total')} != {total}")
        _say(ctx, f"调拨需求单翻页 POST 校验通过：url={next_resp.url} body={json.dumps(next_summary['body'], ensure_ascii=False)}")
        results["cases"].append({
            "name": "调拨需求单翻页 POST 与分页参数",
            "pass": True,
            "query": next_summary["query"],
            "body": next_summary["body"],
            "status": next_resp.status,
            "total": next_body.get("total"),
        })
    else:
        _say(ctx, f"当前 total={total} 不足 21 条，跳过翻页按钮校验")

    out = Path(ctx.workspace_dir) / "browser" / "probes" / "transfer-demand-batch-no-result.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    _say(ctx, f"全部复测通过，证据：{out}")
    return {"result_file": str(out)}


def probe(ctx):
    page = ctx.page
    _say(ctx, f"当前 URL：{page.url}")
    resp = _capture_post(page, DEMAND_API, lambda: page.reload(wait_until="domcontentloaded"), timeout=60000)
    body = resp.json()
    rows = body.get("rows") or []
    _say(ctx, f"method={resp.request.method} url={resp.request.url}")
    _say(ctx, f"post_data={resp.request.post_data}")
    _say(ctx, f"total={body.get('total')} rows={len(rows)}")
    return {"total": body.get("total")}
