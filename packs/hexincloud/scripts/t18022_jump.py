"""T-18022 浏览器实操：详情计划号跳转 WMS 加工计划详情与旧筛选清理。"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import sys as _sys
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir

OUT_DIR = workspace_dir() / "browser" / "probes" / "t18022"


def _write(name: str, data) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _wait(predicate, timeout=20.0, interval=0.3):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(interval)
    return False


def jump_and_check(ctx) -> None:
    page = ctx.page
    v = ctx.vars
    base = v["BASE_URL"]
    src_plan_no = v["plan_no"]
    order_no = v["order_no"]
    package_no = v["package_no"]
    data = {}

    list_urls = []
    page.on("response", lambda r: list_urls.append(r.url) if "/wms/processingPlan/list" in r.url and r.status == 200 else None)

    # 1. 打开 WMS 加工计划列表并设置旧筛选（SKU）
    with page.expect_response(lambda r: "/wms/processingPlan/list" in r.url and r.status == 200, timeout=60000) as first_resp:
        page.goto(f"{base}/wms/processingPlan", wait_until="domcontentloaded")
    page.wait_for_timeout(1200)
    sku_input = page.locator('label[data-query-field-key="sku"] input').first
    sku_input.wait_for(state="visible", timeout=20000)
    sku_input.fill("MT220075-BK1-M")
    with page.expect_response(lambda r: "/wms/processingPlan/list" in r.url and r.status == 200, timeout=30000) as old_resp:
        page.locator(".query-actions .query-btn-primary").first.click()
    page.wait_for_timeout(800)
    data["old_filter_url"] = old_resp.value.url
    data["wms_list_initial_url"] = first_resp.value.url

    # 2. 通过侧栏切到订单管理（保持 SPA 状态，WMS 页签缓存）
    sales_btn = page.get_by_role("button", name="销售", exact=True).first
    if sales_btn.count():
        sales_btn.click()
        page.wait_for_timeout(800)
    page.locator('button.submenu-node:has([title="订单管理"])').first.click()
    ok = _wait(lambda: "/oms/orderFulfillment/order" in page.url and page.locator('label[data-query-field-key="orderNo"] textarea').count() > 0, 45)
    if not ok:
        try:
            page.wait_for_selector('label[data-query-field-key="orderNo"] textarea', timeout=30000)
            ok = True
        except Exception:
            ok = False
    data["navigated_to_order_list"] = ok
    if not ok:
        raise AssertionError(f"未能切到订单管理: {page.url}")
    field = page.locator('label[data-query-field-key="orderNo"] textarea').first
    with page.expect_response(lambda r: "/oms/order/list" in r.url and r.status == 200, timeout=30000):
        field.fill(order_no)
        page.locator(".query-actions .query-btn-primary").first.click()
    page.wait_for_timeout(800)
    # 3. 打开订单详情
    row = page.locator("table.order-table tbody tr", has_text=order_no).first
    row.wait_for(state="visible", timeout=15000)
    link = row.locator("button.table-link-primary, button.table-link").filter(has_text=order_no)
    if link.count():
        link.first.click()
    elif row.locator("button.erp-doc-no__link").count():
        row.locator("button.erp-doc-no__link").first.click()
    else:
        row.get_by_text(order_no, exact=True).first.click()
    ok = _wait(lambda: any("包裹编号" in (h or "") for h in page.locator("table.detail-table thead").all_inner_texts()), 20)
    data["order_detail_opened"] = ok
    data["order_detail_url"] = page.url
    if not ok:
        raise AssertionError("未打开订单详情或包裹表未加载")
    page.wait_for_timeout(1500)

    # 4. 定位包裹行并点击计划号
    pkg_row = page.locator("table.detail-table tbody tr", has_text=package_no).first
    pkg_row.wait_for(state="visible", timeout=15000)
    cell = pkg_row.locator("td.is-doc-no").first
    data["plan_cell_text"] = cell.inner_text()
    data["before_click_url"] = page.url
    before_list_count = len(list_urls)
    with page.expect_response(lambda r: "/wms/processingPlan/list" in r.url and r.status == 200, timeout=30000) as new_resp:
        cell.get_by_text(src_plan_no, exact=True).first.click()
    page.wait_for_timeout(1500)
    new_list_url = new_resp.value.url
    data["jump_list_url"] = new_list_url
    data["jump_url"] = page.url
    data["jump_url_has_plan"] = "/wms/processingPlan" in page.url
    plan_input = page.locator('label[data-query-field-key="planNo"] input').first
    sku_input2 = page.locator('label[data-query-field-key="sku"] input').first
    data["plan_input_value"] = plan_input.input_value() if plan_input.count() else None
    data["sku_input_value"] = sku_input2.input_value() if sku_input2.count() else None
    # 5. 详情弹窗
    modal_ok = _wait(lambda: page.locator(".standard-modal:visible").count() > 0 and src_plan_no in page.locator(".standard-modal:visible").first.inner_text(), 15)
    data["detail_modal_opened"] = modal_ok
    if modal_ok:
        modal_text = page.locator(".standard-modal:visible").first.inner_text()
        data["detail_modal_text"] = modal_text[:2500]
        if v.get("expect_attachment"):
            data["attachment_visible"] = v["expect_attachment"] in modal_text
    _write("jump_check.json", data)
    if not data["jump_url_has_plan"]:
        raise AssertionError(f"未跳到 WMS 加工计划页: {data}")
    if "planNo=" not in new_list_url or src_plan_no not in new_list_url:
        raise AssertionError(f"跳转后列表请求未带目标计划号: {new_list_url}")
    if "sku=" in new_list_url:
        raise AssertionError(f"跳转后列表请求仍带旧 SKU 筛选: {new_list_url}")
    if not modal_ok:
        raise AssertionError(f"未自动打开计划详情: {data}")
