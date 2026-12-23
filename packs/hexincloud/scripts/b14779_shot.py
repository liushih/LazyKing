import json
from pathlib import Path


def shot_dialog(ctx):
    out = Path(ctx.vars.get("shot_dir") or (Path(ctx.workspace_dir) / "browser" / "evidence" / "B-14779"))
    out.mkdir(parents=True, exist_ok=True)
    page = ctx.page
    dialog = page.locator("[data-testid=defect-in-out-confirm-dialog]")
    dialog.wait_for(state="visible", timeout=30000)
    ctx.watch.pace("截图确认弹窗")
    page.screenshot(path=str(out / "01-dialog-fullpage.png"), full_page=False)
    dialog.screenshot(path=str(out / "02-dialog.png"))
    review_cell = dialog.locator(".defect-in-out-review-qty").first
    review_cell.screenshot(path=str(out / "03-review-qty-cell.png"))
    info = page.evaluate(
        """() => {
          const dlg = document.querySelector('[data-testid="defect-in-out-confirm-dialog"]');
          const wrap = dlg && dlg.querySelector('.defect-in-out-review-qty .el-input__wrapper');
          const inner = dlg && dlg.querySelector('.defect-in-out-review-qty input');
          if (!wrap) return { found: false };
          const cs = getComputedStyle(wrap);
          const innerCs = inner ? getComputedStyle(inner) : null;
          const r = wrap.getBoundingClientRect();
          return {
            found: true,
            wrapperShadow: cs.boxShadow,
            wrapperBorderColor: cs.borderColor,
            wrapperBg: cs.backgroundColor,
            wrapperSize: { w: Math.round(r.width), h: Math.round(r.height) },
            innerBg: innerCs && innerCs.backgroundColor,
            innerBorderStyle: innerCs && innerCs.borderStyle,
            innerBorderColor: innerCs && innerCs.borderColor,
            innerValue: inner ? inner.value : null
          };
        }"""
    )
    (out / "dom-info.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    print("REVIEW_QTY_INFO", json.dumps(info, ensure_ascii=False))
    return {"review_qty_info": info}


def dump_rows(ctx):
    page = ctx.page
    rows = page.locator("table.defect-in-out-table tbody tr")
    n = rows.count()
    out = []
    for i in range(min(n, 10)):
        out.append(rows.nth(i).inner_text())
    print("ROWS", n, out)
    page.screenshot(path=str(Path(ctx.workspace_dir) / "browser" / "probes" / "b14779-list.png"))
    return {"rows": out}
