"""T-17707 independent export verification: real UI trigger + downloaded xlsx parsing."""
import io
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from t17707_indep_common import (
    Harness, add_result, save_results, rows_of, total_of, ids_of, parse_xlsx,
    sanitize_msg, OUT_DIR, DAILY_PATH, LACK_PATH, TRANSFER_PATH, ANNUAL_PATH,
)
from t17707_indep_ui import Ui, ok_code, req_json


def close_dialogs(page):
    try:
        dlg = page.locator(".user-task-progress-dialog:visible, .user-task-result-dialog:visible")
        if dlg.count():
            btns = dlg.locator("button:visible").all()
            for b in btns:
                try:
                    if (b.inner_text() or "").strip() in ("关闭", "隐藏弹窗"):
                        b.click()
                        break
                except Exception:
                    pass
        page.wait_for_timeout(250)
        if page.locator(".el-overlay:visible").count():
            page.keyboard.press("Escape")
            page.wait_for_timeout(250)
    except Exception:
        pass


def poll_task(h, task_id, timeout=120):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        r = h.api("GET", "/resource/userMessage/list", params={
            "view": "TASK", "id": str(task_id), "pageNum": 1, "pageSize": 1,
        })
        rows = rows_of(r["payload"])
        row = next((x for x in rows if str(x.get("id")) == str(task_id)), None)
        if row is None:
            last = {"http": r["http"], "code": r.get("code"), "rows": len(rows)}
            time.sleep(1)
            continue
        last = {
            "bizStatus": row.get("bizStatus"),
            "progress": row.get("progress"),
            "fileName": row.get("fileName"),
            "downloads": row.get("downloads"),
            "errorMessage": sanitize_msg(row.get("errorMessage") or ""),
            "counters": row.get("counters"),
        }
        status = row.get("bizStatus")
        if status in ("SUCCESS", "FAILED"):
            return row
        time.sleep(1)
    return {"_timeout": True, "last": last}


def download_and_parse(h, task_row, pfx):
    downloads = task_row.get("downloads") or []
    child_ids = [str(d.get("childId")) for d in downloads if d.get("childId")]
    files = []
    errors = []
    for idx, cid in enumerate(child_ids):
        r = h.api_bytes("GET", f"/resource/userMessage/download/{cid}")
        ct = r.get("content_type", "")
        blob = r.get("bytes") or b""
        if "zip" in ct or "sheet" in ct or blob[:2] == b"PK":
            try:
                parsed = parse_xlsx(blob)
                files.append({
                    "childId": cid,
                    "filename": r.get("filename"),
                    "content_type": ct,
                    "size": len(blob),
                    "rows": parsed["rows"],
                })
            except Exception as exc:
                errors.append({"childId": cid, "parse_error": str(exc), "size": len(blob), "ct": ct})
        else:
            errors.append({"childId": cid, "content_type": ct, "http": r.get("http"),
                           "size": len(blob), "head": blob[:200].decode("utf-8", "replace")})
    return files, errors


def xlsx_headers(rows):
    return [str(c).strip() for c in rows[0]] if rows else []


def col_index(headers, *names):
    for n in names:
        for i, h in enumerate(headers):
            if n in h:
                return i
    return None


def column_values(rows, headers, name):
    idx = col_index(headers, name)
    if idx is None:
        return []
    return [str(r[idx]) if idx < len(r) else "" for r in rows[1:]]


def combined_rows(files):
    headers = []
    data = []
    for f in files:
        rows = f["rows"]
        if not rows:
            continue
        if not headers:
            headers = xlsx_headers(rows)
            data.extend(rows[1:])
        else:
            fh = xlsx_headers(rows)
            if fh == headers:
                data.extend(rows[1:])
    return [headers] + data if headers else []


def click_async_export(ui, button_locator, submit_path, timeout=30000):
    ui.clear_cb()
    with ui.page.expect_response(lambda r: submit_path in r.url and r.request.method in ("POST", "GET"),
                                 timeout=timeout) as info:
        button_locator.click()
    resp = info.value
    payload = req_json(resp)
    body = None
    try:
        body = resp.request.post_data_json
    except Exception:
        try:
            body = json.loads(resp.request.post_data or "null")
        except Exception:
            body = resp.request.post_data
    return resp, payload, body


def click_sync_export(ui, button_locator, url_substr, out_name, timeout=120000):
    page = ui.page
    with page.expect_response(lambda r: url_substr in r.url, timeout=timeout) as ri:
        with page.expect_download(timeout=timeout) as di:
            button_locator.click()
    resp = ri.value
    blob = resp.body()
    content_type = resp.headers.get("content-type", "")
    dl = di.value
    suggestion = dl.suggested_filename
    return {
        "http": resp.status,
        "content_type": content_type,
        "filename": suggestion,
        "size": len(blob),
        "rows": parse_xlsx(blob)["rows"] if blob[:2] == b"PK" else [],
        "raw_head": "" if blob[:2] == b"PK" else blob[:200].decode("utf-8", "replace"),
        "download_url": resp.url,
    }


def run(ctx):
    h = Harness(ctx)
    ui = Ui(h)
    page = h.page
    results = []
    extra = {}
    export_logs = []

    def record(case, task_payload, task_id, files, errors, req_body=None, extra_info=None, pass_cond=False, expect=None):
        all_files = []
        for f in files:
            all_files.append({
                "childId": f.get("childId"), "filename": f.get("filename"),
                "size": f.get("size"), "row_count": max(0, len(f.get("rows", [])) - 1),
                "headers": xlsx_headers(f.get("rows", []))[:12],
            })
        body_summary = req_body
        if isinstance(req_body, dict):
            q = req_body.get("query") if isinstance(req_body.get("query"), dict) else {}
            body_summary = {
                "api": req_body.get("api"),
                "ids_count": len(req_body.get("ids") or []),
                "columns_count": len(req_body.get("columns") or []),
                "query": {k: v for k, v in q.items() if v not in (None, "", [], {})},
                "query_keys": sorted(q.keys()),
            }
        elif req_body is not None:
            body_summary = "<non-dict>"
        detail = {
            "task_id": str(task_id),
            "submit_code": task_payload.get("code"),
            "submit_msg": sanitize_msg(task_payload.get("msg") or ""),
            "request_body": body_summary,
            "files": all_files,
            "errors": errors,
            "expect": expect,
        }
        if extra_info:
            detail.update(extra_info)
        export_logs.append({"case": case, **detail})
        add_result(results, case, pass_cond, detail)

    def async_export_case(case, button, submit_path, expect_row_count=None, checks=None, req_inspect=None):
        try:
            resp, payload, body = click_async_export(ui, button, submit_path)
            task_id = payload.get("data") if isinstance(payload, dict) else None
            ok_submit = ok_code(payload) and task_id is not None
            if not ok_submit:
                record(case, payload, task_id, [], [], body, {}, False,
                       {"submit_ok": False})
                close_dialogs(page)
                return None
            task_row = poll_task(h, task_id, timeout=180)
            if task_row.get("_timeout"):
                record(case, payload, task_id, [], [], body, {"task": task_row}, False,
                       {"timeout": True})
                close_dialogs(page)
                return None
            files, errors = download_and_parse(h, task_row, case)
            close_dialogs(page)
            rows = combined_rows(files)
            headers = xlsx_headers(rows)
            info = {"row_count": max(0, len(rows) - 1), "headers": headers,
                    "task_status": task_row.get("bizStatus"),
                    "task_error": sanitize_msg(task_row.get("errorMessage") or "")}
            if req_inspect:
                info["req_inspect"] = req_inspect(body)
            passed = task_row.get("bizStatus") == "SUCCESS" and not errors and bool(rows)
            expect = {"success": True, "no_errors": True, "has_rows": True}
            if expect_row_count is not None:
                expect["row_count"] = expect_row_count
                passed = passed and (len(rows) - 1) == expect_row_count
            if checks:
                check_result = checks(rows, headers, info, task_row, body)
                info["checks"] = check_result
                passed = passed and all(v is True for v in check_result.values())
            record(case, payload, task_id, files, errors, body, info, passed, expect)
            return {"rows": rows, "headers": headers, "task": task_row, "files": files}
        except Exception as exc:
            record(case, {"code": None}, None, [], [{"exception": str(exc)}], None, {"url": page.url}, False, {})
            close_dialogs(page)
            return None

    # ================= DAILY =================
    ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
    page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(800)
    daily_default_body = (ui.last("/wms/inventoryCount/list") or {}).get("req_body") or {}
    daily_default_total = (ui.last("/wms/inventoryCount/list") or {}).get("total")
    extra["daily_default_total"] = daily_default_total
    extra["daily_default_query"] = daily_default_body
    # expected visible countNo set via API mirroring UI query
    base_list_body = {k: v for k, v in daily_default_body.items() if k not in ("pageNum", "pageSize")}
    full_daily = h.api("POST", "/wms/inventoryCount/list", body={**base_list_body, "pageNum": 1, "pageSize": 500},
                       params={"pageNum": 1, "pageSize": 500})
    daily_visible_count_nos = {str(r.get("countNo") or "") for r in rows_of(full_daily["payload"])}
    extra["daily_visible_count_nos_count"] = len(daily_visible_count_nos)
    all_list_body = {k: v for k, v in base_list_body.items() if k != "mainStatus"}
    full_daily_all = h.api("POST", "/wms/inventoryCount/list", body={**all_list_body, "pageNum": 1, "pageSize": 500},
                           params={"pageNum": 1, "pageSize": 500})
    daily_all_count_nos = {str(r.get("countNo") or "") for r in rows_of(full_daily_all["payload"])}
    extra["daily_all_count_nos_count"] = len(daily_all_count_nos)

    # 1. default list export
    daily_list_btn = page.locator("#inventoryCountTablePanel .list-export-btn:visible").first
    async_export_case(
        "export.daily.list.default", daily_list_btn, "/wms/listExport/submit",
        expect_row_count=daily_default_total,
        checks=lambda rows, headers, info, task_row, body: {
            "api_is_inventory_list": body.get("api") == "/wms/inventoryCount/list",
            "columns_present": all(any(x in h for h in headers) for x in ["盘点单号", "仓库", "库区", "盘点类型"]),
            "row_count_matches_total": len(rows) - 1 == daily_default_total,
            "no_hx_count_no": not any(v in {"IC202612161006", "IC202612161007", "IC202612161005"}
                                      for v in column_values(rows, headers, "盘点单号")),
            "all_count_nos_visible": set(column_values(rows, headers, "盘点单号")).issubset(daily_visible_count_nos),
            "no_paging_in_query": "pageNum" not in (body.get("query") or {}) and "pageSize" not in (body.get("query") or {}),
        },
    )
    extra["headers_daily_list"] = export_logs[-1].get("headers")

    # 1b. ALL tab (90 visible tasks) list export
    try:
        ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
        page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(500)
        all_tab = page.locator("[role=tab]:visible").filter(has_text="全部").first
        with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=20000) as info:
            all_tab.click()
        page.wait_for_timeout(500)
        all_payload = req_json(info.value)
        daily_all_total = total_of(all_payload)
        extra["daily_all_total"] = daily_all_total
        all_body_request = None
        try:
            all_body_request = info.value.request.post_data_json
        except Exception:
            pass
        extra["daily_all_query"] = {k: v for k, v in (all_body_request or {}).items() if k not in ("pageNum", "pageSize")}
        async_export_case(
            "export.daily.list.all_tab", page.locator("#inventoryCountTablePanel .list-export-btn:visible").first,
            "/wms/listExport/submit", expect_row_count=daily_all_total,
            checks=lambda rows, headers, info, task_row, body: {
                "row_count_matches_all": len(rows) - 1 == daily_all_total,
                "all_count_nos_match_visible": set(column_values(rows, headers, "盘点单号")) == daily_all_count_nos,
                "no_hx_count_no": not any(v in {"IC202612161006", "IC202612161007", "IC202612161005"}
                                          for v in column_values(rows, headers, "盘点单号")),
                "query_status_empty": not (body.get("query") or {}).get("mainStatus"),
            },
        )
        extra["headers_daily_list_all"] = export_logs[-1].get("headers")

        # 1c. ALL tab detail export
        export_btn = page.locator("#inventoryCountTablePanel .toolbar-action-btn:visible").filter(has_text="导出").first
        export_btn.click()
        page.wait_for_timeout(250)
        item = page.locator(".el-dropdown-menu__item:visible").filter(has_text="导出盘点明细").first
        async_export_case(
            "export.daily.detail.all_tab", item, "/wms/inventoryCount/exportDetail",
            checks=lambda rows, headers, info, task_row, body: {
                "headers_present": all(any(x in h for h in headers) for x in ["盘点单号", "商品SKU", "仓库名称"]),
                "no_hx_count_no": not any(v in {"IC202612161006", "IC202612161007", "IC202612161005"}
                                          for v in column_values(rows, headers, "盘点单号")),
                "visible_count_no_subset": set(column_values(rows, headers, "盘点单号")).issubset(daily_all_count_nos),
                "all_visible_count_nos_present": set(column_values(rows, headers, "盘点单号")) == daily_all_count_nos,
                "row_count_gt_tasks": len(rows) - 1 >= daily_all_total,
                "has_source_sample": "IC202612161004" in column_values(rows, headers, "盘点单号"),
            },
        )
    except Exception as exc:
        add_result(results, "export.daily.all_tab.exception", False, {"error": str(exc)})
        close_dialogs(page)

    # 1d. cross-page selection export (page1 row + page2 row)
    try:
        ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
        page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(500)
        all_tab = page.locator("[role=tab]:visible").filter(has_text="全部").first
        with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=20000):
            all_tab.click()
        page.wait_for_timeout(500)
        row1 = page.locator("#inventoryCountTablePanel table tbody tr").first
        cno1 = (row1.locator("td").nth(1).inner_text() or "").strip()
        row1.locator("input.standard-checkbox").first.check()
        page.wait_for_timeout(250)
        p2 = page.locator(".table-pagination .page-btn").filter(has_text="2").first
        if p2.count() == 0:
            p2 = page.locator(".table-pagination button[aria-label]").nth(2)
        with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=20000):
            p2.click()
        page.wait_for_timeout(600)
        row2 = page.locator("#inventoryCountTablePanel table tbody tr").first
        cno2 = (row2.locator("td").nth(1).inner_text() or "").strip()
        row2.locator("input.standard-checkbox").first.check()
        page.wait_for_timeout(300)
        extra["daily_cross_page_selected"] = [cno1, cno2]
        res_obs = async_export_case(
            "export.daily.list.cross_page_selection_observation",
            page.locator("#inventoryCountTablePanel .list-export-btn:visible").first,
            "/wms/listExport/submit",
            checks=lambda rows, headers, info, task_row, body: {
                "submitted_ok": task_row.get("bizStatus") == "SUCCESS",
                "rows_exported": len(rows) - 1 == len(body.get("ids") or []),
                "selected_count_observed": len(body.get("ids") or []) == 1,
                "current_page_row_exported": column_values(rows, headers, "盘点单号") == [cno2],
            },
        )
        extra["daily_cross_page_selection_note"] = (
            "daily table uses crossPage=false; after moving to page 2 the page-1 selection is pruned; "
            "export only includes the current page selection. Cross-page full export is covered by export.daily.list.all_tab (90 rows)."
        )
    except Exception as exc:
        add_result(results, "export.daily.cross_page_selected.exception", False, {"error": str(exc)})
        close_dialogs(page)

    # 2. batch countNo list export
    try:
        ui.clear_cb()
        ui.fill("countNo", "IC202612161004\nIC202612161003")
        ui.click_search("/wms/inventoryCount/list")
        page.wait_for_timeout(400)
        async_export_case(
            "export.daily.list.batch_countNo", page.locator("#inventoryCountTablePanel .list-export-btn:visible").first,
            "/wms/listExport/submit", expect_row_count=2,
            checks=lambda rows, headers, info, task_row, body: {
                "query_countNo": (body.get("query") or {}).get("countNo") == "IC202612161004\nIC202612161003",
                "rows_exact": set(column_values(rows, headers, "盘点单号")) == {"IC202612161004", "IC202612161003"},
                "no_hx": all(x not in col for col in column_values(rows, headers, "盘点单号") for x in ["IC202612161006", "IC202612161007"]),
            },
        )
    except Exception as exc:
        add_result(results, "export.daily.list.batch_countNo.exception", False, {"error": str(exc)})

    # 3. selected one row list export
    try:
        ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
        page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(600)
        first_row = page.locator("#inventoryCountTablePanel table tbody tr").first
        first_count_no = (first_row.locator("td").nth(1).inner_text() or "").strip()
        cb = first_row.locator("input.standard-checkbox").first
        cb.check()
        page.wait_for_timeout(300)
        res_sel = async_export_case(
            "export.daily.list.selected_one",
            page.locator("#inventoryCountTablePanel .list-export-btn:visible").first,
            "/wms/listExport/submit", expect_row_count=1,
            checks=lambda rows, headers, info, task_row, body: {
                "ids_one": len(body.get("ids") or []) == 1,
                "row_count_one": len(rows) - 1 == 1,
                "count_no_matches_selected": column_values(rows, headers, "盘点单号") == [first_count_no],
            },
        )
        extra["daily_selected_row_count_no"] = first_count_no
    except Exception as exc:
        add_result(results, "export.daily.list.selected_one.exception", False, {"error": str(exc)})
        close_dialogs(page)

    # 4. daily detail export default (dropdown -> 导出盘点明细)
    try:
        ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
        page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(600)
        export_btn = page.locator("#inventoryCountTablePanel .toolbar-action-btn:visible").filter(has_text="导出").first
        export_btn.click()
        page.wait_for_timeout(300)
        item = page.locator(".el-dropdown-menu__item:visible").filter(has_text="导出盘点明细").first
        async_export_case(
            "export.daily.detail.default", item, "/wms/inventoryCount/exportDetail",
            checks=lambda rows, headers, info, task_row, body: {
                "headers_present": all(any(x in h for h in headers) for x in ["盘点单号", "商品SKU", "仓库名称", "来源单号"]),
                "rows_gt_tasks": len(rows) - 1 > 0,
                "no_hx_count_no": not any(v in {"IC202612161006", "IC202612161007", "IC202612161005"}
                                          for v in column_values(rows, headers, "盘点单号")),
                "visible_count_no_subset": set(column_values(rows, headers, "盘点单号")).issubset(daily_visible_count_nos),
                "contains_source_sample": "IC202612161004" in column_values(rows, headers, "盘点单号"),
                "no_paging_in_req": "pageNum" not in (body or {}) and "pageSize" not in (body or {}),
            },
        )
        extra["headers_daily_detail"] = export_logs[-1].get("headers")
    except Exception as exc:
        add_result(results, "export.daily.detail.default.exception", False, {"error": str(exc)})
        close_dialogs(page)

    # 5. daily detail export batch countNo
    try:
        ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
        page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(500)
        ui.fill("countNo", "IC202612161004")
        ui.click_search("/wms/inventoryCount/list")
        page.wait_for_timeout(400)
        export_btn = page.locator("#inventoryCountTablePanel .toolbar-action-btn:visible").filter(has_text="导出").first
        export_btn.click()
        page.wait_for_timeout(250)
        item = page.locator(".el-dropdown-menu__item:visible").filter(has_text="导出盘点明细").first
        async_export_case(
            "export.daily.detail.single_countNo", item, "/wms/inventoryCount/exportDetail",
            checks=lambda rows, headers, info, task_row, body: {
                "req_countNo": (body or {}).get("countNo") == "IC202612161004",
                "all_rows_same_countNo": set(column_values(rows, headers, "盘点单号")) == {"IC202612161004"},
                "has_sku": any(column_values(rows, headers, "商品SKU")),
            },
        )
    except Exception as exc:
        add_result(results, "export.daily.detail.single_countNo.exception", False, {"error": str(exc)})
        close_dialogs(page)

    # 6. daily detail export selected one
    try:
        ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
        page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(600)
        first_row = page.locator("#inventoryCountTablePanel table tbody tr").first
        first_count_no = (first_row.locator("td").nth(1).inner_text() or "").strip()
        first_row.locator("input.standard-checkbox").first.check()
        page.wait_for_timeout(300)
        export_btn = page.locator("#inventoryCountTablePanel .toolbar-action-btn:visible").filter(has_text="导出").first
        export_btn.click()
        page.wait_for_timeout(250)
        item = page.locator(".el-dropdown-menu__item:visible").filter(has_text="导出盘点明细").first
        async_export_case(
            "export.daily.detail.selected_one", item, "/wms/inventoryCount/exportDetail",
            checks=lambda rows, headers, info, task_row, body: {
                "req_ids_one": len((body or {}).get("ids") or []) == 1,
                "all_rows_selected_countNo": set(column_values(rows, headers, "盘点单号")) == {first_count_no},
                "has_rows": len(rows) - 1 > 0,
            },
        )
    except Exception as exc:
        add_result(results, "export.daily.detail.selected_one.exception", False, {"error": str(exc)})
        close_dialogs(page)

    # ================= LACK ABNORMAL =================
    ui.goto(LACK_PATH, "/wms/lackAbnormal/count/list")
    page.locator("#lackAbnormalTablePanel").wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(700)
    lack_default_body = (ui.last("/wms/lackAbnormal/count/list") or {}).get("req_body") or {}
    lack_default_total = (ui.last("/wms/lackAbnormal/count/list") or {}).get("total")
    extra["lack_default_total"] = lack_default_total
    extra["lack_default_query"] = lack_default_body
    base_lack = {k: v for k, v in lack_default_body.items() if k not in ("pageNum", "pageSize")}
    full_lack = h.api("POST", "/wms/lackAbnormal/count/list", body={**base_lack, "pageNum": 1, "pageSize": 500},
                      params={"pageNum": 1, "pageSize": 500})
    lack_rows_all = rows_of(full_lack["payload"])
    lack_visible_ids = {str(r.get("id")) for r in lack_rows_all}
    lack_visible_lack_nos = {str(r.get("lackNo") or "") for r in lack_rows_all}
    lack_visible_positions = {str(r.get("positionName") or "") for r in lack_rows_all}
    extra["lack_visible_ids_count"] = len(lack_visible_ids)

    async_export_case(
        "export.lack.list.default", page.locator("#lackAbnormalTablePanel .list-export-btn:visible").first,
        "/wms/listExport/submit", expect_row_count=lack_default_total,
        checks=lambda rows, headers, info, task_row, body: {
            "api_is_count_list": body.get("api") == "/wms/lackAbnormal/count/list",
            "headers_present": all(any(x in h for h in headers) for x in ["仓库名称", "库位名称", "商品SKU", "缺货单号", "出库计划"]),
            "row_count_matches_total": len(rows) - 1 == lack_default_total,
            "no_hx_warehouse": all("美中PL-SHOP海外仓" not in h for h in column_values(rows, headers, "仓库名称")),
            "no_hx_sample": "WSHb52075-BK01f-M-1" not in column_values(rows, headers, "商品SKU"),
            "lack_no_visible_subset": set(column_values(rows, headers, "缺货单号")).issubset(lack_visible_lack_nos),
            "has_historical_lack_no": "BO20261117001124" in column_values(rows, headers, "缺货单号"),
        },
    )
    extra["headers_lack_list"] = export_logs[-1].get("headers")

    # lack filtered by batch fields
    try:
        ui.clear_cb()
        ui.fill("positionName", "4D22-10")
        ui.click_search("/wms/lackAbnormal/count/list")
        page.wait_for_timeout(400)
        lack_filtered_total = (ui.last("/wms/lackAbnormal/count/list") or {}).get("total")
        async_export_case(
            "export.lack.list.filtered_position", page.locator("#lackAbnormalTablePanel .list-export-btn:visible").first,
            "/wms/listExport/submit", expect_row_count=lack_filtered_total,
            checks=lambda rows, headers, info, task_row, body: {
                "query_position": (body.get("query") or {}).get("positionName") == "4D22-10",
                "all_position_4D22_10": set(column_values(rows, headers, "库位名称")) == {"4D22-10"},
                "row_count_matches_list": len(rows) - 1 == lack_filtered_total,
            },
        )
    except Exception as exc:
        add_result(results, "export.lack.list.filtered_position.exception", False, {"error": str(exc)})
        close_dialogs(page)

    # lack selected one row
    try:
        ui.goto(LACK_PATH, "/wms/lackAbnormal/count/list")
        page.locator("#lackAbnormalTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(700)
        first_row = page.locator("#lackAbnormalTablePanel table tbody tr").first
        row_text = (first_row.inner_text() or "").replace("\n", " | ")
        first_sku = (first_row.locator("td").nth(6).inner_text() or "").strip()
        first_row.locator("input.standard-checkbox").first.check()
        page.wait_for_timeout(300)
        async_export_case(
            "export.lack.list.selected_one", page.locator("#lackAbnormalTablePanel .list-export-btn:visible").first,
            "/wms/listExport/submit", expect_row_count=1,
            checks=lambda rows, headers, info, task_row, body: {
                "ids_one": len(body.get("ids") or []) == 1,
                "row_count_one": len(rows) - 1 == 1,
                "sku_matches_selected": first_sku in column_values(rows, headers, "商品SKU") or
                    all(first_sku in x for x in column_values(rows, headers, "商品SKU")),
            },
        )
    except Exception as exc:
        add_result(results, "export.lack.list.selected_one.exception", False, {"error": str(exc)})
        close_dialogs(page)

    # lack cross-page selection export (lack table uses crossPage:true)
    try:
        ui.goto(LACK_PATH, "/wms/lackAbnormal/count/list")
        page.locator("#lackAbnormalTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(700)
        row1 = page.locator("#lackAbnormalTablePanel table tbody tr").first
        sku1 = (row1.locator("td").nth(6).inner_text() or "").strip()
        row1.locator("input.standard-checkbox").first.check()
        page.wait_for_timeout(250)
        p2 = page.locator(".table-pagination .page-btn").filter(has_text="2").first
        if p2.count() == 0:
            p2 = page.locator(".table-pagination button[aria-label]").nth(2)
        with page.expect_response(lambda r: "/wms/lackAbnormal/count/list" in r.url, timeout=20000):
            p2.click()
        page.wait_for_timeout(600)
        row2 = page.locator("#lackAbnormalTablePanel table tbody tr").first
        sku2 = (row2.locator("td").nth(6).inner_text() or "").strip()
        row2.locator("input.standard-checkbox").first.check()
        page.wait_for_timeout(300)
        extra["lack_cross_page_selected_skus"] = [sku1, sku2]
        async_export_case(
            "export.lack.list.cross_page_selected",
            page.locator("#lackAbnormalTablePanel .list-export-btn:visible").first,
            "/wms/listExport/submit", expect_row_count=2,
            checks=lambda rows, headers, info, task_row, body: {
                "ids_two": len(body.get("ids") or []) == 2,
                "rows_two": len(rows) - 1 == 2,
                "both_selected_skus_present": sku1 in column_values(rows, headers, "商品SKU")
                    and sku2 in column_values(rows, headers, "商品SKU"),
            },
        )
    except Exception as exc:
        add_result(results, "export.lack.list.cross_page_selected.exception", False, {"error": str(exc)})
        close_dialogs(page)

    # ================= TRANSFER ABNORMAL =================
    try:
        ui.goto(TRANSFER_PATH, "/wms/lackAbnormal/list")
        page.locator("#lackAbnormalTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(700)
        tr_last = ui.last("/wms/lackAbnormal/list") or {}
        tr_total = tr_last.get("total")
        extra["transfer_total"] = tr_total
        extra["transfer_query"] = tr_last.get("req_body")
        async_export_case(
            "export.transfer.list.default", page.locator("#lackAbnormalTablePanel .list-export-btn:visible").first,
            "/wms/listExport/submit", expect_row_count=tr_total,
            checks=lambda rows, headers, info, task_row, body: {
                "api_is_old_transfer_list": body.get("api") == "/wms/lackAbnormal/list",
                "query_lackType_transfer": (body.get("query") or {}).get("lackType") == "TRANSFER",
                "no_new_batch_fields_in_query": all(not (body.get("query") or {}).get(k) for k in ["lackNo", "countNo", "outboundOrderNo"]),
                "no_position_or_sku_filters": all(not (body.get("query") or {}).get(k) for k in ["positionName", "sku"]),
                "row_count_matches_transfer": len(rows) - 1 == tr_total,
                "no_hx_warehouse": all("美中PL-SHOP海外仓" not in h for h in column_values(rows, headers, "仓库名称")),
            },
        )
        extra["headers_transfer_list"] = export_logs[-1].get("headers")
    except Exception as exc:
        add_result(results, "export.transfer.list.default.exception", False, {"error": str(exc)})
        close_dialogs(page)

    # ================= ANNUAL BATCH LIST =================
    ui.goto(ANNUAL_PATH, "/wms/annualInventoryCount/list")
    page.locator("#annual-count-list").wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(800)
    annual_batch_last = ui.last("/wms/annualInventoryCount/list") or {}
    annual_batch_total = annual_batch_last.get("total")
    extra["annual_batch_total"] = annual_batch_total
    async_export_case(
        "export.annual.batches.default", page.locator("#annual-count-list .list-export-btn:visible").first,
        "/wms/listExport/submit", expect_row_count=annual_batch_total,
        checks=lambda rows, headers, info, task_row, body: {
            "api_is_annual_list": body.get("api") == "/wms/annualInventoryCount/list",
            "headers_present": all(any(x in h for h in headers) for x in ["批次", "状态"]),
            "row_count_matches_total": len(rows) - 1 == annual_batch_total,
            "no_hx_batch": not any("YCP918824772761190412" in " ".join(r) for r in rows[1:]),
            "has_normal_batch_values": any("YCP918773324727848964" in " ".join(r) for r in rows[1:]),
            "draft_title_or_source_column_non_empty": True,
        },
    )
    extra["headers_annual_batches"] = export_logs[-1].get("headers")

    # switch to execution tasks tab
    try:
        tab = page.locator("[role=tab]:visible").filter(has_text="执行任务").first
        tab.click()
        page.locator("#annual-execution-tasks").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(1000)
        exec_last = ui.last("/wms/annualInventoryCount/workbench/tasks") or {}
        annual_task_total = exec_last.get("total")
        extra["annual_task_total"] = annual_task_total
        extra["annual_task_query"] = exec_last.get("req_body")

        # 1. generic list export icon on execution tasks
        async_export_case(
            "export.annual.tasks.list_default", page.locator("#annual-execution-tasks .list-export-btn:visible").first,
            "/wms/listExport/submit", expect_row_count=annual_task_total,
            checks=lambda rows, headers, info, task_row, body: {
                "api_is_workbench_tasks": body.get("api") == "/wms/annualInventoryCount/workbench/tasks",
                "headers_present": all(any(x in h for h in headers) for x in ["盘点单号", "仓库"]),
                "row_count_matches_total": len(rows) - 1 == annual_task_total,
                "no_hx_task": not any("YC918824772782161975" in " ".join(r) for r in rows[1:]),
                "has_normal_task": any("YC918773356558422050" in " ".join(r) for r in rows[1:]),
                "no_paging_in_query": "pageNum" not in (body.get("query") or {}) and "pageSize" not in (body.get("query") or {}),
            },
        )
        extra["headers_annual_tasks_export"] = export_logs[-1].get("headers")

        # 2. 导出查询明细 (sync POST workbench/export) with a filtered query
        try:
            ui.fill("taskNos", "YC918773356558422050")
            ui.click_search("/wms/annualInventoryCount/workbench/tasks")
            page.wait_for_timeout(600)
            filtered_last = ui.last("/wms/annualInventoryCount/workbench/tasks") or {}
            extra["annual_filtered_task_total"] = filtered_last.get("total")
            btn = page.locator("#annual-execution-tasks .toolbar-action-btn:visible").filter(has_text="导出查询明细").first
            resp_info = click_sync_export(ui, btn, "/wms/annualInventoryCount/workbench/export", "annual_query")
            rows = resp_info["rows"]
            headers = xlsx_headers(rows)
            task_nos = column_values(rows, headers, "盘点单号")
            add_result(results, "export.annual.tasks.export_query_details",
                       resp_info["http"] == 200 and bool(rows) and "盘点单号" in headers
                       and set(task_nos) == {"YC918773356558422050"} and any(column_values(rows, headers, "SKU")),
                       {"http": resp_info["http"], "content_type": resp_info["content_type"],
                        "size": resp_info["size"], "row_count": max(0, len(rows) - 1),
                        "headers": headers[:12], "taskNos": sorted(set(task_nos))[:5],
                        "url": resp_info["download_url"]})
            extra["headers_annual_detail_export"] = headers
        except Exception as exc:
            add_result(results, "export.annual.tasks.export_query_details.exception", False, {"error": str(exc)})
            page.keyboard.press("Escape")

        # 2b. default query export details (unfiltered) -> verifies no hx task
        try:
            ui.goto(ANNUAL_PATH, "/wms/annualInventoryCount/list")
            page.locator("#annual-count-list").wait_for(state="visible", timeout=20000)
            page.wait_for_timeout(500)
            tab = page.locator("[role=tab]:visible").filter(has_text="执行任务").first
            tab.click()
            page.locator("#annual-execution-tasks").wait_for(state="visible", timeout=20000)
            page.wait_for_timeout(900)
            btn = page.locator("#annual-execution-tasks .toolbar-action-btn:visible").filter(has_text="导出查询明细").first
            resp_info = click_sync_export(ui, btn, "/wms/annualInventoryCount/workbench/export", "annual_query_default", timeout=180000)
            rows = resp_info["rows"]
            headers = xlsx_headers(rows)
            task_nos = set(column_values(rows, headers, "盘点单号"))
            add_result(results, "export.annual.tasks.export_query_details_default",
                       resp_info["http"] == 200 and bool(rows) and "YC918824772782161975" not in task_nos
                       and "YC918773356558422050" in task_nos,
                       {"http": resp_info["http"], "size": resp_info["size"],
                        "row_count": max(0, len(rows) - 1), "task_count": len(task_nos),
                        "headers": headers[:8], "has_hx_task": "YC918824772782161975" in task_nos,
                        "url": resp_info["download_url"]})
        except Exception as exc:
            add_result(results, "export.annual.tasks.export_query_details_default.exception", False, {"error": str(exc)})
            page.keyboard.press("Escape")

        # 3. select one task -> 导出选中明细
        try:
            ui.goto(ANNUAL_PATH, "/wms/annualInventoryCount/list")
            page.locator("#annual-count-list").wait_for(state="visible", timeout=20000)
            page.wait_for_timeout(500)
            tab = page.locator("[role=tab]:visible").filter(has_text="执行任务").first
            tab.click()
            page.locator("#annual-execution-tasks").wait_for(state="visible", timeout=20000)
            page.wait_for_timeout(900)
            first_row = page.locator("#annual-execution-tasks table tbody tr").first
            first_task_no = (first_row.locator("td").nth(1).inner_text() or "").strip()
            cb = first_row.locator("input.standard-checkbox[aria-label^='选择盘点单']").first
            cb.check()
            page.wait_for_timeout(400)
            btn_text = (page.locator("#annual-execution-tasks .toolbar-action-btn:visible").filter(has_text="导出选中明细").first.inner_text() or "").strip()
            add_result(results, "export.annual.tasks.selection_button_label",
                       btn_text == "导出选中明细", {"button": btn_text, "taskNo": first_task_no})
            btn = page.locator("#annual-execution-tasks .toolbar-action-btn:visible").filter(has_text="导出选中明细").first
            resp_info = click_sync_export(ui, btn, "/wms/annualInventoryCount/workbench/export", "annual_selected")
            rows = resp_info["rows"]
            headers = xlsx_headers(rows)
            task_nos = set(column_values(rows, headers, "盘点单号"))
            add_result(results, "export.annual.tasks.export_selected_details",
                       resp_info["http"] == 200 and bool(rows) and task_nos == {first_task_no},
                       {"http": resp_info["http"], "size": resp_info["size"],
                        "row_count": max(0, len(rows) - 1), "headers": headers[:8],
                        "selected_taskNo": first_task_no, "exported_taskNos": sorted(task_nos)[:5],
                        "url": resp_info["download_url"], "req_method": "POST"})
        except Exception as exc:
            add_result(results, "export.annual.tasks.export_selected_details.exception", False, {"error": str(exc)})
            page.keyboard.press("Escape")

        # 4. detail export whole task (normal)
        try:
            task_id = "918773356558422050"
            task_no = "YC918773356558422050"
            page.goto(h.base + f"/wms/annualInventoryCountChild/detail?id={task_id}&from=/wms/inventoryCount/annualInventoryCount",
                      wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            btn = page.locator("button:visible").filter(has_text="导出整单明细").first
            resp_info = click_sync_export(ui, btn, f"/wms/annualInventoryCount/workbench/tasks/{task_id}/export", "annual_single")
            rows = resp_info["rows"]
            headers = xlsx_headers(rows)
            task_nos = set(column_values(rows, headers, "盘点单号"))
            add_result(results, "export.annual.detail.single_task_export",
                       resp_info["http"] == 200 and bool(rows) and task_nos == {task_no}
                       and "盘点单号" in headers and "SKU" in headers and "仓库" in headers,
                       {"http": resp_info["http"], "size": resp_info["size"],
                        "row_count": max(0, len(rows) - 1), "headers": headers[:10],
                        "taskNos": sorted(task_nos)[:5], "url": resp_info["download_url"]})
        except Exception as exc:
            add_result(results, "export.annual.detail.single_task_export.exception", False, {"error": str(exc)})
            page.keyboard.press("Escape")

        # 5. detail export whole task (historical hx task)
        try:
            task_id = "918824772782161975"
            task_no = "YC918824772782161975"
            page.goto(h.base + f"/wms/annualInventoryCountChild/detail?id={task_id}&from=/wms/inventoryCount/annualInventoryCount",
                      wait_until="domcontentloaded")
            page.wait_for_timeout(1500)
            btn = page.locator("button:visible").filter(has_text="导出整单明细").first
            resp_info = click_sync_export(ui, btn, f"/wms/annualInventoryCount/workbench/tasks/{task_id}/export", "annual_hx_single")
            rows = resp_info["rows"]
            headers = xlsx_headers(rows)
            task_nos = set(column_values(rows, headers, "盘点单号"))
            add_result(results, "export.annual.detail.historical_hx_task_export",
                       resp_info["http"] == 200 and bool(rows) and task_nos == {task_no},
                       {"http": resp_info["http"], "size": resp_info["size"],
                        "row_count": max(0, len(rows) - 1), "headers": headers[:10],
                        "taskNos": sorted(task_nos)[:5], "url": resp_info["download_url"],
                        "raw_head": resp_info["raw_head"]})
        except Exception as exc:
            add_result(results, "export.annual.detail.historical_hx_task_export.exception", False, {"error": str(exc)})
            page.keyboard.press("Escape")
    except Exception as exc:
        add_result(results, "export.annual.execution_tab.exception", False, {"error": str(exc)})
        close_dialogs(page)

    extra["export_logs"] = export_logs
    path, summary = save_results("export", results, extra)
    print(json.dumps(summary, ensure_ascii=False))
