"""T-16603 包裹列表「质检」标记展示核对。"""

from __future__ import annotations


def assert_flag(ctx) -> None:
    page = ctx.page
    package_no = ctx.vars.get("package_no", "BO20261110001002")
    row = page.locator("table tbody tr", has_text=package_no).first
    line = row.locator(".package-meta-line", has_text="质检").first
    value = line.locator(".package-meta-value").first.inner_text().strip()
    expected = ctx.vars.get("expected", "是")
    if value != expected:
        raise AssertionError(f"{package_no} 列表「质检」显示 {value!r}，期望 {expected!r}")
