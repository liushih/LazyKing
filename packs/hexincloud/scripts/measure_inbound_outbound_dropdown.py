"""新增加工入库：出库单改「输入框 + 弹窗分页列表」后的回归与耗时量测。

打开新增入库 → 点出库单输入框 → 弹窗按页加载可入库出库单 → 按单号筛选 →
单选一行并确定 → 明细行加载。
"""
import json
import time


def _now_ms(start):
    return round((time.perf_counter() - start) * 1000)


def _api_ms(resp, fallback):
    """接口往返耗时；--watch 的演示停顿不算进加载时间。"""
    timing = resp.request.timing or {}

    def _ts(key):
        try:
            return float(timing.get(key) or 0)
        except (TypeError, ValueError):
            return 0.0

    start, end = _ts("requestStart"), _ts("responseEnd")
    if end > start > 0:
        return round(end - start)
    return fallback


def run(ctx):
    try:
        return _run(ctx)
    except Exception:
        import traceback
        raise AssertionError(traceback.format_exc()[-1500:])


def _is_outbound_options(response):
    return "/wms/processingInbound/outboundOptions" in response.url and response.request.method == "GET"


def _call_options_api(page, sample_response, page_size):
    """沿用页面请求的 Authorization，直接调分页接口。"""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    parts = urlsplit(sample_response.url)
    query = dict(parse_qsl(parts.query))
    query.pop("outNo", None)
    query.update({"pageNum": "1", "pageSize": str(page_size), "needTotal": "true"})
    url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))
    raw_headers = sample_response.request.headers or {}

    def _header(name):
        for key, value in raw_headers.items():
            if key.lower() == name:
                return value
        return None

    headers = {}
    if _header("authorization"):
        headers["Authorization"] = _header("authorization")
    if _header("clientid"):
        headers["clientid"] = _header("clientid")
    resp = page.request.get(url, headers=headers, timeout=60000)
    if not resp.ok:
        raise AssertionError(f"pageSize={page_size} 请求失败：HTTP {resp.status} {resp.text()[:200]}")
    body = resp.json()
    if not body.get("rows") and not body.get("total"):
        raise AssertionError(f"pageSize={page_size} 响应异常：{str(body)[:300]}")
    return body


def _run(ctx):
    page = ctx.page
    btn = page.get_by_role("button", name="新增入库", exact=True)
    btn.wait_for(state="visible", timeout=20000)
    ctx.watch.click(btn)

    create_modal = page.locator("section.standard-modal").filter(has_text="新增加工入库").first
    create_modal.wait_for(state="visible", timeout=20000)

    outbound_input = create_modal.locator(".procin-outbound-input").first
    start = time.perf_counter()
    with page.expect_response(_is_outbound_options, timeout=60000) as info:
        ctx.watch.click(outbound_input)
    page_ms = _now_ms(start)

    picker = page.locator("section.standard-modal").filter(has=page.locator(".procin-picker-table")).first
    picker.wait_for(state="visible", timeout=20000)

    page_body = info.value.json()
    page_api_ms = _api_ms(info.value, page_ms)
    rows = page_body.get("rows") or []
    if not rows:
        raise AssertionError(f"弹窗列表为空：body={str(page_body)[:300]}")

    table_rows = picker.locator(".procin-picker-table tbody tr")
    table_rows.first.wait_for(state="visible", timeout=10000)
    visible_rows = table_rows.count()

    # 翻页：总数超过一页时下一页应换一批数据
    total = int(page_body.get("total") or 0)
    page2_rows = 0
    if total > len(rows):
        with page.expect_response(_is_outbound_options, timeout=60000) as next_info:
            ctx.watch.click(picker.locator('[aria-label="下一页"]').first)
        page2_rows = len(next_info.value.json().get("rows") or [])
        if page2_rows == 0:
            raise AssertionError("翻页后列表为空")

    # 每页条数切到 200：直接调同一接口验证后端上限与前端选项一致、不被截断
    size200_rows = 0
    if total > 20:
        size200_rows = len(_call_options_api(page, info.value, 200).get("rows") or [])
        expected = min(total, 200)
        if size200_rows != expected:
            raise AssertionError(f"每页 200 时返回 {size200_rows} 行，应为 {expected} 行")

    # 单号查询
    keyword = str(rows[0].get("outNo") or "")[:6]
    search_api_ms = None
    if keyword:
        picker.locator(".procin-picker-query .filter-control").first.fill(keyword)
        start = time.perf_counter()
        with page.expect_response(_is_outbound_options, timeout=60000) as search_info:
            ctx.watch.click(picker.get_by_role("button", name="查询", exact=True))
        search_ms = _now_ms(start)
        search_body = search_info.value.json()
        search_api_ms = _api_ms(search_info.value, search_ms)
        if not (search_body.get("rows") or []):
            raise AssertionError(f"按 {keyword} 查询无结果")

    # 单选第一行并确定，明细应加载出来
    first_row = picker.locator(".procin-picker-table tbody tr").first
    ctx.watch.click(first_row)
    chosen_no = first_row.locator("td").nth(1).inner_text().strip()
    with page.expect_response(lambda r: "/wms/processingInbound/outboundLines" in r.url, timeout=60000):
        ctx.watch.click(picker.locator(".standard-modal-footer .query-btn-primary").first)
    picker.wait_for(state="hidden", timeout=10000)

    picked_value = outbound_input.locator("input").input_value()
    if picked_value.strip() != chosen_no:
        raise AssertionError(f"选中后输入框显示 {picked_value!r}，与所选 {chosen_no!r} 不一致")

    create_modal.locator(".detail-table tbody tr").first.wait_for(state="visible", timeout=20000)
    line_rows = create_modal.locator(".detail-table tbody tr").count()

    if page_api_ms > 2000:
        raise AssertionError(f"弹窗列表接口 {page_api_ms} ms，超过 2000 ms")
    if search_api_ms is not None and search_api_ms > 2000:
        raise AssertionError(f"单号查询接口 {search_api_ms} ms，超过 2000 ms")

    metrics = {
        "picker_api_ms": page_api_ms,
        "picker_wall_ms": page_ms,
        "picker_rows": len(rows),
        "picker_visible_rows": visible_rows,
        "picker_page2_rows": page2_rows,
        "picker_size200_rows": size200_rows,
        "picker_search_api_ms": search_api_ms if search_api_ms is not None else 0,
        "picked_no": chosen_no,
        "detail_line_rows": line_rows,
    }
    out = ctx.workspace_dir / "browser" / "probes" / "inbound-outbound-picker-metrics.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(metrics, ensure_ascii=False), encoding="utf-8")
    return {key: str(value) for key, value in metrics.items()}
