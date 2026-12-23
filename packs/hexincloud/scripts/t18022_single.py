"""T-18022 浏览器实操：A2/A3 单条创建加工计划回归。"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
import t18022_explore as ex  # noqa: E402
import t18022_actions as ac  # noqa: E402

import sys as _sys
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir

OUT_DIR = workspace_dir() / "browser" / "probes" / "t18022"
SINGLE = '[data-testid="order-processing-plan-dialog"]'
DIALOG = '[data-testid="batch-inner-processing-dialog"]'


def _write(name: str, data) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def single_regression(ctx) -> None:
    page = ctx.page
    ex.search_order(ctx)
    no = str(ctx.vars["order_nos"]).split(",")[0].strip()
    row = page.locator("table.order-table tbody tr", has_text=no).first
    row.wait_for(state="visible", timeout=15000)
    more = row.locator("button", has_text="更多").first
    more.click()
    page.wait_for_timeout(500)
    item = page.locator('[data-testid="order-create-processing-plan"]:visible').first
    item.wait_for(state="visible", timeout=10000)
    reqs = []
    resps = []
    page.on("request", lambda r: reqs.append({"url": r.url, "method": r.method,
                                              "body": r.post_data if "/processingPlan" in r.url and r.method == "POST" else None})
            if "/oms/order/processingPlan" in r.url else None)
    page.on("response", lambda r: resps.append({"url": r.url, "status": r.status, "body": r.json() if "/processingPlan" in r.url and r.request.method == "POST" else None})
            if "/oms/order/processingPlan" in r.url else None)
    item.click()
    dlg = page.locator(SINGLE)
    dlg.wait_for(state="visible", timeout=20000)
    # 等选项与商品明细加载
    deadline = time.time() + 20
    while time.time() < deadline:
        if dlg.locator(".plan-qty-input").count() and "loading" not in (dlg.get_attribute("class") or ""):
            break
        page.wait_for_timeout(300)
    page.wait_for_timeout(1500)
    initial = {
        "dialog_visible": dlg.count(),
        "dialog_text": dlg.inner_text()[:3000],
        "footer_buttons": dlg.locator(".standard-modal-footer button").all_inner_texts(),
        "mode_text": ac._field(dlg, "加工方式").inner_text().strip(),
        "factory_field_count": ac._field(dlg, "意向加工工厂").count(),
        "qty_inputs": dlg.locator(".plan-qty-input").count(),
        "qty_values": [x.input_value() for x in dlg.locator(".plan-qty-input").all()],
        "qty_editable": [x.is_editable() for x in dlg.locator(".plan-qty-input").all()],
        "options_requests": [r["url"] for r in reqs if "options" in r["url"]],
    }
    if initial["mode_text"] and "委外加工" not in initial["mode_text"]:
        raise AssertionError(f"单条弹窗默认加工方式异常: {initial['mode_text']}")
    if initial["factory_field_count"] < 1:
        raise AssertionError("单条弹窗委外模式未显示意向加工工厂")
    if not any(x in " ".join(initial["footer_buttons"]) for x in ("保存草稿",)):
        raise AssertionError(f"单条弹窗缺少保存草稿: {initial['footer_buttons']}")
    if initial["qty_inputs"] < 1 or not all(initial["qty_editable"]):
        raise AssertionError(f"单条弹窗数量不可编辑: {initial['qty_inputs']} {initial['qty_editable']}")

    # 切换库内加工
    ac._pick_select(page, dlg, "加工方式", "库内加工")
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    after_inner = {
        "mode_text": ac._field(dlg, "加工方式").inner_text().strip(),
        "factory_field_count": ac._field(dlg, "意向加工工厂").count(),
        "files_required_hint": "提交审核前至少上传 1 个附件" in dlg.inner_text(),
    }
    if after_inner["factory_field_count"] != 0:
        raise AssertionError("单条弹窗切换库内后仍显示工厂字段")

    ac._pick_select(page, dlg, "仓库", ctx.vars.get("warehouse") or "厦门普货仓")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    ac._pick_select(page, dlg, "加工类型", ctx.vars.get("type") or "印LOGO")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    ac._field(dlg, "加工备注").locator("input").first.fill(ctx.vars.get("remark") or "T18022A2单条回归")
    seller_text = ac._field(dlg, "业务员").inner_text().strip()
    page.wait_for_timeout(300)

    submit = dlg.locator(".standard-modal-footer .query-btn-primary").first
    submit.click()
    deadline = time.time() + 60
    while time.time() < deadline:
        if dlg.count() == 0:
            break
        page.wait_for_timeout(300)
    page.wait_for_timeout(1200)
    msgs = page.locator(".el-message").all_inner_texts()
    data = {
        "initial": initial,
        "after_inner": after_inner,
        "salesman_text": seller_text,
        "dialog_closed": dlg.count() == 0,
        "messages": msgs,
        "requests": reqs,
        "responses": resps,
    }
    _write("single_regression.json", data)
    if dlg.count() != 0:
        raise AssertionError(f"单条提交后弹窗未关闭: {msgs} {resps}")
    if not any("已提交" in m and "计划号" in m for m in msgs):
        raise AssertionError(f"单条提交未见成功提示: {msgs}")
    create_resps = [r for r in resps if r["url"].rstrip("/").endswith("/oms/order/processingPlan") and r["body"]]
    if not create_resps or (create_resps[-1]["body"] or {}).get("code") != 200:
        raise AssertionError(f"单条提交响应异常: {create_resps}")
    body = [r["body"] for r in reqs if r["body"] and r["url"].rstrip("/").endswith("/oms/order/processingPlan")]
    if not body or "batchEntry" in json.loads(body[-1]) or json.loads(body[-1]).get("mode") != "INNER":
        raise AssertionError(f"单条请求体异常: {body}")


def run(ctx) -> None:
    single_regression(ctx)
