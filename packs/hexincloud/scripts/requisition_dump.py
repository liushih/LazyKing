"""把领用详情页上的状态和按钮写出来。"""

from pathlib import Path


def dump(ctx):
    text = ctx.page.locator(".requisition-content").inner_text(timeout=10000)
    out = Path(ctx.workspace_dir) / "browser" / "probes" / "requisition-detail.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    ctx.logger.info(text[:2000])
    return {"detail_text": text[:1500]}
