"""海外仓盘点取消拦截浏览器实测：详情页点取消盘点，后端应返回 42201，页面提示禁止海外仓作业且状态不变。"""

from __future__ import annotations

import json
from urllib.parse import urlparse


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


def run(ctx):
    page = ctx.page
    count_id = str(ctx.vars["count_id"])
    count_no = str(ctx.vars["count_no"])
    warehouse_name = str(ctx.vars["warehouse_name"])

    detail_heading = page.get_by_text("日常盘点详情", exact=True)
    _wait_until(page, lambda: detail_heading.is_visible(), timeout_ms=15000)
    _check(detail_heading.is_visible(), "盘点单详情页未加载完成")

    summary = page.locator(".detail-summary-left")
    body_text = page.locator("body").inner_text()
    _check(count_no in summary.inner_text(), f"详情页头部未显示盘点单号 {count_no}，实际：{summary.inner_text()[:200]}")
    _check(warehouse_name in body_text, f"详情页未显示海外仓名称 {warehouse_name}")
    _check("待开始盘点" in body_text, "详情页未显示待开始盘点状态")

    cancel_btn = page.locator(".count-detail-footer-actions .query-btn-danger")
    _check(cancel_btn.count() == 1 and cancel_btn.is_visible(), "详情页未显示唯一的取消盘点按钮")
    _check(cancel_btn.inner_text().strip() == "取消盘点", f"取消按钮文案异常：{cancel_btn.inner_text()!r}")

    def is_cancel_request(resp):
        return (
            resp.request.method == "PUT"
            and urlparse(resp.url).path.rstrip("/").endswith(f"/wms/inventoryCount/{count_id}/cancel")
        )

    ctx.watch.click(cancel_btn)
    confirm_box = page.locator(".el-message-box:visible")
    confirm_box.wait_for(state="visible", timeout=15000)
    _check("确认取消该盘点单" in confirm_box.inner_text(), f"取消确认框文案异常：{confirm_box.inner_text()[:200]}")
    confirm_btn = confirm_box.locator(".el-message-box__btns .el-button--primary")
    _check(confirm_btn.count() == 1, f"取消确认框确定按钮不唯一：{confirm_btn.count()}")

    with page.expect_response(is_cancel_request, timeout=30000) as resp_info:
        ctx.watch.click(confirm_btn)
    resp = resp_info.value
    try:
        resp_body = resp.json()
    except Exception as exc:
        raise AssertionError(f"取消盘点响应不是 JSON：HTTP {resp.status} {exc}") from exc

    _check(resp.status == 200, f"取消盘点接口 HTTP 状态异常：{resp.status}，响应：{resp_body}")
    _check(int(resp_body.get("code", -1)) == 42201, f"取消盘点接口业务码应为 42201，实际：{resp_body}")
    _check(
        resp_body.get("msg") == "ERP系统禁止海外仓作业",
        f"取消盘点接口提示异常：{resp_body.get('msg')!r}",
    )

    alert = page.locator(".erp-urgent-notice-strip[role='alert']:visible")
    alert_seen = _wait_until(
        page,
        lambda: alert.inner_text().strip() if alert.count() and alert.is_visible() else None,
        timeout_ms=10000,
    )
    _check(alert_seen, "页面未弹出接口异常提醒条")
    _check("ERP系统禁止海外仓作业" in alert_seen, f"页面异常提醒未展示拦截提示：{alert_seen!r}")

    _check(
        urlparse(page.url).path == "/wms/inventoryCountChild/detail",
        f"取消被拦截后页面不应离开详情页，实际 URL：{page.url}",
    )
    _check(cancel_btn.is_visible(), "取消被拦截后取消盘点按钮应仍在详情页")
    current_text = page.locator("body").inner_text()
    _check("待开始盘点" in current_text, "取消被拦截后详情页状态应仍为待开始盘点")
    _check("已取消" not in current_text, "取消被拦截后页面不应出现已取消成功状态")
    _check(page.locator(".el-message:visible").filter(has_text="已取消").count() == 0, "取消被拦截后不应出现已取消成功提示")

    result = {
        "count_id": count_id,
        "count_no": count_no,
        "warehouse_name": warehouse_name,
        "cancel_http_status": resp.status,
        "cancel_code": resp_body.get("code"),
        "cancel_msg": resp_body.get("msg"),
        "ui_alert": alert_seen,
        "url": page.url,
    }
    _say(ctx, json.dumps(result, ensure_ascii=False))
    return result
