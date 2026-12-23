"""采购争议单旧路由重定向复测（仅页面访问与只读断言）。"""

from __future__ import annotations


def say(ctx, text: str) -> None:
    logger = getattr(ctx, "logger", None)
    if logger is not None:
        logger.info(text)
    print(text, flush=True)


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def verify_route(ctx, expected_path: str, label: str):
    page = ctx.page
    page.get_by_test_id("dispute-order-page").wait_for(state="visible", timeout=30000)
    page.get_by_test_id("dispute-order-search").wait_for(state="visible", timeout=30000)
    page.locator("table tbody tr").first.wait_for(state="visible", timeout=30000)

    href = page.evaluate("() => window.location.href")
    pathname = page.evaluate("() => window.location.pathname")
    title = page.evaluate("() => document.title")
    body_text = page.evaluate("() => document.body.innerText")
    row_count = page.locator("table tbody tr").count()
    page_url = page.url

    check(pathname == expected_path, f"{label} pathname 期望 {expected_path}，实际 {pathname}")
    check("采购争议单号" in body_text, f"{label} 页面缺少采购争议单号字段")
    not_found_text = page.evaluate("() => document.querySelector('.error-404, .not-found, [data-testid=\"404\"]')?.innerText || ''")
    check("404" not in not_found_text, f"{label} 出现 404 页面")
    check(row_count > 0, f"{label} 列表无数据行")

    say(
        ctx,
        f"ROUTE_RETEST_EVIDENCE[{label}] "
        f"page_url={page_url} location_href={href} pathname={pathname} "
        f"title={title} rows={row_count}",
    )
    return {"resolved_href": href, "resolved_pathname": pathname, "row_count": str(row_count)}


def verify_old_route(ctx):
    return verify_route(ctx, "/purchase/aftersaleDispute/oms", "old_route")


def verify_direct_route(ctx):
    return verify_route(ctx, "/purchase/aftersaleDispute/oms", "direct_route")
