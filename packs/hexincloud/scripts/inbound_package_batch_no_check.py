"""入库包裹列表批量查询复测：检查 POST 列表请求、单值/多值查询与中文逗号校验。"""

from __future__ import annotations

import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

API_PATH = "/wms/transferPackageReceive/list"

FIELDS = [
    {"raw": "outNo", "list": "outNos", "label": "出库单号"},
    {"raw": "demandNo", "list": "demandNos", "label": "调拨需求单号"},
    {"raw": "trackingNo", "list": "trackingNos", "label": "物流单号"},
]

CN_COMMA_MSG = "多个单号请用英文逗号、空格或换行分隔"


def _say(ctx, text: str) -> None:
    logger = getattr(ctx, "logger", None)
    if logger is not None:
        logger.info(text)
    print(text, flush=True)


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _capture_post(page, action, timeout=30000):
    with page.expect_response(
        lambda r: API_PATH in r.url and r.request.method == "POST",
        timeout=timeout,
    ) as info:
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
    _check(box.count() == 1, f"{field_key} 筛选输入框应唯一，实际 {box.count()} 个")
    box.fill(value)


def _click_query(page):
    btn = page.locator(".query-btn-primary")
    _check(btn.count() >= 1, "未找到查询按钮")
    btn.last.click()


def _query_and_capture(page, field_key: str, value: str):
    _fill_field(page, field_key, value)
    resp = _capture_post(page, lambda: _click_query(page))
    body = resp.json()
    return resp, _request_summary(resp), body


def _clear_all(page):
    for f in FIELDS:
        _fill_field(page, f["raw"], "")


def verify_all(ctx):
    page = ctx.page
    results = {"url": page.url, "cases": []}

    # 1. 首屏 / 刷新加载：POST、分页在 query 串、筛选条件在 JSON body
    reloaded = {}

    def on_response(resp):
        if API_PATH in resp.url and resp.request.method == "POST":
            reloaded["resp"] = resp

    page.on("response", on_response)
    try:
        with page.expect_response(lambda r: API_PATH in r.url, timeout=30000):
            page.reload(wait_until="domcontentloaded")
        time.sleep(1)
    finally:
        page.remove_listener("response", on_response)
    _check("resp" in reloaded, "刷新后未捕获列表 POST 响应")
    initial_resp = reloaded["resp"]
    initial_summary = _request_summary(initial_resp)
    initial_body = initial_resp.json()
    _check(initial_resp.status == 200, f"首屏列表响应状态异常：{initial_resp.status}")
    _check(initial_summary["method"] == "POST", f"列表接口应为 POST，实际 {initial_summary['method']}")
    _check(initial_summary["query"].get("pageNum") == "1", f"pageNum 应在 query 串：{initial_summary['query']}")
    _check(initial_summary["query"].get("pageSize") == "20", f"pageSize 应在 query 串：{initial_summary['query']}")
    _check("outNos" not in initial_summary["body"], "初始查询 body 不应出现 outNos")
    rows = initial_body.get("rows") or []
    _check(len(rows) > 0, "入库包裹列表首屏无数据")
    _say(ctx, f"首屏 POST 校验通过：url={initial_resp.url} body={json.dumps(initial_summary['body'], ensure_ascii=False)} total={initial_body.get('total')}")
    results["cases"].append({
        "name": "首屏列表请求",
        "pass": True,
        "method": initial_summary["method"],
        "query": initial_summary["query"],
        "body": initial_summary["body"],
        "status": initial_resp.status,
        "total": initial_body.get("total"),
    })

    # 从首屏数据中为三个单号字段各取两个不同的有效值
    samples = {}
    for f in FIELDS:
        values = []
        for row in rows:
            v = row.get(f["raw"])
            if isinstance(v, str) and v.strip() and v not in values:
                values.append(v.strip())
            if len(values) >= 2:
                break
        _check(len(values) >= 2, f"{f['label']} 首屏有效值不足 2 个：{values}")
        samples[f["raw"]] = values

    # 2. 三个单号字段：单值仍走原字段模糊；多值走 *Nos 精确 IN
    for f in FIELDS:
        a, b = samples[f["raw"]]
        label = f["label"]

        # 2.1 单值：body 出现原字段，不出现 *Nos
        resp, summary, body = _query_and_capture(page, f["raw"], a)
        _check(resp.status == 200, f"{label} 单值查询状态异常：{resp.status}")
        _check(summary["method"] == "POST", f"{label} 单值查询应为 POST")
        _check(summary["body"].get(f["raw"]) == a, f"{label} 单值应写入 {f['raw']}={a}：{summary['body']}")
        _check(f["list"] not in summary["body"], f"{label} 单值时不应传 {f['list']}：{summary['body']}")
        single_rows = body.get("rows") or []
        _check(len(single_rows) >= 1, f"{label} 单值查询无结果：{a}")
        _check(any(a in str(r.get(f["raw"]) or "") for r in single_rows), f"{label} 单值查询结果未包含 {a}")
        chip_single = page.locator(".query-chip", has_text=f"{label}：{a}")
        chip_single.first.wait_for(state="visible", timeout=5000)
        _say(ctx, f"{label} 单值查询通过：{a} 命中 {len(single_rows)} 行")
        results["cases"].append({
            "name": f"{label} 单值查询",
            "pass": True,
            "input": a,
            "body": summary["body"],
            "rows": len(single_rows),
        })

        # 2.2 多值：英文逗号、空格、换行组合输入；去重保序后走 *Nos 精确 IN
        raw_input = f" {a} , {b}\n{a}  {b} "
        resp, summary, body = _query_and_capture(page, f["raw"], raw_input)
        _check(resp.status == 200, f"{label} 多值查询状态异常：{resp.status}")
        _check(summary["method"] == "POST", f"{label} 多值查询应为 POST")
        _check(f["raw"] not in summary["body"], f"{label} 多值时不应传单值字段 {f['raw']}：{summary['body']}")
        _check(summary["body"].get(f["list"]) == [a, b], f"{label} 多值解析结果应为 [{a}, {b}]：{summary['body']}")
        multi_rows = body.get("rows") or []
        returned = {str(r.get(f["raw"]) or "") for r in multi_rows}
        _check(a in returned and b in returned, f"{label} 多值结果未同时命中 {a}、{b}：{returned}")
        _check(returned <= {a, b}, f"{label} 多值结果含集合外单号：{returned}")
        chip_multi = page.locator(".query-chip", has_text=f"{label}（多）：2 个")
        chip_multi.first.wait_for(state="visible", timeout=5000)
        table_text = page.locator("#transferPackageReceiveTablePanel table.transfer-package-receive-table tbody").inner_text()
        _check(a in table_text and b in table_text, f"{label} 多值查询后列表未展示 {a}、{b}")
        _say(ctx, f"{label} 多值查询通过：输入={raw_input!r} -> body={f['list']}={summary['body'][f['list']]}，命中 {len(multi_rows)} 行，Chip=（多）：2 个")
        results["cases"].append({
            "name": f"{label} 多值批量精确查询",
            "pass": True,
            "input": raw_input,
            "body": summary["body"],
            "rows": len(multi_rows),
            "returned": sorted(returned),
        })

        # 2.3 中文逗号拦截：提示且不发列表请求
        before = {"count": 0}

        def count_post_resp(r):
            if API_PATH in r.url and r.request.method == "POST":
                before["count"] += 1

        page.on("response", count_post_resp)
        try:
            _fill_field(page, f["raw"], f"{a}，{b}")
            _click_query(page)
            msg = page.locator(".el-message", has_text=CN_COMMA_MSG)
            msg.first.wait_for(state="visible", timeout=5000)
            page.wait_for_timeout(800)
        finally:
            page.remove_listener("response", count_post_resp)
        msg_text = msg.first.inner_text().strip()
        _check(CN_COMMA_MSG in msg_text, f"{label} 中文逗号提示不符合预期：{msg_text}")
        _check(before["count"] == 0, f"{label} 中文逗号拦截时仍发出了 {before['count']} 次列表请求")
        _say(ctx, f"{label} 中文逗号拦截通过：{msg_text}")
        results["cases"].append({
            "name": f"{label} 中文逗号拦截",
            "pass": True,
            "input": f"{a}，{b}",
            "message": msg_text,
        })

        # 清空当前字段，避免影响后续字段验证
        _fill_field(page, f["raw"], "")

    # 3. 清空全部单号后查询：恢复全量；再翻页验证分页参数走 query 串且仍为 POST
    _clear_all(page)
    resp, summary, body = _query_and_capture(page, "outNo", "")
    total = body.get("total")
    _check(summary["method"] == "POST", "清空后查询应为 POST")
    for f in FIELDS:
        _check(f["raw"] not in summary["body"], f"清空后 body 不应包含 {f['raw']}：{summary['body']}")
        _check(f["list"] not in summary["body"], f"清空后 body 不应包含 {f['list']}：{summary['body']}")
    _check(len(body.get("rows") or []) > 0, "清空后查询无数据")
    _say(ctx, f"清空单号恢复全量查询通过：total={total}")

    next_btn = page.locator("button.page-btn[aria-label='下一页']")
    _check(next_btn.count() == 1 and next_btn.is_enabled(), "下一页按钮不可用，无法验证分页 POST")
    next_resp = _capture_post(page, lambda: next_btn.click())
    next_summary = _request_summary(next_resp)
    next_body = next_resp.json()
    _check(next_resp.status == 200, f"翻页响应状态异常：{next_resp.status}")
    _check(next_summary["method"] == "POST", f"翻页请求应为 POST，实际 {next_summary['method']}")
    _check(next_summary["query"].get("pageNum") == "2", f"翻页 pageNum 应为 2：{next_summary['query']}")
    _check(next_summary["query"].get("pageSize") == "20", f"翻页 pageSize 应为 20：{next_summary['query']}")
    _check(next_body.get("total") == total, f"翻页后 total 不一致：{next_body.get('total')} != {total}")
    _say(ctx, f"翻页校验通过：url={next_resp.url} body={json.dumps(next_summary['body'], ensure_ascii=False)}")
    results["cases"].append({
        "name": "翻页 POST 与分页参数",
        "pass": True,
        "query": next_summary["query"],
        "body": next_summary["body"],
        "status": next_resp.status,
        "total": next_body.get("total"),
    })

    out = Path(ctx.workspace_dir) / "browser" / "probes" / "inbound-package-batch-no-result.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    _say(ctx, f"全部复测通过，证据：{out}")
    return {"result_file": str(out)}


def probe(ctx):
    page = ctx.page
    _say(ctx, f"当前 URL：{page.url}")
    resp = _capture_post(page, lambda: page.reload(wait_until="domcontentloaded"))
    body = resp.json()
    rows = body.get("rows") or []
    _say(ctx, f"method={resp.request.method} url={resp.request.url}")
    _say(ctx, f"post_data={resp.request.post_data}")
    _say(ctx, f"total={body.get('total')} rows={len(rows)}")
    return {"total": body.get("total")}
