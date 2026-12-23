"""库存缺货明细弹窗截图：弹窗已由 YAML 步骤打开，这里只负责等渲染并截取弹窗。"""

from __future__ import annotations

from pathlib import Path


def capture(ctx) -> dict:
    page = ctx.page
    dialog = page.locator("section.inventory-qty-detail-modal").first
    dialog.wait_for(state="visible", timeout=15000)
    dialog.locator("table tbody tr").first.wait_for(state="visible", timeout=15000)
    out_dir = Path(ctx.workspace_dir) / "browser" / "probes"
    out_dir.mkdir(parents=True, exist_ok=True)
    sku = ctx.vars.get("sku", "sku")
    out = out_dir / f"inventory-shortage-popup-{sku}.png"
    dialog.screenshot(path=str(out))
    return {"shot": str(out)}
