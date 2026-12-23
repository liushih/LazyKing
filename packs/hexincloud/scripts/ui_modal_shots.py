"""弹窗视觉巡检：打开加工/质检相关弹窗，截图（亮/暗）并采集层级信息。"""

from __future__ import annotations

import time
from pathlib import Path

PAGES = [
    ("processingOutbound", "/wms/processingOutbound"),
    ("processingOrder", "/wms/processingOrder"),
    ("processingPlan", "/wms/processingPlan"),
    ("processingInbound", "/wms/processingInbound"),
]

MEASURE = """
() => {
  const mask = document.querySelector('.standard-modal-mask');
  const modal = mask && mask.querySelector('.standard-modal');
  if (!mask || !modal) return null;
  const mr = modal.getBoundingClientRect();
  const cx = mr.left + mr.width / 2;
  const cy = mr.top + mr.height / 2;
  const top = document.elementFromPoint(cx, cy);
  const maskCs = getComputedStyle(mask);
  const modalCs = getComputedStyle(modal);
  const body = modal.querySelector('.standard-modal-body');
  return {
    maskZ: maskCs.zIndex,
    masksZ: Array.from(document.querySelectorAll('.standard-modal-mask'))
      .filter((el) => el.offsetParent !== null || getComputedStyle(el).display !== 'none')
      .map((el) => getComputedStyle(el).zIndex),
    maskRect: [Math.round(mask.getBoundingClientRect().x), Math.round(mask.getBoundingClientRect().y),
               Math.round(mask.getBoundingClientRect().width), Math.round(mask.getBoundingClientRect().height)],
    viewport: [window.innerWidth, window.innerHeight],
    modalRect: [Math.round(mr.x), Math.round(mr.y), Math.round(mr.width), Math.round(mr.height)],
    modalBg: modalCs.backgroundColor,
    headerBg: getComputedStyle(mask.querySelector('.standard-modal-header')).backgroundColor,
    bodyBg: getComputedStyle(modal.querySelector('.standard-modal-body')).backgroundColor,
    footerBg: getComputedStyle(mask.querySelector('.standard-modal-footer')).backgroundColor,
    titleColor: getComputedStyle(mask.querySelector('.standard-modal-header h3')).color,
    contentBg: body ? getComputedStyle(body).backgroundColor : null,
    topElementAtCenter: top ? `${top.tagName.toLowerCase()}.${String(top.className).slice(0, 50)}` : null,
    bodyScroll: body ? [body.clientHeight, body.scrollHeight] : null,
    dark: document.documentElement.classList.contains('dark')
  };
}
"""


def _open_detail(page, base: str, path: str) -> None:
    page.goto(f"{base}{path}")
    page.locator(".erp-standard-page table tbody tr, .erp-standard-page .standard-table tbody tr").first.wait_for(
        state="visible", timeout=30000
    )
    page.wait_for_timeout(500)
    page.get_by_role("button", name="详情", exact=True).first.click()
    page.locator(".standard-modal-mask").first.wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(500)


def shots(ctx) -> None:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    out = Path(ctx.workspace_dir) / "artifacts" / f"ui-modals-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []

    page.goto(f"{base}/index")
    page.wait_for_url(lambda url: "/login" not in url, timeout=30000)
    page.wait_for_timeout(800)

    for name, path in PAGES:
        _open_detail(page, base, path)
        page.screenshot(path=str(out / f"{name}-light.png"))
        lines.append(f"== {name} light\n{page.evaluate(MEASURE)}")
        page.evaluate("() => document.documentElement.classList.add('dark')")
        page.wait_for_timeout(600)
        page.screenshot(path=str(out / f"{name}-dark.png"))
        lines.append(f"== {name} dark\n{page.evaluate(MEASURE)}")
        page.evaluate("() => document.documentElement.classList.remove('dark')")
        page.locator(".standard-modal-close").last.click()
        page.wait_for_timeout(300)

    # 嵌套弹窗：加工计划「新建」里再开「添加SKU」，确认内层遮罩压在基础遮罩之上
    page.goto(f"{base}/wms/processingPlan")
    page.locator(".erp-standard-page table tbody tr").first.wait_for(state="visible", timeout=30000)
    page.get_by_role("button", name="新建", exact=True).first.click()
    page.locator(".standard-modal-mask").first.wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(500)
    page.screenshot(path=str(out / "processingPlan-create.png"))
    buttons = page.get_by_role("button").all_inner_texts()
    lines.append(f"== plan create buttons\n{[b for b in buttons if 'SKU' in b or '提交' in b]}")
    page.locator(".standard-modal:visible .el-select").nth(1).click()
    page.locator(".el-select-dropdown__item:visible").first.click()
    page.wait_for_timeout(300)
    locator = page.locator(".standard-modal:visible").get_by_role("button", name="添加SKU", exact=True)
    lines.append(f"== sku button count\n{locator.count()}")
    locator.first.click()
    page.locator(".standard-modal-mask").nth(1).wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(500)
    page.screenshot(path=str(out / "processingPlan-stacked.png"))
    lines.append(f"== processingPlan stacked\n{page.evaluate(MEASURE)}")

    (out / "measure.txt").write_text("\n\n".join(lines), encoding="utf-8")
    print(str(out))
