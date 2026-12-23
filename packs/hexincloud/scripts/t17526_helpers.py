"""T-17526 回归辅助：清空提货单列表第一个日期区间（转待发货时间）。"""

from __future__ import annotations


def clear_create_time_range(ctx) -> None:
    picker = ctx.page.locator(".delivery-order-query-panel .standard-date-picker").first
    picker.hover()
    picker.locator(".el-range__close-icon").click()
