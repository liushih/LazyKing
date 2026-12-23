"""B2D 核单装箱【质检】列：表头位置与单元格内容取证。

用于回归时确认：列位置与 B2C 一致（商品SKU 后、数量 前），
单元格渲染的是真实数据（是否需要 / 单号 / 状态）。
"""

from __future__ import annotations

import json
from pathlib import Path


def _say(ctx, text: str) -> None:
    logger = getattr(ctx, "logger", None)
    if logger is not None:
        logger.info(text)
    print(text, flush=True)


def highlight(ctx):
    """演示用：高亮 B2D 核单装箱的质检列表头与前 3 行单元格。"""
    page = ctx.page
    header = page.locator("thead th", has_text="质检").first
    header.scroll_into_view_if_needed()
    ctx.watch.highlight(header, "B2D 核单装箱【质检】列")
    ctx.watch.pace("B2D 核单装箱新增的【质检】列：是否需要 / 单号 / 状态")

    cells = page.locator("td:has-text('是否需要')")
    for index in range(min(cells.count(), 3)):
        cell = cells.nth(index)
        cell.scroll_into_view_if_needed()
        ctx.watch.highlight(cell, f"第 {index + 1} 行质检内容")
        ctx.watch.pace(f"第 {index + 1} 行：是否需要、单号、状态（真实数据）")


def highlight_b2c(ctx):
    """演示用：B2C 待核单同一列，说明回归未受影响。"""
    page = ctx.page
    header = page.locator("thead th", has_text="质检").first
    header.scroll_into_view_if_needed()
    ctx.watch.highlight(header, "B2C 待核单【质检】列")
    ctx.watch.pace("B2C 待核单：同一列仍在，回归未受影响")


def dump(ctx):
    page = ctx.page
    headers = []
    for table in page.locator("table").all():
        ths = table.locator("thead th")
        texts = [ths.nth(i).inner_text().strip() for i in range(ths.count())]
        if "质检" in texts:
            headers = texts
            break
    if not headers:
        raise AssertionError("未找到含【质检】的表头")

    _say(ctx, f"表头顺序：{headers}")

    cells = page.locator("td:has-text('是否需要')")
    total = cells.count()
    _say(ctx, f"质检单元格数量：{total}")
    if total == 0:
        raise AssertionError("质检列没有单元格，列可能只是表头")

    samples = []
    for i in range(min(total, 5)):
        lines = [part.strip() for part in cells.nth(i).inner_text().splitlines() if part.strip()]
        samples.append(" / ".join(lines))
    _say(ctx, f"前 {len(samples)} 行质检内容：{samples}")

    if "商品SKU" in headers and "数量" in headers:
        sku = headers.index("商品SKU")
        qc = headers.index("质检")
        qty = headers.index("数量")
        if not (qc == sku + 1 and qc == qty - 1):
            raise AssertionError(f"质检列位置不符：{headers}")

    evidence = {"headers": headers, "qc_cell_count": total, "samples": samples, "url": page.url}
    out = Path(ctx.workspace_dir) / "browser" / "probes" / "b2d-wait-check-qc-column.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    _say(ctx, f"取证已写入：{out}")
    return {"qc_samples": samples, "headers": headers}
