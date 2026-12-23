"""下载文件名巡检：计划附件 / 出库附件 / 包裹质检导出，记录浏览器建议文件名并落盘校验文件头。"""

from __future__ import annotations

import time
from pathlib import Path


def _capture(page, action, label: str, out: Path) -> dict:
    items: list = []

    def _on_download(item) -> None:
        items.append(item)

    page.on("download", _on_download)
    try:
        action()
        for _ in range(150):
            if items:
                break
            page.wait_for_timeout(200)
    finally:
        page.remove_listener("download", _on_download)
    if not items:
        raise AssertionError(f"{label} 没有产生下载")
    download = items[0]
    name = download.suggested_filename
    target = out / f"{label}-{name}"
    download.save_as(target)
    head = target.read_bytes()[:4]
    return {"label": label, "name": name, "size": target.stat().st_size, "magic": head.hex()}


def _open(page, base: str, path: str, row_sel: str) -> None:
    page.goto(f"{base}{path}")
    page.locator(row_sel).first.wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(500)


def names(ctx) -> None:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    out = Path(ctx.workspace_dir) / "artifacts" / f"download-names-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []

    page.goto(f"{base}/index")
    page.wait_for_url(lambda url: "/login" not in url, timeout=30000)
    page.wait_for_timeout(800)

    # 1) 加工计划附件：按计划号筛出带附件的计划，行菜单下载
    _open(page, base, "/wms/processingPlan", ".erp-standard-page table tbody tr")
    plan_no = ctx.vars.get("plan_no", "JG202611171067")
    page.get_by_placeholder("多个用逗号分隔").first.fill(plan_no)
    page.locator(".erp-standard-page").get_by_role("button", name="搜索", exact=True).first.click()
    row = page.locator(".erp-standard-page table tbody tr", has_text=plan_no).first
    row.wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(400)
    row.get_by_role("button", name="更多", exact=True).click()
    results.append(_capture(
        page,
        lambda: page.get_by_role("button", name="下载附件", exact=True).last.click(),
        "plan",
        out,
    ))

    # 2) 加工出库附件
    _open(page, base, "/wms/processingOutbound", ".erp-standard-page table tbody tr")
    row = page.locator(".erp-standard-page table tbody tr").first
    row.get_by_role("button", name="更多", exact=True).click()
    results.append(_capture(
        page,
        lambda: page.get_by_role("button", name="下载附件", exact=True).last.click(),
        "outbound",
        out,
    ))

    # 3) 包裹质检列表导出
    _open(page, base, "/purchase/qc/packageQc", ".package-qc-table tbody tr")
    results.append(_capture(
        page,
        lambda: page.get_by_role("button", name="导出", exact=True).first.click(),
        "packageQc",
        out,
    ))

    # 4) 加工单附件：接口未部署到 dev，用 route 回一个 zip，只校验前端保存文件名
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zip_file:
        zip_file.writestr("1-demo-attachment.pdf", b"%PDF-1.4 demo")
    page.route(
        "**/wms/processingOrder/*/attachments/download*",
        lambda route: route.fulfill(status=200, body=buf.getvalue(), headers={"Content-Type": "application/zip"}),
    )
    _open(page, base, "/wms/processingOrder", ".erp-standard-page table tbody tr")
    order_no = ctx.vars.get("order_no", "JGD202611141003")
    page.get_by_placeholder("多个用逗号分隔").first.fill(order_no)
    page.locator(".erp-standard-page").get_by_role("button", name="搜索", exact=True).first.click()
    order_row = page.locator(".erp-standard-page table tbody tr", has_text=order_no).first
    order_row.wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(400)
    order_row.get_by_role("button", name="详情", exact=True).click()
    page.locator(".standard-modal-mask").first.wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(400)
    results.append(_capture(
        page,
        lambda: page.get_by_role("button", name="下载全部附件", exact=True).click(),
        "order",
        out,
    ))
    page.unroute("**/wms/processingOrder/*/attachments/download*")

    (out / "names.txt").write_text(
        "\n".join(f"{r['label']}\t{r['name']}\t{r['size']}\t{r['magic']}" for r in results),
        encoding="utf-8",
    )
    print(str(out))
