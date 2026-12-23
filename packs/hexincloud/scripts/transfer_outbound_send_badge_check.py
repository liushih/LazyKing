"""调拨出库已发货页签角标复测：未筛选与按出库单号筛选后，角标与接口统计一致。"""

from __future__ import annotations

import json


def _say(ctx, text: str) -> None:
    logger = getattr(ctx, "logger", None)
    if logger is not None:
        logger.info(text)
    print(text, flush=True)


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _wait_until(page, predicate, timeout_ms: int = 15000):
    step = 200
    waited = 0
    while waited <= timeout_ms:
        value = predicate()
        if value:
            return value
        page.wait_for_timeout(step)
        waited += step
    return predicate()


def _badge_texts(page):
    return [
        text.strip()
        for text in page.locator('[data-tab-key="SEND"] .erp-view-tabs__count').all_inner_texts()
        if text.strip()
    ]


def _response_json(resp):
    try:
        return resp.json()
    except Exception:
        return {}


def _badge_counts(captured, contains_filter: bool):
    hits = []
    for resp in captured:
        if "transferTabCounts" not in resp.url:
            continue
        body = resp.request.post_data or ""
        has_order = "outboundOrderNo" in body
        if has_order == contains_filter:
            hits.append(resp)
    return hits


def _order_no_from_rows(rows):
    for row in rows or []:
        for key in ("outboundOrderNo", "outboundOrderNo", "outboundNo"):
            val = row.get(key)
            if val:
                return str(val)
    return ""


def run(ctx):
    page = ctx.page
    captured = []
    page.on("response", lambda resp: captured.append(resp))

    # 1. 初始未筛选：等 SEND 角标渲染，并与角标接口 SEND 数量一致
    initial_resp = _wait_until(
        page,
        lambda: (_badge_counts(captured, False) or [None])[-1],
        timeout_ms=15000,
    )
    _check(initial_resp is not None, "未捕获到初始 transferTabCounts 响应")
    initial_body = _response_json(initial_resp)
    initial_counts = (initial_body.get("data") or {}) if isinstance(initial_body, dict) else {}
    initial_send = int(initial_counts.get("SEND") or 0)
    _check(initial_send > 0, f"未筛选时 SEND 统计应大于 0，实际 {initial_send}")

    displayed = _wait_until(
        page,
        lambda: _badge_texts(page) if _badge_texts(page) == [str(initial_send)] else None,
        timeout_ms=15000,
    )
    _check(displayed == [str(initial_send)], f"未筛选时已发货页签角标应显示 {initial_send}，实际 {displayed}")

    # 2. 切到已发货页签，取一条真实出库单号用于筛选
    before_list = len(captured)
    page.locator('[data-tab-key="SEND"]').click()
    list_resp = _wait_until(
        page,
        lambda: next(
            (
                r for r in captured[before_list:]
                if "/wms/pickingPlan/list" in r.url and "outboundStatus=SEND" in r.url
            ),
            None,
        ),
        timeout_ms=30000,
    )
    _check(list_resp is not None, "切换已发货页签后未捕获到列表响应")
    list_body = _response_json(list_resp)
    rows = list_body.get("rows") or []
    _check(len(rows) > 0, "已发货页签列表应至少返回一行")
    order_no = _order_no_from_rows(rows)
    _check(bool(order_no), f"已发货列表首行缺少出库单号：{json.dumps(rows[0], ensure_ascii=False)[:500]}")

    # 3. 按真实出库单号查询，角标应随筛选结果更新
    expand = page.get_by_role("button", name="展开", exact=True)
    if expand.count() and expand.first.is_visible():
        expand.first.click()
        page.wait_for_timeout(300)
    field = page.locator("[data-query-field-key='outboundOrderNo'] textarea")
    _check(field.count() == 1, f"出库单号输入框应唯一，实际 {field.count()} 个")
    field.fill(order_no)

    before_query = len(captured)
    page.locator(".query-btn-primary").last.click()
    filtered_list_resp = _wait_until(
        page,
        lambda: next(
            (
                r for r in captured[before_query:]
                if "/wms/pickingPlan/list" in r.url and f"outboundOrderNo={order_no}" in r.url
            ),
            None,
        ),
        timeout_ms=30000,
    )
    _check(filtered_list_resp is not None, "筛选查询后未捕获到列表响应")
    filtered_list = _response_json(filtered_list_resp)
    filtered_total = int(filtered_list.get("total") or 0)
    _check(filtered_total > 0, f"按出库单号 {order_no} 查询应命中数据，实际 total={filtered_total}")

    filtered_badge_resp = _wait_until(
        page,
        lambda: (_badge_counts(captured[before_query:], True) or [None])[-1],
        timeout_ms=15000,
    )
    _check(filtered_badge_resp is not None, "筛选后未捕获到 transferTabCounts 响应")
    filtered_counts = _response_json(filtered_badge_resp).get("data") or {}
    filtered_send = int(filtered_counts.get("SEND") or 0)
    _check(filtered_send == filtered_total, f"筛选后 SEND 角标统计 {filtered_send} 应与列表 total {filtered_total} 一致")

    updated = _wait_until(
        page,
        lambda: _badge_texts(page) if _badge_texts(page) == [str(filtered_send)] else None,
        timeout_ms=15000,
    )
    _check(updated == [str(filtered_send)], f"筛选后已发货页签角标应显示 {filtered_send}，实际 {updated}")

    summary = {
        "order_no": order_no,
        "unfiltered_send_badge": initial_send,
        "filtered_list_total": filtered_total,
        "filtered_send_badge": filtered_send,
    }
    _say(ctx, json.dumps(summary, ensure_ascii=False))
    return summary
