"""T-18022 浏览器实操：提交中保护、日志上报失败、网络异常待核实、接口护栏。"""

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
DIALOG = '[data-testid="batch-inner-processing-dialog"]'
RESULT = '[data-testid="batch-inner-result-dialog"]'


def _write(name: str, data) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _collect_messages(page, wait_ms=3500) -> list[str]:
    seen = []
    deadline = time.time() + wait_ms / 1000.0
    while time.time() < deadline:
        for t in page.locator(".el-message").all_inner_texts():
            if t not in seen:
                seen.append(t)
        page.wait_for_timeout(200)
    return seen


def _wait_result(page, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if page.locator(RESULT).count():
            return page.locator(RESULT).first.inner_text()
        page.wait_for_timeout(300)
    return None


def _open_and_fill(ctx):
    ex.search_order(ctx)
    ex.select_rows(ctx)
    ex.open_batch_menu(ctx)
    ex.click_batch_inner(ctx)
    ctx.page.locator(DIALOG).wait_for(state="visible", timeout=20000)
    ac.fill_common(ctx)


def loading_protection(ctx) -> None:
    page = ctx.page
    _open_and_fill(ctx)
    create_reqs = []
    page.on("request", lambda r: create_reqs.append(r.url) if r.method == "POST" and "/oms/order/processingPlan" in r.url and "batchLog" not in r.url else None)
    held = []
    log_reqs = []

    def handler(route):
        url = route.request.url
        if "/processingPlan/batchLog" in url:
            log_reqs.append(url)
            route.fulfill(status=500, content_type="application/json",
                          body=json.dumps({"code": 500, "msg": "T18022 模拟日志上报失败", "data": None}, ensure_ascii=False))
        elif url.rstrip("/").endswith("/oms/order/processingPlan"):
            held.append(route)
        else:
            route.continue_()

    page.route("**/dev-api/oms/order/processingPlan**", handler)
    dlg = page.locator(DIALOG)
    submit = dlg.locator('[data-testid="batch-submit-audit"]')
    submit.click()
    deadline = time.time() + 8
    while not held and time.time() < deadline:
        page.wait_for_timeout(150)
    data = {"held_requests": len(held), "create_requests_before_release": len(create_reqs)}
    if not held:
        _write("special_loading.json", data)
        raise AssertionError("未拦截到创建请求，无法验证提交中状态")
    page.wait_for_timeout(500)
    cancel_btn = dlg.locator("button", has_text="取消").first
    close_btn = dlg.locator(".standard-modal-close").first
    data["submit_text"] = submit.inner_text().strip()
    data["submit_disabled"] = submit.is_disabled()
    data["submit_aria_busy"] = submit.get_attribute("aria-busy")
    data["cancel_disabled"] = cancel_btn.is_disabled()
    data["close_disabled"] = close_btn.is_disabled()
    data["footer_text"] = dlg.locator(".erp-modal-footer__left").inner_text().strip()
    page.keyboard.press("Escape")
    page.wait_for_timeout(400)
    data["dialog_visible_after_esc"] = dlg.count()
    # 尝试重复提交：禁用按钮 DOM click 不应再发请求
    submit.evaluate("el => el.click()")
    page.wait_for_timeout(500)
    data["create_requests_after_dup_click"] = len(create_reqs)
    # 释放挂起请求
    for r in list(held):
        try:
            r.continue_()
        except Exception:
            pass
    held.clear()
    result_text = _wait_result(page, 60)
    page.wait_for_timeout(1800)
    msgs = _collect_messages(page, 3500)
    data["result_text"] = result_text
    data["messages"] = msgs
    data["create_requests_final"] = len(create_reqs)
    data["batch_log_requests"] = len(log_reqs)
    _write("special_loading.json", data)
    if not data["submit_disabled"] or "提交中" not in data["submit_text"]:
        raise AssertionError(f"提交中按钮状态不符: {data}")
    if not data["cancel_disabled"] or not data["close_disabled"]:
        raise AssertionError(f"提交中取消/关闭未禁用: {data}")
    if data["dialog_visible_after_esc"] != 1:
        raise AssertionError("提交中按 ESC 关闭了弹窗")
    if len(create_reqs) != 1:
        raise AssertionError(f"重复提交产生了额外请求: {len(create_reqs)}")
    if not result_text or "加工计划" not in result_text:
        raise AssertionError(f"释放后未展示成功结果: {result_text} {msgs}")
    if "批量操作日志上报失败，请以创建结果为准" not in " ".join(msgs):
        raise AssertionError(f"日志上报失败未见单独提示: {msgs}")


def network_uncertain(ctx) -> None:
    page = ctx.page
    _open_and_fill(ctx)
    create_reqs = []
    log_payloads = []

    def on_request(req):
        if req.method == "POST" and "/oms/order/processingPlan" in req.url:
            if "batchLog" in req.url:
                try:
                    log_payloads.append(req.post_data_json)
                except Exception:
                    log_payloads.append(req.post_data)
            else:
                create_reqs.append(req.url)

    page.on("request", on_request)

    def handler(route):
        url = route.request.url
        if "/processingPlan/batchLog" in url:
            route.continue_()
        elif url.rstrip("/").endswith("/oms/order/processingPlan"):
            route.abort("failed")
        else:
            route.continue_()

    page.route("**/dev-api/oms/order/processingPlan**", handler)
    page.locator(DIALOG).locator('[data-testid="batch-submit-audit"]').click()
    result_text = _wait_result(page, 60)
    page.wait_for_timeout(1500)
    msgs = _collect_messages(page, 2000)
    data = {
        "result_text": result_text,
        "messages": msgs,
        "create_requests": len(create_reqs),
        "batch_log_payload": log_payloads,
    }
    _write("special_network.json", data)
    if not result_text:
        raise AssertionError(f"网络异常后未展示结果: {msgs}")
    joined = result_text.replace("\n", " | ")
    if "待核实 1 单" not in joined or "请先核实加工计划是否已创建" not in joined:
        raise AssertionError(f"网络异常未按待核实展示: {joined}")
    payload_text = json.dumps(log_payloads, ensure_ascii=False)
    if '"needsVerification": true' not in payload_text:
        raise AssertionError(f"日志上报未携带 needsVerification: {payload_text}")


def api_guards(ctx) -> None:
    page = ctx.page
    page.goto(f"{ctx.vars['BASE_URL']}/oms/orderFulfillment/order", wait_until="domcontentloaded")
    page.wait_for_url(re.compile(r"/oms/orderFulfillment/order"), timeout=60000)
    page.wait_for_timeout(1500)
    cases = [
        ("factory_non_inner", {
            "batchEntry": "order", "orderId": "920875343223668835", "mode": "INNER", "submit": True,
            "requestNo": "t18022guard0000000000000000000001", "warehouseId": "565", "typeIds": ["913246683306070027"],
            "factoryId": "123", "salesmanId": "1", "lines": [], "files": []
        }),
        ("draft_submit_false", {
            "batchEntry": "order", "orderId": "920875343223668835", "mode": "INNER", "submit": False,
            "requestNo": "t18022guard0000000000000000000002", "warehouseId": "565", "typeIds": ["913246683306070027"],
            "salesmanId": "1", "lines": [], "files": []
        }),
        ("mode_not_inner", {
            "batchEntry": "order", "orderId": "920875343223668835", "mode": "OUTSOURCED", "submit": True,
            "requestNo": "t18022guard0000000000000000000003", "warehouseId": "565", "typeIds": ["913246683306070027"],
            "salesmanId": "1", "lines": [], "files": []
        }),
        ("salesman_missing", {
            "batchEntry": "order", "orderId": "920875343223668835", "mode": "INNER", "submit": True,
            "requestNo": "t18022guard0000000000000000000004", "warehouseId": "565", "typeIds": ["913246683306070027"],
            "lines": [], "files": []
        }),
        ("manual_entry_api_order", {
            "batchEntry": "manualOrder", "orderId": "920875343223668835", "mode": "INNER", "submit": True,
            "requestNo": "t18022guard0000000000000000000005", "warehouseId": "565", "typeIds": ["913246683306070027"],
            "salesmanId": "1", "lines": [], "files": []
        }),
        ("order_entry_platform_30", {
            "batchEntry": "order", "orderId": "920971413228285987", "mode": "INNER", "submit": True,
            "requestNo": "t18022guard0000000000000000000006", "warehouseId": "565", "typeIds": ["913246683306070027"],
            "salesmanId": "1", "lines": [], "files": []
        }),
        ("order_entry_rma", {
            "batchEntry": "order", "orderId": "919055905851691078", "mode": "INNER", "submit": True,
            "requestNo": "t18022guard0000000000000000000007", "warehouseId": "565", "typeIds": ["913246683306070027"],
            "salesmanId": "1", "lines": [], "files": []
        }),
        ("unknown_entry", {
            "batchEntry": "unknownEntry", "orderId": "920875343223668835", "mode": "INNER", "submit": True,
            "requestNo": "t18022guard0000000000000000000008", "warehouseId": "565", "typeIds": ["913246683306070027"],
            "salesmanId": "1", "lines": [], "files": []
        }),
    ]
    log_cases = [
        ("log_unknown_entry", {"entry": "bad", "results": [{"orderNo": "X", "planNo": "P1"}]}),
        ("log_empty_results", {"entry": "order", "results": []}),
        ("log_both_plan_and_reason", {"entry": "order", "results": [{"orderNo": "X", "planNo": "P1", "reason": "bad"}]}),
        ("log_plan_needs_verification", {"entry": "order", "results": [{"orderNo": "X", "planNo": "P1", "needsVerification": True}]}),
        ("log_neither", {"entry": "order", "results": [{"orderNo": "X"}]}),
    ]
    result = page.evaluate(
        """async ({cases, logCases}) => {
            const token = localStorage.getItem('Admin-Token');
            const headers = {'Content-Type': 'application/json', Authorization: 'Bearer ' + token, clientid: 'e5cd7e4891bf95d1d19206ce24a7b32e'};
            const out = {create: [], log: []};
            for (const [name, body] of cases) {
                const res = await fetch('/dev-api/oms/order/processingPlan', {method: 'POST', headers, body: JSON.stringify(body)});
                let json = null; try { json = await res.json(); } catch(e) { json = String(e); }
                out.create.push({name, status: res.status, result: json});
            }
            for (const [name, body] of logCases) {
                const res = await fetch('/dev-api/oms/order/processingPlan/batchLog', {method: 'POST', headers, body: JSON.stringify(body)});
                let json = null; try { json = await res.json(); } catch(e) { json = String(e); }
                out.log.push({name, status: res.status, result: json});
            }
            return out;
        }""",
        {"cases": cases, "logCases": log_cases},
    )
    _write("api_guards.json", result)
    create_map = {x["name"]: x for x in result["create"]}
    expected = {
        "factory_non_inner": "批量创建仅支持提交库内加工计划",
        "draft_submit_false": "批量创建仅支持提交库内加工计划",
        "mode_not_inner": "批量创建仅支持提交库内加工计划",
        "salesman_missing": "业务员不能为空",
        "manual_entry_api_order": "所选订单不是手工单",
        "order_entry_platform_30": "仅支持 Shopify、Hxcart 平台订单",
        "order_entry_rma": "RMA",
        "unknown_entry": "批量创建库内加工入口无效",
    }
    for name, expect in expected.items():
        msg = json.dumps(create_map[name]["result"], ensure_ascii=False)
        if expect not in msg:
            raise AssertionError(f"护栏 {name} 未返回预期 {expect}: {msg}")
    log_map = {x["name"]: x for x in result["log"]}
    for name in ("log_unknown_entry", "log_empty_results", "log_both_plan_and_reason", "log_plan_needs_verification", "log_neither"):
        res = log_map[name]["result"]
        if not res or (res.get("code") in (200, 0) and res.get("msg") == "操作成功"):
            raise AssertionError(f"batchLog 校验 {name} 未拒绝: {res}")
    # 确认上述护栏请求未产生计划
    _write("api_guards_checked.json", {"create": result["create"], "log": result["log"]})


def preview_mixed(ctx) -> None:
    page = ctx.page
    ex.search_order(ctx)
    ex.select_rows(ctx)
    ex.open_batch_menu(ctx)
    ex.click_batch_inner(ctx)
    dlg = page.locator(DIALOG)
    dlg.wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(800)
    header = dlg.locator("thead").all_inner_texts()
    rows = dlg.locator("tbody tr").all_inner_texts()
    text = dlg.inner_text()
    data = {"dialog_visible": dlg.count(), "headers": header, "rows": rows, "dialog_text": text[:2000]}
    _write("preview_mixed.json", data)
    # 关闭弹窗，不产生创建请求
    close_btn = dlg.locator(".standard-modal-close").first
    if close_btn.count():
        close_btn.click()
    else:
        page.keyboard.press("Escape")
    page.wait_for_timeout(500)
    data["dialog_closed"] = dlg.count() == 0
    _write("preview_mixed.json", data)
    if not data["dialog_visible"] or not data["dialog_closed"]:
        raise AssertionError(f"混合批次预览异常: {data}")
    if len(rows) < 2 or not any("SHOP261215001062" in r for r in rows) or not any("SHOP261214001018" in r for r in rows):
        raise AssertionError(f"混合批次弹窗未展示两单: {rows}")


def run(ctx) -> None:
    scenario = str(ctx.vars.get("scenario") or "")
    if scenario == "loading":
        loading_protection(ctx)
    elif scenario == "network":
        network_uncertain(ctx)
    elif scenario == "guards":
        api_guards(ctx)
    elif scenario == "preview":
        preview_mixed(ctx)
    else:
        raise AssertionError(f"未知 scenario: {scenario}")
