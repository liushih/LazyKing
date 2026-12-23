"""T-17648 待核单列表行断言：是否展示「处理中：核单人」。"""

from __future__ import annotations


def _assert(ctx, expect: bool) -> None:
    out_no = str(ctx.vars["out_no"])
    row = ctx.page.locator("table tbody tr", has_text=out_no).first
    text = row.inner_text()
    print(f"[t17648-row] {text.replace(chr(10), ' | ')}", flush=True)
    has_processing = "处理中" in text
    if expect and not has_processing:
        raise AssertionError(f"{out_no} 应显示处理中（核单人），实际行文本：{text}")
    if not expect and has_processing:
        raise AssertionError(f"{out_no} 不应显示处理中，实际行文本：{text}")


def assert_processing(ctx) -> None:
    expect = str(ctx.vars.get("expect_processing", "no")).strip().lower() in ("yes", "true", "1")
    _assert(ctx, expect)


def assert_processing_yes(ctx) -> None:
    _assert(ctx, True)


def assert_processing_no(ctx) -> None:
    _assert(ctx, False)
