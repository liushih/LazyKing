"""T-17707 independent concurrency/race and performance verification."""
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from t17707_indep_common import (
    Harness, add_result, save_results, rows_of, total_of, parse_xlsx,
    sanitize_msg, OUT_DIR, DAILY_PATH, LACK_PATH, ANNUAL_PATH,
)
from t17707_indep_ui import Ui, ok_code, req_json

DAILY_DATES = {"beginCreateTime": "2026-12-10 00:00:00", "endCreateTime": "2026-12-16 23:59:59"}
LACK_DATES = {"registerStart": "2026-11-16", "registerEnd": "2026-12-16"}


def pad_values(values, target, pfx):
    out = []
    seen = set()
    for v in values:
        s = str(v or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
        if len(out) >= target:
            return out
    i = 1
    while len(out) < target:
        s = f"{pfx}{i:06d}"
        if s not in seen:
            seen.add(s)
            out.append(s)
        i += 1
    return out


def join_newline(vals):
    return "\n".join(vals)


def join_comma(vals):
    return ",".join(vals)


def wait_until(fn, timeout=5.0, step=0.1, page=None):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if fn():
            return True
        if page is not None:
            page.wait_for_timeout(int(step * 1000))
        else:
            time.sleep(step)
    return bool(fn())


def trigger_enter(page, el):
    el.evaluate("el => el.focus()")
    page.keyboard.press("Enter")


def run(ctx):
    h = Harness(ctx)
    ui = Ui(h)
    page = h.page
    results = []
    extra = {"timings": [], "race": {}}

    # ---------- gather real data samples via read-only APIs ----------
    daily_full = h.api("POST", "/wms/inventoryCount/list",
                       body={**DAILY_DATES, "pageNum": 1, "pageSize": 500},
                       params={"pageNum": 1, "pageSize": 500})
    daily_rows = rows_of(daily_full["payload"])
    lack_full = h.api("POST", "/wms/lackAbnormal/count/list",
                      body={**LACK_DATES, "pageNum": 1, "pageSize": 500},
                      params={"pageNum": 1, "pageSize": 500})
    lack_rows = rows_of(lack_full["payload"])
    annual_tasks = h.api("POST", "/wms/annualInventoryCount/workbench/tasks",
                         body={"pageNum": 1, "pageSize": 500})
    annual_task_rows = rows_of(annual_tasks["payload"])
    annual_batches = h.api("POST", "/wms/annualInventoryCount/list",
                           body={"pageNum": 1, "pageSize": 500},
                           params={"pageNum": 1, "pageSize": 500})
    annual_batch_rows = rows_of(annual_batches["payload"])

    daily_count_nos = pad_values([r.get("countNo") for r in daily_rows], 200, "ICPERF")
    daily_skus = pad_values([r.get("sku") for r in daily_rows], 200, "PERF-DSKU-")
    daily_areas = pad_values([r.get("warehouseAreaName") for r in daily_rows], 200, "PERFAREA")
    lack_positions = pad_values([r.get("positionName") for r in lack_rows], 200, "PERFPOS")
    lack_skus = pad_values([r.get("sku") for r in lack_rows], 200, "PERF-LSKU-")
    lack_lack_nos = pad_values([r.get("lackNo") for r in lack_rows], 200, "PERFLACK")
    lack_count_nos = pad_values([r.get("countNo") for r in lack_rows], 200, "PERFLCNT")
    lack_outbound = pad_values([r.get("outboundOrderNo") for r in lack_rows], 200, "PERFLOUT")
    annual_task_nos = pad_values(
        [((r.get("task") or {}).get("taskNo")) for r in annual_task_rows], 200, "YCPERF")
    annual_task_nos_real = [((r.get("task") or {}).get("taskNo")) for r in annual_task_rows
                            if (r.get("task") or {}).get("taskNo")]
    annual_batch_nos = pad_values(
        [r.get("batchNo") for r in annual_batch_rows], 200, "YCP-PERF-")
    annual_skus = pad_values([r.get("sku") for r in lack_rows] + [r.get("sku") for r in daily_rows],
                             200, "PERF-ASKU-")
    extra["samples"] = {
        "daily_rows": len(daily_rows), "lack_rows": len(lack_rows),
        "annual_task_rows": len(annual_task_rows), "annual_batch_rows": len(annual_batch_rows),
        "daily_count_no_real": len([x for x in daily_count_nos if not x.startswith("ICPERF")]),
        "lack_position_real": len([x for x in lack_positions if not x.startswith("PERFPOS")]),
        "annual_task_no_real": len([x for x in annual_task_nos if not x.startswith("YCPERF")]),
    }

    # ---------- API timing matrix ----------
    def measure(name, method, path, body=None, params=None, repeats=3):
        warm = h.api(method, path, body=body, params=params)
        times = []
        infos = []
        for _ in range(repeats):
            r = h.api(method, path, body=body, params=params)
            times.append(r["elapsed_ms"])
            infos.append({
                "http": r["http"], "code": r.get("code"),
                "total": total_of(r["payload"]), "ms": r["elapsed_ms"],
                "msg": sanitize_msg(r.get("msg") or ""),
            })
        rec = {
            "name": name, "method": method, "path": path,
            "times_ms": times, "median_ms": round(statistics.median(times), 1),
            "max_ms": max(times), "min_ms": min(times),
            "total": infos[-1]["total"], "http": infos[-1]["http"],
            "code": infos[-1]["code"], "msg": infos[-1]["msg"],
            "warmup_ms": warm["elapsed_ms"],
        }
        extra["timings"].append(rec)
        add_result(results, f"perf.api.{name}",
                   infos[-1]["http"] == 200 and infos[-1]["code"] in (200, 0),
                   {"median_ms": rec["median_ms"], "max_ms": rec["max_ms"],
                    "total": rec["total"], "code": rec["code"], "times_ms": times})
        return rec

    dp = {"pageNum": 1, "pageSize": 20}
    measure("daily_default", "POST", "/wms/inventoryCount/list",
            body={**DAILY_DATES, **dp}, params=dp)
    measure("daily_countNo_1", "POST", "/wms/inventoryCount/list",
            body={**DAILY_DATES, "countNo": "IC202612161004", **dp}, params=dp)
    measure("daily_countNo_2", "POST", "/wms/inventoryCount/list",
            body={**DAILY_DATES, "countNo": "IC202612161004\nIC202612161003", **dp}, params=dp)
    measure("daily_countNo_200", "POST", "/wms/inventoryCount/list",
            body={**DAILY_DATES, "countNo": join_newline(daily_count_nos), **dp}, params=dp)
    measure("daily_sku_200", "POST", "/wms/inventoryCount/list",
            body={**DAILY_DATES, "sku": join_comma(daily_skus), **dp}, params=dp)
    measure("daily_area_200", "POST", "/wms/inventoryCount/list",
            body={**DAILY_DATES, "warehouseAreaName": join_newline(daily_areas), **dp}, params=dp)
    measure("daily_combined_200", "POST", "/wms/inventoryCount/list",
            body={**DAILY_DATES, "countNo": join_newline(daily_count_nos),
                  "sku": join_comma(daily_skus), **dp}, params=dp)

    measure("lack_default", "POST", "/wms/lackAbnormal/count/list",
            body={**LACK_DATES, **dp}, params=dp)
    measure("lack_position_single_historical_4D22_10", "POST", "/wms/lackAbnormal/count/list",
            body={**LACK_DATES, "positionName": "4D22-10", **dp}, params=dp)
    measure("lack_position_200", "POST", "/wms/lackAbnormal/count/list",
            body={**LACK_DATES, "positionName": join_newline(lack_positions), **dp}, params=dp)
    measure("lack_sku_200", "POST", "/wms/lackAbnormal/count/list",
            body={**LACK_DATES, "sku": join_comma(lack_skus), **dp}, params=dp)
    measure("lack_lackNo_200", "POST", "/wms/lackAbnormal/count/list",
            body={**LACK_DATES, "lackNo": join_newline(lack_lack_nos), **dp}, params=dp)
    measure("lack_countNo_200", "POST", "/wms/lackAbnormal/count/list",
            body={**LACK_DATES, "countNo": join_newline(lack_count_nos), **dp}, params=dp)
    measure("lack_outbound_200", "POST", "/wms/lackAbnormal/count/list",
            body={**LACK_DATES, "outboundOrderNo": join_newline(lack_outbound), **dp}, params=dp)

    ap = {"pageNum": 1, "pageSize": 20}
    measure("annual_batch_default", "POST", "/wms/annualInventoryCount/list",
            body=ap, params=ap)
    measure("annual_batchNo_200", "POST", "/wms/annualInventoryCount/list",
            body={"batchNo": join_newline(annual_batch_nos), **ap}, params=ap)
    measure("annual_tasks_default", "POST", "/wms/annualInventoryCount/workbench/tasks", body=ap)
    measure("annual_taskNos_200", "POST", "/wms/annualInventoryCount/workbench/tasks",
            body={"taskNos": join_newline(annual_task_nos), **ap})
    measure("annual_skus_200", "POST", "/wms/annualInventoryCount/workbench/tasks",
            body={"skus": join_newline(annual_skus), **ap})
    measure("annual_area_200", "POST", "/wms/annualInventoryCount/workbench/tasks",
            body={"warehouseAreaName": join_newline(daily_areas), **ap})
    measure("annual_summary_default", "POST", "/wms/annualInventoryCount/workbench/summary",
            body={})

    # export sync timing (annual query detail for 1 task and single task)
    ex_body = {"pageNum": 1, "pageSize": 20, "taskNos": annual_task_nos_real[0] if annual_task_nos_real else "YC918773356558422050"}
    ex_times = []
    for _ in range(2):
        r = h.api_bytes("POST", "/wms/annualInventoryCount/workbench/export", body=ex_body)
        ex_times.append(r["elapsed_ms"])
    extra["timings"].append({"name": "annual_export_query_single_task", "times_ms": ex_times,
                             "median_ms": round(statistics.median(ex_times), 1),
                             "max_ms": max(ex_times), "size": r.get("len")})
    add_result(results, "perf.export.annual_query_single_task",
               r["http"] == 200 and r["elapsed_ms"] < 10000,
               {"times_ms": ex_times, "bytes": len(r.get("bytes") or b"")})
    single_times = []
    for _ in range(2):
        r2 = h.api_bytes("GET", "/wms/annualInventoryCount/workbench/tasks/918773356558422050/export")
        single_times.append(r2["elapsed_ms"])
    extra["timings"].append({"name": "annual_export_single_task", "times_ms": single_times,
                             "median_ms": round(statistics.median(single_times), 1),
                             "max_ms": max(single_times)})
    add_result(results, "perf.export.annual_single_task",
               r2["http"] == 200 and r2["elapsed_ms"] < 10000,
               {"times_ms": single_times, "bytes": len(r2.get("bytes") or b"")})

    # async daily detail export end-to-end timing
    try:
        t0 = time.perf_counter()
        sub = h.api("POST", "/wms/inventoryCount/exportDetail", body={**DAILY_DATES, "mainStatus": "ALL"})
        # mainStatus ALL not valid; retry without
        if not ok_code(sub["payload"]):
            sub = h.api("POST", "/wms/inventoryCount/exportDetail", body=DAILY_DATES)
        task_id = (sub["payload"] or {}).get("data")
        status = None
        if task_id:
            deadline = time.monotonic() + 120
            while time.monotonic() < deadline:
                rr = h.api("GET", "/resource/userMessage/list", params={
                    "view": "TASK", "id": str(task_id), "pageNum": 1, "pageSize": 1})
                row = next((x for x in rows_of(rr["payload"]) if str(x.get("id")) == str(task_id)), None)
                if row and row.get("bizStatus") in ("SUCCESS", "FAILED"):
                    status = row.get("bizStatus")
                    break
                time.sleep(0.5)
        total_ms = round((time.perf_counter() - t0) * 1000, 1)
        extra["timings"].append({"name": "daily_detail_export_e2e", "total_ms": total_ms,
                                 "task_id": str(task_id), "status": status})
        add_result(results, "perf.export.daily_detail_async_e2e",
                   status == "SUCCESS" and total_ms < 60000,
                   {"total_ms": total_ms, "status": status, "task_id": str(task_id)})
    except Exception as exc:
        add_result(results, "perf.export.daily_detail_async_e2e.exception", False, {"error": str(exc)})

    # ---------- repeated request count per search ----------
    try:
        ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
        page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(600)
        ui.clear_cb()
        ui.fill("countNo", "IC202612161004")
        ui.click_search("/wms/inventoryCount/list")
        page.wait_for_timeout(500)
        calls = [c for c in ui.callbacks if c["path"].endswith("/wms/inventoryCount/list")]
        extra["daily_search_requests"] = len(calls)
        add_result(results, "perf.network.daily_search_single_request", len(calls) == 1,
                   {"list_requests": len(calls), "paths": [c["path"] for c in ui.callbacks]})
        # export request count? skip
    except Exception as exc:
        add_result(results, "perf.network.daily_search_single_request.exception", False, {"error": str(exc)})

    try:
        ui.goto(LACK_PATH, "/wms/lackAbnormal/count/list")
        page.locator("#lackAbnormalTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(600)
        ui.clear_cb()
        ui.fill("positionName", "4D22-10")
        ui.click_search("/wms/lackAbnormal/count/list")
        page.wait_for_timeout(500)
        calls = [c for c in ui.callbacks if c["path"].endswith("/wms/lackAbnormal/count/list")]
        extra["lack_search_requests"] = len(calls)
        add_result(results, "perf.network.lack_search_single_request", len(calls) == 1,
                   {"list_requests": len(calls), "paths": [c["path"] for c in ui.callbacks]})
    except Exception as exc:
        add_result(results, "perf.network.lack_search_single_request.exception", False, {"error": str(exc)})

    # ---------- daily race: stale slow response must not overwrite latest ----------
    route_pat = "**/dev-api/wms/inventoryCount/list*"
    try:
        ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
        page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(500)
        held = []

        def handler_daily(route):
            try:
                pd = route.request.post_data or ""
            except Exception:
                pd = ""
            if "IC202612161004" in pd:
                held.append(route)
            else:
                route.continue_()

        page.route(route_pat, handler_daily)
        cno_el = ui.fill("countNo", "IC202612161004")
        trigger_enter(page, cno_el)
        wait_until(lambda: len(held) > 0, timeout=5, page=page)
        add_result(results, "perf.race.daily.slow_request_held", len(held) > 0,
                   {"held": len(held), "url": page.url})
        cno_el2 = ui.fill("countNo", "IC202612161003")
        cno_el2.evaluate("el => el.focus()")
        with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=20000) as info:
            page.keyboard.press("Enter")
        fast_payload = req_json(info.value)
        page.wait_for_timeout(500)
        rows_before = ui.rows("#inventoryCountTablePanel")
        extra["race"]["daily_stale_before_release"] = {"rows": rows_before[:2], "total": total_of(fast_payload)}
        if held:
            held[0].continue_()
        page.wait_for_timeout(1200)
        rows_after = ui.rows("#inventoryCountTablePanel")
        pages_total_text = " ".join(ui.chips())
        add_result(results, "perf.race.daily.stale_slow_response_ignored",
                   bool(rows_before) and rows_after == rows_before
                   and any("IC202612161003" in r for r in rows_after)
                   and all("IC202612161004" not in r for r in rows_after)
                   and "IC202612161003" in pages_total_text,
                   {"total_fast": total_of(fast_payload), "rows_before": rows_before[:2],
                    "rows_after": rows_after[:2], "chips": ui.chips(),
                    "loading_visible": page.locator("#inventoryCountTablePanel .loading-mask:visible").count()})
        for r in held:
            try:
                r.continue_()
            except Exception:
                pass
        page.unroute(route_pat, handler_daily)
    except Exception as exc:
        add_result(results, "perf.race.daily.stale_flow.exception", False, {"error": str(exc)})
        try:
            page.unroute(route_pat)
        except Exception:
            pass
        for r in list(held):
            try:
                r.continue_()
            except Exception:
                pass

    # ---------- daily race: latest request failure must not allow old response to apply ----------
    route_pat = "**/dev-api/wms/inventoryCount/list*"
    try:
        ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
        page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(500)
        initial_rows_fail = ui.rows("#inventoryCountTablePanel")
        held2 = []

        def handler_daily_fail(route):
            try:
                pd = route.request.post_data or ""
            except Exception:
                pd = ""
            if "IC202612161004" in pd:
                held2.append(route)
            elif "IC202612161003" in pd:
                route.fulfill(status=200, headers={"content-type": "application/json;charset=utf-8"},
                              body=json.dumps({"code": 500, "msg": "模拟最新查询失败"}, ensure_ascii=False))
            else:
                route.continue_()

        page.route(route_pat, handler_daily_fail)
        cno_f1 = ui.fill("countNo", "IC202612161004")
        trigger_enter(page, cno_f1)
        wait_until(lambda: len(held2) > 0, timeout=5, page=page)
        cno_f2 = ui.fill("countNo", "IC202612161003")
        cno_f2.evaluate("el => el.focus()")
        with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=20000) as info:
            page.keyboard.press("Enter")
        page.wait_for_timeout(600)
        rows_fail = ui.rows("#inventoryCountTablePanel")
        loading_fail = page.locator("#inventoryCountTablePanel .loading-mask:visible").count()
        if held2:
            held2[0].continue_()
        page.wait_for_timeout(1200)
        rows_after2 = ui.rows("#inventoryCountTablePanel")
        add_result(results, "perf.race.daily.latest_failure_not_overwritten_by_stale",
                   len(held2) > 0 and rows_fail == initial_rows_fail and rows_after2 == initial_rows_fail
                   and loading_fail == 0,
                   {"initial_rows": initial_rows_fail[:2], "rows_at_failure": rows_fail[:2],
                    "rows_after_release": rows_after2[:2],
                    "loading_at_failure": loading_fail,
                    "loading_after": page.locator("#inventoryCountTablePanel .loading-mask:visible").count(),
                    "chips": ui.chips()})
        page.unroute(route_pat, handler_daily_fail)
    except Exception as exc:
        add_result(results, "perf.race.daily.latest_failure_flow.exception", False, {"error": str(exc)})
        try:
            page.unroute(route_pat)
        except Exception:
            pass
        for r in list(held2 if 'held2' in locals() else []):
            try:
                r.continue_()
            except Exception:
                pass

    # ---------- daily race: rapid tab switch, old FINISHED response delayed ----------
    route_pat = "**/dev-api/wms/inventoryCount/list*"
    try:
        ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
        page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(500)
        all_tab = page.locator("[role=tab]:visible").filter(has_text="全部").first
        with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=20000):
            all_tab.click()
        page.wait_for_timeout(500)
        held3 = []

        def handler_tab(route):
            try:
                pd = route.request.post_data or ""
            except Exception:
                pd = ""
            if '"mainStatus":"FINISHED"' in pd or '"mainStatus": "FINISHED"' in pd:
                held3.append(route)
            else:
                route.continue_()

        page.route(route_pat, handler_tab)
        fin_tab = page.locator("[role=tab]:visible").filter(has_text="已完成").first
        fin_tab.evaluate("el => el.click()")
        wait_until(lambda: len(held3) > 0, timeout=5, page=page)
        wait_tab = page.locator("[role=tab]:visible").filter(has_text="待确认盈亏").first
        with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=20000) as info:
            wait_tab.evaluate("el => el.click()")
        fast_payload = req_json(info.value)
        page.wait_for_timeout(500)
        rows_before3 = ui.rows("#inventoryCountTablePanel")
        if held3:
            held3[0].continue_()
        page.wait_for_timeout(1200)
        rows_after3 = ui.rows("#inventoryCountTablePanel")
        add_result(results, "perf.race.daily.rapid_tab_switch_latest_wins",
                   len(held3) > 0 and rows_after3 == rows_before3
                   and len(rows_after3) == total_of(fast_payload)
                   and any("待确认盈亏" in r for r in rows_after3),
                   {"tab_fast_total": total_of(fast_payload),
                    "rows_before": rows_before3[:2], "rows_after": rows_after3[:2],
                    "held_old_tab": len(held3)})
        page.unroute(route_pat, handler_tab)
    except Exception as exc:
        add_result(results, "perf.race.daily.rapid_tab_switch.exception", False, {"error": str(exc)})
        try:
            page.unroute(route_pat)
        except Exception:
            pass

    # ---------- lack race: stale slow response must not overwrite latest ----------
    # choose two SKUs that return distinct non-empty result sets
    sku_pairs = []
    for r in lack_rows:
        s = str(r.get("sku") or "").strip()
        if s and s not in sku_pairs:
            sku_pairs.append(s)
        if len(sku_pairs) >= 12:
            break
    sku_a = sku_b = None
    for i in range(len(sku_pairs)):
        for j in range(i + 1, len(sku_pairs)):
            ra = h.api("POST", "/wms/lackAbnormal/count/list", body={**LACK_DATES, "sku": sku_pairs[i]},
                       params={"pageNum": 1, "pageSize": 20})
            rb = h.api("POST", "/wms/lackAbnormal/count/list", body={**LACK_DATES, "sku": sku_pairs[j]},
                       params={"pageNum": 1, "pageSize": 20})
            ta, tb = total_of(ra["payload"]), total_of(rb["payload"])
            if ta and tb and ta != tb:
                sku_a, sku_b = sku_pairs[i], sku_pairs[j]
                break
        if sku_a:
            break
    if not sku_a:
        sku_a = sku_pairs[0]
        sku_b = sku_pairs[-1] if len(sku_pairs) > 1 else sku_pairs[0]
    extra["race"]["lack_skus"] = [sku_a, sku_b]
    route_pat_l = "**/dev-api/wms/lackAbnormal/count/list*"
    try:
        ui.goto(LACK_PATH, "/wms/lackAbnormal/count/list")
        page.locator("#lackAbnormalTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(700)
        held_l = []

        def handler_lack(route):
            try:
                pd = route.request.post_data or ""
            except Exception:
                pd = ""
            if sku_a in pd:
                held_l.append(route)
            else:
                route.continue_()

        page.route(route_pat_l, handler_lack)
        sku_el1 = ui.fill("sku", sku_a)
        trigger_enter(page, sku_el1)
        wait_until(lambda: len(held_l) > 0, timeout=5, page=page)
        sku_el2 = ui.fill("sku", sku_b)
        sku_el2.evaluate("el => el.focus()")
        with page.expect_response(lambda r: "/wms/lackAbnormal/count/list" in r.url, timeout=20000) as info:
            page.keyboard.press("Enter")
        fast_payload_l = req_json(info.value)
        page.wait_for_timeout(500)
        rows_before_l = ui.rows("#lackAbnormalTablePanel")
        if held_l:
            held_l[0].continue_()
        page.wait_for_timeout(1200)
        rows_after_l = ui.rows("#lackAbnormalTablePanel")
        add_result(results, "perf.race.lack.stale_slow_response_ignored",
                   bool(rows_before_l) and rows_after_l == rows_before_l
                   and any(sku_b in r for r in rows_after_l)
                   and all(sku_a not in r for r in rows_after_l),
                   {"sku_a_slow": sku_a, "sku_b_fast": sku_b,
                    "fast_total": total_of(fast_payload_l),
                    "rows_before": rows_before_l[:1], "rows_after": rows_after_l[:1],
                    "loading_visible": page.locator("#lackAbnormalTablePanel .loading-mask:visible").count()})
        page.unroute(route_pat_l, handler_lack)
    except Exception as exc:
        add_result(results, "perf.race.lack.stale_flow.exception", False, {"error": str(exc)})
        try:
            page.unroute(route_pat_l)
        except Exception:
            pass
        for r in list(held_l if 'held_l' in locals() else []):
            try:
                r.continue_()
            except Exception:
                pass

    # ---------- lack race: latest request failure ----------
    route_pat_l = "**/dev-api/wms/lackAbnormal/count/list*"
    try:
        ui.goto(LACK_PATH, "/wms/lackAbnormal/count/list")
        page.locator("#lackAbnormalTablePanel").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(700)
        initial_rows_lf = ui.rows("#lackAbnormalTablePanel")
        held_lf = []

        def handler_lack_fail(route):
            try:
                pd = route.request.post_data or ""
            except Exception:
                pd = ""
            if sku_a in pd:
                held_lf.append(route)
            elif sku_b in pd:
                route.fulfill(status=200, headers={"content-type": "application/json;charset=utf-8"},
                              body=json.dumps({"code": 500, "msg": "模拟最新查询失败"}, ensure_ascii=False))
            else:
                route.continue_()

        page.route(route_pat_l, handler_lack_fail)
        sku_f1 = ui.fill("sku", sku_a)
        trigger_enter(page, sku_f1)
        wait_until(lambda: len(held_lf) > 0, timeout=5, page=page)
        sku_f2 = ui.fill("sku", sku_b)
        sku_f2.evaluate("el => el.focus()")
        with page.expect_response(lambda r: "/wms/lackAbnormal/count/list" in r.url, timeout=20000):
            page.keyboard.press("Enter")
        page.wait_for_timeout(600)
        rows_fail_l = ui.rows("#lackAbnormalTablePanel")
        loading_fail_l = page.locator("#lackAbnormalTablePanel .loading-mask:visible").count()
        if held_lf:
            held_lf[0].continue_()
        page.wait_for_timeout(1200)
        rows_after_lf = ui.rows("#lackAbnormalTablePanel")
        add_result(results, "perf.race.lack.latest_failure_not_overwritten_by_stale",
                   len(held_lf) > 0 and rows_fail_l == initial_rows_lf and rows_after_lf == initial_rows_lf
                   and loading_fail_l == 0,
                   {"initial_rows": initial_rows_lf[:1], "rows_at_failure": rows_fail_l[:1],
                    "rows_after_release": rows_after_lf[:1],
                    "loading_at_failure": loading_fail_l,
                    "loading_after": page.locator("#lackAbnormalTablePanel .loading-mask:visible").count()})
        page.unroute(route_pat_l, handler_lack_fail)
    except Exception as exc:
        add_result(results, "perf.race.lack.latest_failure_flow.exception", False, {"error": str(exc)})
        try:
            page.unroute(route_pat_l)
        except Exception:
            pass
        for r in list(held_lf if 'held_lf' in locals() else []):
            try:
                r.continue_()
            except Exception:
                pass

    # ---------- annual tasks race: stale slow response ignored ----------
    task_a = annual_task_nos_real[0] if annual_task_nos_real else "YC918773356558422050"
    task_b = annual_task_nos_real[1] if len(annual_task_nos_real) > 1 else task_a
    extra["race"]["annual_tasks"] = [task_a, task_b]
    route_pat_a = "**/dev-api/wms/annualInventoryCount/workbench/tasks*"
    try:
        ui.goto(ANNUAL_PATH, "/wms/annualInventoryCount/list")
        page.locator("#annual-count-list").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(500)
        tab = page.locator("[role=tab]:visible").filter(has_text="执行任务").first
        tab.click()
        page.locator("#annual-execution-tasks").wait_for(state="visible", timeout=20000)
        page.wait_for_timeout(900)
        held_a = []

        def handler_annual(route):
            try:
                pd = route.request.post_data or ""
            except Exception:
                pd = ""
            if task_a in pd:
                held_a.append(route)
            else:
                route.continue_()

        page.route(route_pat_a, handler_annual)
        task_el1 = ui.fill("taskNos", task_a)
        trigger_enter(page, task_el1)
        wait_until(lambda: len(held_a) > 0, timeout=5, page=page)
        task_el2 = ui.fill("taskNos", task_b)
        task_el2.evaluate("el => el.focus()")
        with page.expect_response(lambda r: "/wms/annualInventoryCount/workbench/tasks" in r.url, timeout=20000) as info:
            page.keyboard.press("Enter")
        fast_payload_a = req_json(info.value)
        page.wait_for_timeout(500)
        rows_before_a = ui.rows("#annual-execution-tasks")
        if held_a:
            held_a[0].continue_()
        page.wait_for_timeout(1200)
        rows_after_a = ui.rows("#annual-execution-tasks")
        add_result(results, "perf.race.annual_tasks.stale_slow_response_ignored",
                   len(held_a) > 0 and bool(rows_before_a) and rows_after_a == rows_before_a
                   and any(task_b in r for r in rows_after_a)
                   and all(task_a not in r for r in rows_after_a),
                   {"task_a_slow": task_a, "task_b_fast": task_b,
                    "fast_total": total_of(fast_payload_a),
                    "rows_before": rows_before_a[:1], "rows_after": rows_after_a[:1]})
        page.unroute(route_pat_a, handler_annual)
    except Exception as exc:
        add_result(results, "perf.race.annual_tasks.stale_flow.exception", False, {"error": str(exc)})
        try:
            page.unroute(route_pat_a)
        except Exception:
            pass
        for r in list(held_a if 'held_a' in locals() else []):
            try:
                r.continue_()
            except Exception:
                pass

    path, summary = save_results("perf", results, extra)
    print(json.dumps(summary, ensure_ascii=False))
