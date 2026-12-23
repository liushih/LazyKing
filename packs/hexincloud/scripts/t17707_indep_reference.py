"""T-17707 independent UI verification: related order reference jumping."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from t17707_indep_common import (
    Harness, add_result, save_results, rows_of, total_of, OUT_DIR,
    ORDER_IN_PATH, ORDER_OUT_PATH, OTHER_OUT_PATH,
)


def req_json(resp):
    try:
        return resp.json()
    except Exception:
        return {"_raw": resp.text()[:500]}


def ok_payload(payload):
    return isinstance(payload, dict) and payload.get("code") in (200, 0)


class RefUi:
    def __init__(self, h):
        self.h = h
        self.page = h.page
        self.responses = []
        self.page.on("response", self._on_resp)

    def _on_resp(self, resp):
        try:
            path = resp.url.split("://", 1)[1].split("/", 1)[1].split("?", 1)[0] if "://" in resp.url else resp.url
            if any(x in path for x in [
                "/wms/orderIn/list", "/wms/orderOut/list", "/wms/otherOut/list",
                "/wms/inventoryCount/reference", "/wms/inventoryCount/",
                "/wms/annualInventoryCount/workbench/reference",
                "/wms/annualInventoryCount/workbench/tasks/",
                "/wms/orderOut/", "/wms/orderIn/", "/wms/otherOut/",
            ]):
                payload = None
                try:
                    payload = resp.json()
                except Exception:
                    payload = None
                self.responses.append({
                    "method": resp.request.method,
                    "path": "/" + path,
                    "url": resp.url,
                    "status": resp.status,
                    "code": payload.get("code") if isinstance(payload, dict) else None,
                    "msg": payload.get("msg") if isinstance(payload, dict) else None,
                    "payload": payload,
                })
        except Exception:
            pass

    def clear(self):
        self.responses = []

    def last(self, path_substr, method=None):
        for r in reversed(self.responses):
            if path_substr in r["path"] and (method is None or r["method"] == method):
                return r
        return None

    def wait_path(self, substr, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if substr in self.page.url:
                return True
            self.page.wait_for_timeout(100)
        return False

    def wait_path_not(self, substr, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if substr not in self.page.url:
                return True
            self.page.wait_for_timeout(100)
        return False

    def shot(self, name):
        os.makedirs(OUT_DIR, exist_ok=True)
        path = os.path.join(OUT_DIR, name + ".png")
        self.page.screenshot(path=path, full_page=False)
        return path

    def wait_message(self, substr=None, timeout=5000):
        deadline = time.monotonic() + timeout
        seen = []
        while time.monotonic() < deadline:
            for el in self.page.locator(".el-message:visible, .el-message-box:visible").all():
                try:
                    t = (el.inner_text() or "").strip()
                    if t:
                        seen.append(t)
                        if substr is None or substr in t:
                            return t
                except Exception:
                    pass
            self.page.wait_for_timeout(100)
        return seen[-1] if seen else None


def search_and_open_row(ui, path, placeholder, value, row_substr, list_api):
    page = ui.page
    ui.clear()
    page.goto(ui.h.base + path, wait_until="domcontentloaded")
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and not ui.responses:
        page.wait_for_timeout(150)
    page.wait_for_timeout(400)
    inp = page.get_by_placeholder(placeholder).first
    inp.wait_for(state="visible", timeout=15000)
    inp.fill(value)
    # trigger search via Enter
    with page.expect_response(lambda r: list_api in r.url, timeout=15000) as info:
        inp.press("Enter")
    payload = req_json(info.value)
    page.wait_for_timeout(500)
    row = page.locator("table tbody tr").filter(has_text=row_substr).first
    row.wait_for(state="visible", timeout=15000)
    return info.value, payload, row


def run(ctx):
    h = Harness(ctx)
    ui = RefUi(h)
    page = h.page
    results = []
    extra = {}
    shots = {}

    # ---------- direct reference API negative/positive ----------
    r_daily_hx = h.api("GET", "/wms/inventoryCount/reference", params={"countNo": "IC202612161006"})
    add_result(results, "ref.api.daily_hx_reference_ok",
               ok_payload(r_daily_hx["payload"]) and bool(r_daily_hx["payload"].get("data")),
               {"code": r_daily_hx["code"], "msg": r_daily_hx["msg"], "data": r_daily_hx["payload"].get("data")})
    for label, value, expected_ok in [
        ("daily_nonexistent", "IC000000000000", False),
        ("daily_similar_prefix", "IC20261215100", False),
        ("daily_comma", "IC202612151003,IC202612161006", False),
        ("daily_blank", "  ", False),
    ]:
        r = h.api("GET", "/wms/inventoryCount/reference", params={"countNo": value})
        passed = ok_payload(r["payload"]) if expected_ok else not ok_payload(r["payload"])
        add_result(results, f"ref.api.{label}", passed,
                   {"code": r["code"], "msg": r["msg"], "data": r["payload"].get("data") if isinstance(r["payload"], dict) else None})
    # no-token check (do not log token)
    try:
        resp = page.request.fetch(h.base + "/dev-api/wms/inventoryCount/reference?countNo=IC202612151003", method="GET",
                                  headers={"Content-Type": "application/json;charset=utf-8", "clientid": h.client_id})
        try:
            j = resp.json()
        except Exception:
            j = {}
        add_result(results, "ref.api.no_token_rejected", resp.status in (401, 403) or j.get("code") in (401, 403),
                   {"http": resp.status, "code": j.get("code")})
    except Exception as exc:
        add_result(results, "ref.api.no_token_rejected", False, {"error": str(exc)})

    # ---------- orderIn list: daily normal + hx + annual normal + annual hx ----------
    order_in_cases = [
        ("daily_normal", "WRA26121401009", "IC202610281036", "/wms/inventoryCountChild/detail", False),
        ("daily_hx", "WRA26121501003", "IC202612151003", "/wms/inventoryCountChild/detail", True),
        ("annual_normal", "WRA26121101001", "YC910780701975191640", "/wms/annualInventoryCountChild/detail", False),
        ("annual_hx", "WRA26121001021", "YC918824772782161975", "/wms/annualInventoryCountChild/detail", True),
    ]
    for label, in_no, relation_no, expected_path, hx in order_in_cases:
        try:
            ui.clear()
            ui.goto_order_in_context = True
            list_resp, list_payload, row = search_and_open_row(ui, ORDER_IN_PATH, "请输入入库单号", in_no, in_no, "/wms/orderIn/list")
            relation = row.get_by_text(relation_no, exact=True).first
            add_result(results, f"ui.orderIn.{label}.row_relation_clickable",
                       relation.count() > 0 and relation.is_visible(),
                       {"in_no": in_no, "relation": relation_no})
            ui.clear()
            expected_ref = "/wms/annualInventoryCount/workbench/reference" if expected_path.endswith("annualInventoryCountChild/detail") else "/wms/inventoryCount/reference"
            with page.expect_response(lambda r, er=expected_ref: er in r.url, timeout=20000) as info:
                relation.click()
            ref_resp = info.value
            ref_payload = req_json(ref_resp)
            navigated = ui.wait_path(expected_path, timeout=15)
            page.wait_for_timeout(1000)
            body = page.locator("body").inner_text()
            contains_no = relation_no in body
            detail_resp = ui.last("/workbench/tasks/" if expected_path.endswith("annualInventoryCountChild/detail") else "/wms/inventoryCount/")
            add_result(results, f"ui.orderIn.{label}.opens_detail",
                       ok_payload(ref_payload) and navigated and contains_no,
                       {"ref_code": ref_payload.get("code"), "ref_url": ref_resp.url,
                        "url": page.url, "navigated": navigated, "contains_no": contains_no,
                        "body_head": body[:300]})
            shots[f"orderIn_{label}_detail"] = ui.shot(f"ui_ref_orderIn_{label}_detail")
            # return button and query state preservation (test on first daily_normal)
            if label == "daily_normal":
                back = page.locator("button:visible").filter(has_text="返回").first
                with page.expect_response(lambda r: "/wms/orderIn/list" in r.url, timeout=15000) as binfo:
                    back.click()
                page.wait_for_timeout(600)
                returned = ui.wait_path("/wms/inbound/orderIn", timeout=10)
                inp = page.get_by_placeholder("请输入入库单号").first
                preserved = inp.count() > 0 and inp.input_value() == in_no
                row_back = page.locator("table tbody tr").filter(has_text=in_no).first
                add_result(results, "ui.orderIn.daily_normal.return_preserves_query",
                           returned and preserved and row_back.count() > 0,
                           {"url": page.url, "input_value": inp.input_value() if inp.count() else None,
                            "row_visible": row_back.count() > 0})
        except Exception as exc:
            add_result(results, f"ui.orderIn.{label}.exception", False, {"error": str(exc), "url": page.url})

    # ---------- orderIn row detail dialog relation link ----------
    for label, in_no, relation_no, expected_path in [
        ("daily_hx_dialog", "WRA26121501003", "IC202612151003", "/wms/inventoryCountChild/detail"),
        ("annual_hx_dialog", "WRA26121001021", "YC918824772782161975", "/wms/annualInventoryCountChild/detail"),
    ]:
        try:
            list_resp, list_payload, row = search_and_open_row(ui, ORDER_IN_PATH, "请输入入库单号", in_no, in_no, "/wms/orderIn/list")
            detail_btn = row.locator("button.erp-doc-no__link:visible").filter(has_text=in_no).first
            detail_btn.click()
            dialog = page.locator(".order-in-detail-modal:visible").first
            dialog.wait_for(state="visible", timeout=10000)
            page.wait_for_timeout(800)
            rel = dialog.locator("button.table-link-primary:visible").filter(has_text=relation_no).first
            if rel.count() == 0:
                rel = dialog.get_by_text(relation_no, exact=True).first
            add_result(results, f"ui.orderIn.{label}.dialog_relation_visible",
                       rel.count() > 0 and rel.is_visible(), {"in_no": in_no, "relation": relation_no})
            ui.clear()
            expected_ref = "/wms/annualInventoryCount/workbench/reference" if expected_path.endswith("annualInventoryCountChild/detail") else "/wms/inventoryCount/reference"
            with page.expect_response(lambda r, er=expected_ref: er in r.url, timeout=20000) as info:
                rel.click()
            ref_payload = req_json(info.value)
            navigated = ui.wait_path(expected_path, timeout=15)
            page.wait_for_timeout(800)
            add_result(results, f"ui.orderIn.{label}.dialog_opens_detail",
                       ok_payload(ref_payload) and navigated and relation_no in page.locator("body").inner_text(),
                       {"ref_code": ref_payload.get("code"), "url": page.url, "navigated": navigated})
        except Exception as exc:
            add_result(results, f"ui.orderIn.{label}.exception", False, {"error": str(exc), "url": page.url})

    # ---------- orderOut list/detail: daily hx, annual hx ----------
    order_out_cases = [
        ("daily_hx_list", "WOA2026121601004", "IC202612161007", "/wms/inventoryCountChild/detail"),
        ("annual_hx_list", "WOA2026121001001", "YC918672423946178636", "/wms/annualInventoryCountChild/detail"),
        ("daily_normal_detail", "WOA2026121601001", "IC202611201003", "/wms/inventoryCountChild/detail"),
        ("annual_hx_detail", "WOA2026121001001", "YC918672423946178636", "/wms/annualInventoryCountChild/detail"),
    ]
    for label, out_no, relation_no, expected_path in order_out_cases:
        try:
            list_resp, list_payload, row = search_and_open_row(ui, ORDER_OUT_PATH, "请输入出库单号", out_no, out_no, "/wms/orderOut/list")
            # For *_detail cases, open detail dialog via outNo link instead of relation directly
            if label.endswith("_detail"):
                out_link = row.get_by_text(out_no, exact=True).first
                with page.expect_response(lambda r: "/wms/orderOut/" in r.url or "getOrderOut" in r.url or "/orderOut/" in r.url, timeout=15000):
                    out_link.click()
                page.wait_for_timeout(700)
                dialog = page.locator(".el-dialog:visible, .standard-modal:visible, .order-out-detail-modal:visible").filter(has_text="关联单号").first
                if dialog.count() == 0:
                    dialog = page.locator("body")
                rel = dialog.locator("button.link-btn:visible").filter(has_text=relation_no).first
                if rel.count() == 0:
                    rel = dialog.get_by_text(relation_no, exact=True).first
            else:
                rel = row.get_by_text(relation_no, exact=True).first
            add_result(results, f"ui.orderOut.{label}.relation_visible",
                       rel.count() > 0 and rel.is_visible(), {"out_no": out_no, "relation": relation_no})
            ui.clear()
            expected_ref = "/wms/annualInventoryCount/workbench/reference" if expected_path.endswith("annualInventoryCountChild/detail") else "/wms/inventoryCount/reference"
            with page.expect_response(lambda r, er=expected_ref: er in r.url, timeout=20000) as info:
                rel.click()
            ref_resp = info.value
            ref_payload = req_json(ref_resp)
            navigated = ui.wait_path(expected_path, timeout=15)
            page.wait_for_timeout(1000)
            body = page.locator("body").inner_text()
            contains_no = relation_no in body
            add_result(results, f"ui.orderOut.{label}.opens_detail",
                       ok_payload(ref_payload) and navigated and contains_no,
                       {"ref_code": ref_payload.get("code"), "ref_url": ref_resp.url, "url": page.url,
                        "navigated": navigated, "contains_no": contains_no, "body_head": body[:250]})
            shots[f"orderOut_{label}_detail"] = ui.shot(f"ui_ref_orderOut_{label}_detail")
        except Exception as exc:
            add_result(results, f"ui.orderOut.{label}.exception", False, {"error": str(exc), "url": page.url})

    # ---------- otherOut list/detail: daily works, annual YC likely fails ----------
    other_out_cases = [
        ("daily_hx_list", "WOA2026121601003", "IC202612161006", True, False),
        ("daily_normal_list", "WOA2026121601001", "IC202611201003", True, False),
        ("annual_hx_list", "WOA2026121001001", "YC918672423946178636", False, False),
        ("annual_hx_detail", "WOA2026121001001", "YC918672423946178636", False, True),
        ("daily_hx_detail", "WOA2026121601003", "IC202612161006", True, True),
    ]
    bug_evidence = []
    for label, out_no, relation_no, expect_success, via_detail in other_out_cases:
        try:
            page.goto(h.base + OTHER_OUT_PATH, wait_until="domcontentloaded")
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and not ui.responses:
                page.wait_for_timeout(150)
            page.wait_for_timeout(500)
            # search by outNo field
            out_input = page.locator("[data-query-field-key='outNo']:visible input").first
            if out_input.count() == 0:
                out_input = page.get_by_placeholder("精确查询").first
            out_input.fill(out_no)
            with page.expect_response(lambda r: "/otherOut/list" in r.url or "/otherOut/" in r.url, timeout=15000) as info:
                page.locator(".query-btn-primary:visible").last.click()
            page.wait_for_timeout(500)
            row = page.locator("table tbody tr").filter(has_text=out_no).first
            row.wait_for(state="visible", timeout=15000)
            if via_detail:
                out_link = row.get_by_text(out_no, exact=True).first
                out_link.click()
                page.wait_for_timeout(1000)
                ui.wait_path("/otherOutChild/detail", timeout=10)
                page.locator(".other-out-detail-shell").wait_for(state="visible", timeout=10000)
                page.wait_for_timeout(800)
                add_result(results, f"ui.otherOut.{label}.detail_open",
                           relation_no in page.locator("body").inner_text(),
                           {"url": page.url, "body_head": page.locator("body").inner_text()[:200]})
                rel = page.locator(".source-no-link:visible").first
                rel_text = (rel.inner_text() or "").strip() if rel.count() else None
                add_result(results, f"ui.otherOut.{label}.source_link_present",
                           rel.count() > 0 and rel_text == relation_no,
                           {"rel_text": rel_text, "expected": relation_no})
            else:
                rel = row.get_by_text(relation_no, exact=True).first
                if rel.count() == 0:
                    rel = row.locator("td").filter(has_text=relation_no).first
                add_result(results, f"ui.otherOut.{label}.source_visible",
                           relation_no in row.inner_text(),
                           {"row_text": row.inner_text()[:300]})
            ui.clear()
            if expect_success:
                expected_ref = "/wms/inventoryCount/reference"
                with page.expect_response(lambda r, er=expected_ref: er in r.url, timeout=20000) as rinfo:
                    rel.click()
                ref_resp = rinfo.value
                ref_payload = req_json(ref_resp)
                navigated = ui.wait_path("/wms/inventoryCountChild/detail", timeout=12)
                page.wait_for_timeout(1000)
                body = page.locator("body").inner_text()
                add_result(results, f"ui.otherOut.{label}.opens_daily_detail",
                           ok_payload(ref_payload) and navigated and relation_no in body,
                           {"ref_code": ref_payload.get("code"), "ref_url": ref_resp.url,
                            "url": page.url, "navigated": navigated, "contains_no": relation_no in body,
                            "body_head": body[:220]})
                shots[f"otherOut_{label}_detail"] = ui.shot(f"ui_ref_otherOut_{label}_detail")
            else:
                # capture response / URL / toast after click
                ui.clear()
                rel.click()
                page.wait_for_timeout(1500)
                ref = None
                for r in ui.responses:
                    if "/wms/inventoryCount/reference" in r["path"]:
                        ref = r
                body = page.locator("body").inner_text()
                msg = ui.wait_message(None, timeout=1500)
                navigated_annual = "/wms/annualInventoryCountChild/detail" in page.url
                navigated_daily = "/wms/inventoryCountChild/detail" in page.url
                add_result(results, f"ui.otherOut.{label}.should_open_annual_detail",
                           navigated_annual and relation_no in body,
                           {"url": page.url, "navigated_annual": navigated_annual, "navigated_daily": navigated_daily,
                            "ref_response": {"path": ref["path"] if ref else None, "code": ref["code"] if ref else None,
                                             "msg": ref["msg"] if ref else None, "http": ref["status"] if ref else None},
                            "toast": msg, "body_head": body[:220]})
                shots[f"otherOut_{label}_bug"] = ui.shot(f"ui_ref_otherOut_{label}_bug")
                bug_evidence.append({
                    "case": label, "out_no": out_no, "relation_no": relation_no, "via_detail": via_detail,
                    "url": page.url, "toast": msg,
                    "ref_response": {"path": ref["path"] if ref else None, "code": ref["code"] if ref else None,
                                     "msg": ref["msg"] if ref else None, "http": ref["status"] if ref else None},
                    "screenshot": shots.get(f"otherOut_{label}_bug"),
                    "requests": [{"method": x["method"], "path": x["path"], "url": x["url"], "code": x["code"], "msg": x["msg"]}
                                 for x in ui.responses[-6:]],
                })
        except Exception as exc:
            add_result(results, f"ui.otherOut.{label}.exception", False, {"error": str(exc), "url": page.url})
            shots[f"otherOut_{label}_exception"] = ui.shot(f"ui_ref_otherOut_{label}_exception")

    # otherOut normal annual record detail direct check (source=YC..., old order not in default date list)
    try:
        page.goto(h.base + "/otherOutChild/detail?id=906428340204888142&from=/wms/outbound/otherOut", wait_until="domcontentloaded")
        page.locator(".other-out-detail-shell").wait_for(state="visible", timeout=15000)
        page.wait_for_timeout(1000)
        rel = page.locator(".source-no-link:visible").first
        rel_text = (rel.inner_text() or "").strip() if rel.count() else None
        add_result(results, "ui.otherOut.annual_normal_detail.source_link_present",
                   rel.count() > 0 and rel_text == "YC905997910569889889",
                   {"rel_text": rel_text, "url": page.url})
        ui.clear()
        rel.click()
        page.wait_for_timeout(1500)
        ref = next((r for r in ui.responses if "/wms/inventoryCount/reference" in r["path"]), None)
        msg = ui.wait_message(None, timeout=1500)
        add_result(results, "ui.otherOut.annual_normal_detail.should_open_annual_detail",
                   "/wms/annualInventoryCountChild/detail" in page.url,
                   {"url": page.url, "toast": msg,
                    "ref_response": {"path": ref["path"] if ref else None, "code": ref["code"] if ref else None,
                                     "msg": ref["msg"] if ref else None},
                    "screenshot": ui.shot("ui_ref_otherOut_annual_normal_detail_bug")})
        bug_evidence.append({
            "case": "annual_normal_detail", "out_no": "WOA2026110601001", "relation_no": "YC905997910569889889",
            "via_detail": True, "url": page.url, "toast": msg,
            "ref_response": {"path": ref["path"] if ref else None, "code": ref["code"] if ref else None, "msg": ref["msg"] if ref else None},
            "screenshot": os.path.join(OUT_DIR, "ui_ref_otherOut_annual_normal_detail_bug.png"),
        })
    except Exception as exc:
        add_result(results, "ui.otherOut.annual_normal_detail.exception", False, {"error": str(exc), "url": page.url})

    extra["otherOut_annual_bug_evidence"] = bug_evidence

    path, summary = save_results("reference", results, {"extra": extra, "screenshots": shots})
    print("RESULT_FILE", path)
    print("SUMMARY", summary["total"], summary["passed"], summary["failed"])
    for f in summary["failures"]:
        print("FAIL", f["name"], json.dumps(f["detail"], ensure_ascii=False)[:1000])
    print("BUG_EVIDENCE", json.dumps(bug_evidence, ensure_ascii=False)[:2500])
    return {"file": path, "passed": summary["passed"], "failed": summary["failed"], "total": summary["total"]}
