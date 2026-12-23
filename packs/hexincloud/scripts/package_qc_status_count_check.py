"""T-16603 包裹质检列表状态页签数量与接口一致。"""

from __future__ import annotations

LABEL_TO_CODE = {
    "待分配": "pkg_to_assign",
    "待执行": "pkg_to_execute",
    "待绑定": "pkg_pending_bind",
    "待仓储确认疵品数": "pkg_wait_wh_confirm",
    "业务确认": "pkg_biz_confirm",
    "质检完成": "pkg_completed",
    "已取消": "pkg_cancelled",
}


def assert_tab_counts(ctx) -> None:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    counts: dict = {}

    def on_response(response) -> None:
        if "/oms/packageQc/statusCount" in response.url:
            try:
                payload = response.json()
            except Exception:
                return
            data = payload.get("data") if isinstance(payload, dict) else None
            if isinstance(data, dict):
                counts.update({str(k): int(v) for k, v in data.items() if k not in ("code", "msg")})

    page.on("response", on_response)
    page.goto(f"{base}/purchase/qc/packageQc")
    page.locator(".delivery-status-tab").first.wait_for(state="visible", timeout=30000)
    for _ in range(50):
        if counts:
            break
        page.wait_for_timeout(100)
    if not counts:
        raise AssertionError("没有拿到状态数量接口 /oms/packageQc/statusCount 的数据")

    tabs = page.locator(".delivery-status-tab")
    total = tabs.count()
    problems: list[str] = []
    for index in range(total):
        tab = tabs.nth(index)
        label = tab.inner_text().strip().split("\n")[0].strip()
        badge = tab.locator(".tab-count-badge")
        has_badge = badge.count() > 0 and badge.first.is_visible()
        if not label or label == "全部":
            if has_badge:
                problems.append(f"「全部」不应显示数量，实际 {badge.first.inner_text().strip()}")
            continue
        code = LABEL_TO_CODE.get(label)
        if code is None:
            problems.append(f"未知页签 {label!r}")
            continue
        expected = counts.get(code, 0)
        actual = badge.first.inner_text().strip() if has_badge else ""
        if actual != str(expected):
            problems.append(f"{label} 显示 {actual!r}，接口 {expected}")
    if problems:
        raise AssertionError("；".join(problems))
