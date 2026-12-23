"""T-17707 independent API verification: daily count, shortage, transfer abnormal."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from t17707_indep_common import (
    Harness, add_result, save_results, rows_of, total_of, ids_of,
)

DS = "2026-12-10 00:00:00"
DE = "2026-12-16 23:59:59"
LS = "2026-11-16"
LE = "2026-12-16"
HX_IDS_EXTRA = {1220, 1221, 1222, 1223, 1224, 1225, 1226, 1227, 1228, 1230, 1231, 1232,
                1233, 1234, 1235, 1236, 1241, 1352, 1353, 1354, 1366, 1367, 1368, 1369,
                1370, 1371, 1372, 1373, 1374, 1376, 1377, 1378, 1379, 1380, 1381, 1382,
                1383, 1384, 912667196033998849, 912903602522275894, 915794445641854991,
                916971947395526659, 918706117733961732, 918706497750487060, 918706807558557738}


def ok(r):
    return r["http"] == 200 and r["code"] in (200, 0)


def daily_call(h, body=None, page=1, size=200):
    return h.api("POST", "/wms/inventoryCount/list", body=body or {}, params={"pageNum": page, "pageSize": size})


def fetch_all_daily(h, body, page_size=200, max_pages=60):
    rows = []
    total = None
    counts = None
    for page in range(1, max_pages + 1):
        r = daily_call(h, body, page, page_size)
        if not ok(r):
            return r, rows, total, counts
        p = r["payload"]
        if total is None:
            total = total_of(p)
            counts = p.get("countByMainStatus") if isinstance(p, dict) else None
        batch = rows_of(p)
        rows.extend(batch)
        if not batch or (total is not None and len(rows) >= total) or len(batch) < page_size:
            break
    return r, rows, total, counts


def lack_call(h, body=None, page=1, size=200):
    return h.api("POST", "/wms/lackAbnormal/count/list", body=body or {},
                 params={"pageNum": page, "pageSize": size})


def fetch_all_lack(h, body, page_size=200, max_pages=30):
    rows = []
    total = None
    for page in range(1, max_pages + 1):
        r = lack_call(h, body, page, page_size)
        if not ok(r):
            return r, rows, total
        p = r["payload"]
        if total is None:
            total = total_of(p)
        batch = rows_of(p)
        rows.extend(batch)
        if not batch or (total is not None and len(rows) >= total) or len(batch) < page_size:
            break
    return r, rows, total


def result_ids(r):
    return set(ids_of(rows_of(r["payload"]))) if ok(r) else set()


def check_error(r, keyword):
    return r["http"] in (200, 400, 500) and not ok(r) and keyword in str(r.get("msg") or "")


def limit_cases(h, fn, field, label, sep_candidates):
    """Run 199/200/201 distinct values for a batch field."""
    out = []
    for n in (199, 200, 201):
        vals = [f"NOPE{n}_{i:04d}" for i in range(n)]
        body = dict(sep_candidates)
        body[field] = ",".join(vals)
        r = fn(body)
        if n <= 200:
            out.append((f"{n}", ok(r) and total_of(r["payload"]) == 0, {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])}))
        else:
            out.append((f"{n}", check_error(r, "200") and label in str(r.get("msg") or ""),
                        {"code": r["code"], "msg": r["msg"]}))
    return out


def run(ctx):
    h = Harness(ctx)
    results = []
    extra = {}

    # ---------- master data baseline ----------
    wh_all = h.api("GET", "/masterdata/warehouse/redis", params={"warehouseCategory": "Logic"})
    wh_rows = rows_of(wh_all["payload"]) or (wh_all["payload"].get("data") if isinstance(wh_all["payload"].get("data"), list) else [])
    hx_ids = {str(w.get("warehouseId") or w.get("id")) for w in wh_rows if str(w.get("warehouseIsHxOverseas")) == "1"}
    hx_names = {str(w.get("warehouseName") or "").strip() for w in wh_rows if str(w.get("warehouseIsHxOverseas")) == "1"}
    hx_ids |= {str(x) for x in HX_IDS_EXTRA}
    extra["hx_logical_count"] = len(hx_ids)
    extra["warehouse_api_ok"] = ok(wh_all)

    # ================= DAILY COUNT =================
    base_body = {"beginCreateTime": DS, "endCreateTime": DE}
    r_base, base_rows, base_total, tab_counts = fetch_all_daily(h, base_body)
    extra["daily_baseline"] = {"code": r_base["code"], "msg": r_base["msg"], "total": base_total,
                               "fetched": len(base_rows), "tabs": tab_counts,
                               "row_keys": sorted(base_rows[0].keys()) if base_rows else []}
    add_result(results, "daily.base.ok", ok(r_base),
               {"code": r_base["code"], "msg": r_base["msg"], "total": base_total})
    add_result(results, "daily.base.total_matches_rows", base_total is not None and base_total == len(base_rows) and base_total > 0,
               {"total": base_total, "rows": len(base_rows)})
    bad_wh = [str(x.get("warehouseId")) for x in base_rows if str(x.get("warehouseId")) in hx_ids]
    bad_name = [str(x.get("warehouseName")) for x in base_rows if str(x.get("warehouseName") or "").strip() in hx_names]
    add_result(results, "daily.base.no_hx_rows", not bad_wh and not bad_name,
               {"bad_wh": bad_wh[:5], "bad_name": bad_name[:5]})
    add_result(results, "daily.base.hx_sample_absent", all(x.get("countNo") != "IC202612161006" for x in base_rows),
               {"contains_hx_1220_IC202612161006": any(x.get("countNo") == "IC202612161006" for x in base_rows)})
    add_result(results, "daily.base.non_hx_present",
               any(x.get("countNo") == "IC202612161004" for x in base_rows) and any(x.get("countNo") == "IC202612161003" for x in base_rows),
               {"sample_count_nos": [x.get("countNo") for x in base_rows[:5]]})
    if isinstance(tab_counts, dict):
        expected_sum = base_total
        def _num(v):
            return int(v) if v is not None else 0
        add_result(results, "daily.tabs.sum_equals_total", sum(_num(v) for v in tab_counts.values()) == expected_sum,
                   {"tabs": tab_counts, "total": base_total})
    else:
        add_result(results, "daily.tabs.sum_equals_total", False, {"tabs": tab_counts})

    # tab counts consistency: each status list total == tab count
    if isinstance(tab_counts, dict):
        for status, cnt in tab_counts.items():
            if int(cnt) <= 0:
                continue
            body = dict(base_body)
            body["mainStatus"] = status
            r = daily_call(h, body, 1, 5)
            t = total_of(r["payload"]) if ok(r) else None
            add_result(results, f"daily.tab.{status}.matches_count", ok(r) and t == int(cnt),
                       {"expected": cnt, "actual": t, "code": r["code"], "msg": r["msg"]})

    # pagination consistency
    p1 = daily_call(h, base_body, 1, 7)
    p2 = daily_call(h, base_body, 2, 7)
    all_paged = []
    for pg in range(1, 20):
        rp = daily_call(h, base_body, pg, 7)
        batch = rows_of(rp["payload"]) if ok(rp) else []
        all_paged.extend(ids_of(batch))
        if len(batch) < 7 or len(all_paged) >= base_total:
            break
    p1_ids = ids_of(rows_of(p1["payload"]))
    p2_ids = ids_of(rows_of(p2["payload"]))
    add_result(results, "daily.pagination.consistent",
               ok(p1) and ok(p2) and total_of(p1["payload"]) == base_total and total_of(p2["payload"]) == base_total
               and len(p1_ids) == 7 and len(p2_ids) == 7 and not (set(p1_ids) & set(p2_ids))
               and len(all_paged) == base_total and len(set(all_paged)) == base_total
               and set(all_paged) == set(ids_of(base_rows))
               and p1["payload"].get("countByMainStatus") == tab_counts,
               {"p1_total": total_of(p1["payload"]), "p2_total": total_of(p2["payload"]),
                "p1_count": len(p1_ids), "p2_count": len(p2_ids), "overlap": len(set(p1_ids) & set(p2_ids)),
                "all_pages_rows": len(all_paged), "unique": len(set(all_paged)), "baseline_ids": base_total})

    # direct hx / excluded warehouse probes
    hx_ref = h.api("GET", "/wms/inventoryCount/reference", params={"countNo": "IC202612161006"})
    hx_count_id = hx_ref["payload"].get("data") if isinstance(hx_ref["payload"], dict) else None
    hx_sku = None
    if hx_count_id:
        det = h.api("GET", f"/wms/inventoryCount/{hx_count_id}/details", params={"pageNum": 1, "pageSize": 20})
        det_rows = rows_of(det["payload"])
        if not det_rows and isinstance(det["payload"].get("data"), dict):
            det_rows = det["payload"]["data"].get("rows") or []
        skus = [str(x.get("sku")) for x in det_rows if x.get("sku")]
        if skus:
            hx_sku = skus[0]
    extra["hx_daily_sample"] = {"reference_code": hx_ref["code"], "count_id": str(hx_count_id) if hx_count_id is not None else None,
                                "sku": hx_sku}
    for label, body in [
        ("countNo", {"countNo": "IC202612161006", "beginCreateTime": DS, "endCreateTime": DE}),
        ("warehouseId_1220", {"warehouseId": 1220, "beginCreateTime": DS, "endCreateTime": DE}),
        ("warehouseId_1372", {"warehouseId": 1372, "beginCreateTime": DS, "endCreateTime": DE}),
        ("sourceNo", {"sourceNo": "BO20261215001145", "beginCreateTime": DS, "endCreateTime": DE}),
        ("no_date_warehouseId_1220", {"warehouseId": 1220}),
    ]:
        r = daily_call(h, body, 1, 20)
        add_result(results, f"daily.hx_direct.{label}.empty", ok(r) and total_of(r["payload"]) == 0,
                   {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})
    if hx_sku:
        r = daily_call(h, {"sku": hx_sku, "beginCreateTime": DS, "endCreateTime": DE}, 1, 20)
        add_result(results, "daily.hx_direct.sku.empty", ok(r) and total_of(r["payload"]) == 0,
                   {"sku": hx_sku, "code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})

    # mixed valid non-hx + hx countNo -> only valid non-hx
    r_mix_hx = daily_call(h, {"countNo": "IC202612161006,IC202612161004", "beginCreateTime": DS, "endCreateTime": DE}, 1, 20)
    mix_rows = rows_of(r_mix_hx["payload"])
    add_result(results, "daily.hx_direct.mixed_valid_only_non_hx",
               ok(r_mix_hx) and total_of(r_mix_hx["payload"]) == 1 and [x.get("countNo") for x in mix_rows] == ["IC202612161004"],
               {"total": total_of(r_mix_hx["payload"]), "countNos": [x.get("countNo") for x in mix_rows]})

    # non-hx domestic/overseas not excluded
    r_1408 = daily_call(h, {"countNo": "IC202609071112"}, 1, 20)
    r_1408_rows = rows_of(r_1408["payload"])
    add_result(results, "daily.non_hx_1408_not_filtered",
               ok(r_1408) and total_of(r_1408["payload"]) == 1 and len(r_1408_rows) == 1 and str(r_1408_rows[0].get("warehouseId")) == "1408",
               {"total": total_of(r_1408["payload"]), "rows": [(x.get("countNo"), x.get("warehouseId")) for x in r_1408_rows]})
    r_phys = daily_call(h, {"physicalWarehouseId": 71, "regionWarehouseId": 250, "beginCreateTime": DS, "endCreateTime": DE}, 1, 20)
    r_phys_rows = rows_of(r_phys["payload"])
    phys_nos = {x.get("countNo") for x in r_phys_rows}
    add_result(results, "daily.warehouse_scope.physical_region_non_hx",
               ok(r_phys) and 0 < total_of(r_phys["payload"]) <= base_total
               and all(str(x.get("warehouseId")) not in hx_ids for x in r_phys_rows)
               and any(x.get("countNo") == "IC202612161004" for x in r_phys_rows)
               and all(x.get("countNo") != "IC202612161001" for x in r_phys_rows),
               {"total": total_of(r_phys["payload"]), "baseline_total": base_total,
                "has_565": any(str(x.get("warehouseId")) == "565" for x in r_phys_rows),
                "excludes_unlinked_910768_161001": "IC202612161001" not in phys_nos})
    r_phys_hx = daily_call(h, {"physicalWarehouseId": 86, "regionWarehouseId": 284}, 1, 20)
    add_result(results, "daily.warehouse_scope.hx_physical_empty", ok(r_phys_hx) and total_of(r_phys_hx["payload"]) == 0,
               {"total": total_of(r_phys_hx["payload"]), "code": r_phys_hx["code"], "msg": r_phys_hx["msg"]})

    # sourceNo single exact (no batch split)
    for label, value, expected in [
        ("exact", "PK261214001014", 1),
        ("trim", "  PK261214001014  ", 1),
        ("prefix_no_match", "PK26121400101", 0),
        ("comma_not_split", "PK261214001014,PK261215001005", 0),
        ("semicolon_not_split", "PK261214001014;PK261215001005", 0),
        ("only_separators", ",,，  ", 0),
        ("nonexistent", "NO_SUCH_SOURCE_XYZ", 0),
    ]:
        r = daily_call(h, {"sourceNo": value, "beginCreateTime": DS, "endCreateTime": DE}, 1, 50)
        t = total_of(r["payload"]) if ok(r) else None
        passed = ok(r) and t == expected
        if label in ("exact", "trim"):
            rows = rows_of(r["payload"])
            passed = passed and all(x.get("countNo") == "IC202612161004" for x in rows)
        add_result(results, f"daily.sourceNo.{label}", passed,
                   {"value": value, "expected": expected, "total": t, "code": r["code"], "msg": r["msg"]})

    # sourceNo combined with warehouse/status
    r_src_combo = daily_call(h, {"sourceNo": "PK261214001014", "warehouseId": 565, "mainStatus": "WAIT_START",
                                 "beginCreateTime": DS, "endCreateTime": DE}, 1, 20)
    add_result(results, "daily.sourceNo.combined_warehouse_status",
               ok(r_src_combo) and total_of(r_src_combo["payload"]) == 1
               and rows_of(r_src_combo["payload"])[0].get("countNo") == "IC202612161004",
               {"total": total_of(r_src_combo["payload"])})

    # ---------- daily countNo batch ----------
    valid_nos = [x.get("countNo") for x in base_rows[:3] if x.get("countNo")]
    a, b = valid_nos[0], valid_nos[1]
    extra["daily_countNo_samples"] = [a, b]
    r_single_a = daily_call(h, {"countNo": a, "beginCreateTime": DS, "endCreateTime": DE}, 1, 50)
    single_a_total = total_of(r_single_a["payload"])
    add_result(results, "daily.countNo.single_valid", ok(r_single_a) and single_a_total == 1,
               {"value": a, "total": single_a_total})
    r_empty = daily_call(h, {"countNo": "", "beginCreateTime": DS, "endCreateTime": DE}, 1, 50)
    add_result(results, "daily.countNo.empty_no_filter", ok(r_empty) and total_of(r_empty["payload"]) == base_total,
               {"total": total_of(r_empty["payload"]), "expected": base_total})
    r_sep = daily_call(h, {"countNo": ",，  ", "beginCreateTime": DS, "endCreateTime": DE}, 1, 20)
    add_result(results, "daily.countNo.only_separators_error", check_error(r_sep, "请输入有效的盘点单号"),
               {"code": r_sep["code"], "msg": r_sep["msg"]})
    r_pair = daily_call(h, {"countNo": f"{a},{b}", "beginCreateTime": DS, "endCreateTime": DE}, 1, 50)
    pair_ids = result_ids(r_pair)
    pair_total = total_of(r_pair["payload"])
    add_result(results, "daily.countNo.multi_valid", ok(r_pair) and pair_total >= 2 and {a, b} <= set(
        x.get("countNo") for x in rows_of(r_pair["payload"])),
        {"values": [a, b], "total": pair_total, "ids": list(pair_ids)})
    for sep_name, sep in [("en_comma", ","), ("cn_comma", "，"), ("newline", "\n"), ("tab", "\t"),
                          ("space", " "), ("mixed", " ,，\n\t "), ("consecutive", ",,，\t \n,")]:
        val = f"  {a}{sep}{sep}{b}  " if sep_name == "consecutive" else f"  {a}{sep}{b}  "
        r = daily_call(h, {"countNo": val, "beginCreateTime": DS, "endCreateTime": DE}, 1, 50)
        add_result(results, f"daily.countNo.separator.{sep_name}",
                   ok(r) and result_ids(r) == pair_ids,
                   {"total": total_of(r["payload"]), "expected_total": pair_total})
    r_dup = daily_call(h, {"countNo": f"{a},{a}, {a}，{a}", "beginCreateTime": DS, "endCreateTime": DE}, 1, 50)
    add_result(results, "daily.countNo.duplicate_dedupe", ok(r_dup) and total_of(r_dup["payload"]) == single_a_total,
               {"total": total_of(r_dup["payload"]), "single_total": single_a_total})
    r_mixed = daily_call(h, {"countNo": f"{a},NOT_EXIST_COUNT_NO", "beginCreateTime": DS, "endCreateTime": DE}, 1, 50)
    add_result(results, "daily.countNo.mixed_valid_invalid",
               ok(r_mixed) and total_of(r_mixed["payload"]) == single_a_total,
               {"total": total_of(r_mixed["payload"]), "expected": single_a_total})
    r_allbad = daily_call(h, {"countNo": "BAD1,BAD2,BAD3", "beginCreateTime": DS, "endCreateTime": DE}, 1, 50)
    add_result(results, "daily.countNo.all_invalid_empty", ok(r_allbad) and total_of(r_allbad["payload"]) == 0,
               {"total": total_of(r_allbad["payload"])})
    r_near = daily_call(h, {"countNo": a[:-1] + "ZZ", "beginCreateTime": DS, "endCreateTime": DE}, 1, 20)
    add_result(results, "daily.countNo.exact_no_fuzzy", ok(r_near) and total_of(r_near["payload"]) == 0,
               {"value": a[:-1] + "ZZ", "total": total_of(r_near["payload"])})
    r_long = daily_call(h, {"countNo": "，".join([f"BAD{i:04d}" for i in range(199)])}, 1, 20)
    add_result(results, "daily.countNo.199_allowed_empty", ok(r_long) and total_of(r_long["payload"]) == 0,
               {"total": total_of(r_long["payload"]), "code": r_long["code"]})
    r_long2 = daily_call(h, {"countNo": ",".join([f"BAD{i:04d}" for i in range(200)])}, 1, 20)
    add_result(results, "daily.countNo.200_allowed_empty", ok(r_long2) and total_of(r_long2["payload"]) == 0,
               {"total": total_of(r_long2["payload"]), "code": r_long2["code"]})
    r_over = daily_call(h, {"countNo": ",".join([f"BAD{i:04d}" for i in range(201)])}, 1, 20)
    add_result(results, "daily.countNo.201_rejected", check_error(r_over, "最多支持 200 个值") and "盘点单号" in str(r_over.get("msg")),
               {"code": r_over["code"], "msg": r_over["msg"]})
    r_dup200 = daily_call(h, {"countNo": ",".join([a] * 201)}, 1, 20)
    add_result(results, "daily.countNo.201_duplicates_deduped_allowed",
               ok(r_dup200) and total_of(r_dup200["payload"]) == single_a_total,
               {"total": total_of(r_dup200["payload"]), "code": r_dup200["code"], "msg": r_dup200["msg"]})

    # ---------- daily SKU ----------
    detail_skus = []
    detail_sources = []
    for cno in ["IC202612151009", "IC202612151006", "IC202612151005", "IC202612161004", "IC202612161003"]:
        ref = h.api("GET", "/wms/inventoryCount/reference", params={"countNo": cno})
        cid = ref["payload"].get("data") if isinstance(ref["payload"], dict) else None
        if not cid:
            continue
        det = h.api("GET", f"/wms/inventoryCount/{cid}/details", params={"pageNum": 1})
        drows = rows_of(det["payload"])
        if not drows and isinstance(det["payload"].get("data"), dict):
            drows = det["payload"]["data"].get("rows") or []
        found = [str(x.get("sku")) for x in drows if x.get("sku")]
        if found:
            detail_sources.append({"countNo": cno, "id": str(cid), "skus": found[:10], "total": total_of(det["payload"]) or det["payload"].get("data", {}).get("total") if isinstance(det["payload"].get("data"), dict) else total_of(det["payload"])})
            for s in found:
                if s not in detail_skus:
                    detail_skus.append(s)
        if len(detail_skus) >= 4:
            break
    extra["daily_detail_skus"] = detail_sources
    if len(detail_skus) >= 2:
        s1, s2 = detail_skus[0], detail_skus[1]
        r_s1 = daily_call(h, {"sku": s1, "beginCreateTime": DS, "endCreateTime": DE}, 1, 50)
        s1_total = total_of(r_s1["payload"])
        r_s1_all = daily_call(h, {"sku": s1}, 1, 50)
        s1_all_total = total_of(r_s1_all["payload"])
        add_result(results, "daily.sku.single_valid", ok(r_s1) and s1_total > 0 and ok(r_s1_all) and s1_all_total >= s1_total,
                   {"sku": s1, "range_total": s1_total, "all_total": s1_all_total})
        r_s1_none = daily_call(h, {"sku": "NO_SUCH_SKU_XYZ"}, 1, 20)
        add_result(results, "daily.sku.single_invalid_empty", ok(r_s1_none) and total_of(r_s1_none["payload"]) == 0,
                   {"total": total_of(r_s1_none["payload"])})
        r_s1_prefix = daily_call(h, {"sku": s1[:-1]}, 1, 20)
        add_result(results, "daily.sku.exact_no_fuzzy_prefix", ok(r_s1_prefix) and total_of(r_s1_prefix["payload"]) == 0,
                   {"value": s1[:-1], "total": total_of(r_s1_prefix["payload"])})
        r_s2 = daily_call(h, {"sku": s2}, 1, 50)
        s2_total = total_of(r_s2["payload"])
        r_spair = daily_call(h, {"sku": f"{s1},{s2}"}, 1, 50)
        pair_sku_ids = result_ids(r_spair)
        add_result(results, "daily.sku.multi_valid_union",
                   ok(r_spair) and total_of(r_spair["payload"]) >= 1,
                   {"skus": [s1, s2], "s1_total": s1_total, "s2_total": s2_total, "pair_total": total_of(r_spair["payload"])})
        for sep_name, sep in [("cn_comma", "，"), ("newline", "\n"), ("tab", "\t"), ("space", " "), ("mixed", " ,，\n\t ")]:
            r = daily_call(h, {"sku": f" {s1}{sep}{s2} "}, 1, 50)
            add_result(results, f"daily.sku.separator.{sep_name}",
                       ok(r) and result_ids(r) == pair_sku_ids,
                       {"total": total_of(r["payload"]), "expected": total_of(r_spair["payload"])})
        r_sdup = daily_call(h, {"sku": f"{s1}, {s1}，{s1}"}, 1, 50)
        add_result(results, "daily.sku.duplicate_dedupe", ok(r_sdup) and total_of(r_sdup["payload"]) == s1_all_total,
                   {"total": total_of(r_sdup["payload"]), "expected": s1_all_total})
        r_smix = daily_call(h, {"sku": f"{s1},NO_SUCH_SKU"}, 1, 50)
        add_result(results, "daily.sku.mixed_valid_invalid", ok(r_smix) and total_of(r_smix["payload"]) == s1_all_total,
                   {"total": total_of(r_smix["payload"]), "expected": s1_all_total})
        r_sbad = daily_call(h, {"sku": "BAD_SKU1,BAD_SKU2"}, 1, 20)
        add_result(results, "daily.sku.all_invalid_empty", ok(r_sbad) and total_of(r_sbad["payload"]) == 0,
                   {"total": total_of(r_sbad["payload"])})
        r_ss = daily_call(h, {"sku": ",，  "}, 1, 20)
        add_result(results, "daily.sku.only_separators_error", check_error(r_ss, "请输入有效的SKU"),
                   {"code": r_ss["code"], "msg": r_ss["msg"]})
        for n in (199, 200, 201):
            r = daily_call(h, {"sku": ",".join([f"BADSKU{i:04d}" for i in range(n)])}, 1, 20)
            if n <= 200:
                passed = ok(r) and total_of(r["payload"]) == 0
                label = f"daily.sku.{n}_allowed"
            else:
                passed = check_error(r, "最多支持 200 个值") and "SKU" in str(r.get("msg"))
                label = "daily.sku.201_rejected"
            add_result(results, label, passed, {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})
        extra["daily_sku_samples"] = [s1, s2]
    else:
        add_result(results, "daily.sku.sample_unavailable", False,
                   {"detail_skus_found": detail_skus, "sources": detail_sources})

    # ---------- daily warehouseAreaName ----------
    r_area_4d = daily_call(h, {"warehouseAreaName": "4D", "beginCreateTime": DS, "endCreateTime": DE}, 1, 100)
    area_4d_rows = rows_of(r_area_4d["payload"])
    area_4d_total = total_of(r_area_4d["payload"])
    extra["daily_area_4d"] = {"total": area_4d_total, "contains_161003": any(x.get("countNo") == "IC202612161003" for x in area_4d_rows)}
    add_result(results, "daily.area.single_fuzzy_4D", ok(r_area_4d) and area_4d_total > 0 and any(
        x.get("countNo") == "IC202612161003" for x in area_4d_rows),
        {"total": area_4d_total, "sample": [x.get("countNo") for x in area_4d_rows[:5]]})
    r_area_d = daily_call(h, {"warehouseAreaName": "D", "beginCreateTime": DS, "endCreateTime": DE}, 1, 100)
    area_d_total = total_of(r_area_d["payload"])
    r_area_d_multi = daily_call(h, {"warehouseAreaName": "D,ZZZZ_NO_AREA", "beginCreateTime": DS, "endCreateTime": DE}, 1, 100)
    area_d_multi_total = total_of(r_area_d_multi["payload"])
    add_result(results, "daily.area.multi_exact_vs_single_fuzzy",
               ok(r_area_d) and area_d_total > 0 and ok(r_area_d_multi) and area_d_multi_total == 0,
               {"single_fuzzy_D_total": area_d_total, "multi_exact_D_ZZZZ_total": area_d_multi_total})
    r_area_pair = daily_call(h, {"warehouseAreaName": "4D,4F", "beginCreateTime": DS, "endCreateTime": DE}, 1, 100)
    area_pair_ids = result_ids(r_area_pair)
    add_result(results, "daily.area.multi_valid_nonempty", ok(r_area_pair) and total_of(r_area_pair["payload"]) > 0,
               {"total": total_of(r_area_pair["payload"])})
    for sep_name, sep in [("cn_comma", "，"), ("newline", "\n"), ("tab", "\t"), ("mixed", " ,，\r\n\t ")]:
        r = daily_call(h, {"warehouseAreaName": f" 4D{sep}4F ", "beginCreateTime": DS, "endCreateTime": DE}, 1, 100)
        add_result(results, f"daily.area.separator.{sep_name}", ok(r) and result_ids(r) == area_pair_ids,
                   {"total": total_of(r["payload"]), "expected": total_of(r_area_pair["payload"])})
    r_area_space = daily_call(h, {"warehouseAreaName": "4D XM01", "beginCreateTime": DS, "endCreateTime": DE}, 1, 50)
    add_result(results, "daily.area.internal_space_not_split", ok(r_area_space) and total_of(r_area_space["payload"]) == 0,
               {"value": "4D XM01", "total": total_of(r_area_space["payload"])})
    r_area_bad = daily_call(h, {"warehouseAreaName": "BADAREA1,BADAREA2", "beginCreateTime": DS, "endCreateTime": DE}, 1, 20)
    add_result(results, "daily.area.all_invalid_empty", ok(r_area_bad) and total_of(r_area_bad["payload"]) == 0,
               {"total": total_of(r_area_bad["payload"])})
    r_area_sep = daily_call(h, {"warehouseAreaName": ",，\n\t"}, 1, 20)
    add_result(results, "daily.area.only_separators_error", check_error(r_area_sep, "请输入有效的库区"),
               {"code": r_area_sep["code"], "msg": r_area_sep["msg"]})
    for n in (199, 200, 201):
        r = daily_call(h, {"warehouseAreaName": ",".join([f"BADAREA{i:04d}" for i in range(n)])}, 1, 20)
        if n <= 200:
            add_result(results, f"daily.area.{n}_allowed", ok(r) and total_of(r["payload"]) == 0,
                       {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})
        else:
            add_result(results, "daily.area.201_rejected", check_error(r, "最多支持 200 个值") and "库区" in str(r.get("msg")),
                       {"code": r["code"], "msg": r["msg"]})
    # combination sku+area intersection
    if len(detail_skus) >= 1:
        s1 = detail_skus[0]
        r_combo = daily_call(h, {"sku": s1, "warehouseAreaName": "4D", "beginCreateTime": DS, "endCreateTime": DE}, 1, 100)
        add_result(results, "daily.combination.sku_and_area",
                   ok(r_combo),
                   {"total": total_of(r_combo["payload"]), "sku_single_total": total_of(daily_call(h, {"sku": s1, "beginCreateTime": DS, "endCreateTime": DE}, 1, 100)["payload"]),
                    "area_4d_total": area_4d_total})

    # invalid audit time range
    r_audit = daily_call(h, {"beginAuditTime": DE, "endAuditTime": DS}, 1, 20)
    add_result(results, "daily.audit_range.invalid_error", check_error(r_audit, "盘点审核时间范围无效"),
               {"code": r_audit["code"], "msg": r_audit["msg"]})

    # ================= LACK ABNORMAL =================
    lack_base_body = {"registerStart": LS, "registerEnd": LE}
    res_l = lack_call(h, lack_base_body, 1, 500)
    lack_rows = rows_of(res_l["payload"]) if ok(res_l) else []
    lack_total = total_of(res_l["payload"])
    if ok(res_l) and lack_total and lack_total > len(lack_rows):
        _, lack_rows, lack_total = fetch_all_lack(h, lack_base_body)
    extra["lack_baseline"] = {"code": res_l["code"], "msg": res_l["msg"], "total": lack_total,
                              "fetched": len(lack_rows), "row_keys": sorted(lack_rows[0].keys()) if lack_rows else []}
    add_result(results, "lack.base.ok", ok(res_l), {"code": res_l["code"], "msg": res_l["msg"], "total": lack_total})
    add_result(results, "lack.base.total_matches_rows", lack_total is not None and lack_total == len(lack_rows) and lack_total > 0,
               {"total": lack_total, "rows": len(lack_rows)})
    bad_lwh = sorted(set(str(x.get("warehouseId")) for x in lack_rows if str(x.get("warehouseId")) in hx_ids))
    bad_lname = sorted(set(str(x.get("warehouseName")) for x in lack_rows if str(x.get("warehouseName") or "").strip() in hx_names))
    add_result(results, "lack.base.no_hx_rows", not bad_lwh and not bad_lname, {"bad_wh": bad_lwh, "bad_name": bad_lname[:5]})
    add_result(results, "lack.base.hx_rows_absent",
               all(str(x.get("warehouseId")) not in {"1220", "1372", "1382", "915794"} for x in lack_rows),
               {"sample_hx_wh_found": bad_lwh})
    add_result(results, "lack.base.non_hx_rows_present",
               any(str(x.get("warehouseId")) == "565" for x in lack_rows),
               {"sample": [(x.get("id"), x.get("warehouseId"), x.get("sku")) for x in lack_rows[:3]]})

    # direct hx probes
    for label, body in [
        ("warehouseId_1220", {"warehouseId": 1220, "registerStart": LS, "registerEnd": LE}),
        ("warehouseId_1372", {"warehouseId": 1372, "registerStart": LS, "registerEnd": LE}),
        ("warehouseId_1220_no_date", {"warehouseId": 1220}),
        ("outboundOrderNo_hx", {"outboundOrderNo": "HD261216000012", "registerStart": LS, "registerEnd": LE}),
        ("lackNo_hx", {"lackNo": "BO20261216001032", "registerStart": LS, "registerEnd": LE}),
    ]:
        r = lack_call(h, body, 1, 20)
        add_result(results, f"lack.hx_direct.{label}.empty", ok(r) and total_of(r["payload"]) == 0,
                   {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})

    # historical missing position display + query
    hist_pos_ob = "WOS26121501610"
    r_hp = lack_call(h, {"outboundOrderNo": hist_pos_ob}, 1, 20)
    hp_rows = rows_of(r_hp["payload"])
    hp_row = next((x for x in hp_rows if str(x.get("id")) == "920576400149393434"), None)
    extra["lack_hist_pos"] = {"total": total_of(r_hp["payload"]), "row": hp_row}
    add_result(results, "lack.historical_position.display_filled",
               ok(r_hp) and hp_row is not None and hp_row.get("positionName") == "4D22-10",
               {"row_id": hp_row.get("id") if hp_row else None, "positionName": hp_row.get("positionName") if hp_row else None,
                "total": total_of(r_hp["payload"])})
    r_hp_filter = lack_call(h, {"positionName": "4D22-10", "registerStart": LS, "registerEnd": LE}, 1, 200)
    hp_filter_ids = result_ids(r_hp_filter)
    add_result(results, "lack.historical_position.filter_includes_fallback",
               ok(r_hp_filter) and "920576400149393434" in hp_filter_ids and total_of(r_hp_filter["payload"]) > 0,
               {"total": total_of(r_hp_filter["payload"]), "contains_hist": "920576400149393434" in hp_filter_ids})
    r_hp_multi = lack_call(h, {"positionName": "4D22-10,4D10-11", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.historical_position.multi_includes_fallback",
               ok(r_hp_multi) and "920576400149393434" in result_ids(r_hp_multi),
               {"total": total_of(r_hp_multi["payload"])})

    # historical missing lackNo display + query
    r_hn = lack_call(h, {"outboundOrderNo": "WOS26111701070"}, 1, 20)
    hn_rows = rows_of(r_hn["payload"])
    hn_row = next((x for x in hn_rows if str(x.get("id")) == "910855868579508282"), None)
    hn_display = hn_row.get("lackNo") if hn_row else None
    extra["lack_hist_lackNo"] = {"total": total_of(r_hn["payload"]), "row": hn_row}
    add_result(results, "lack.historical_lackNo.display_filled",
               ok(r_hn) and hn_row is not None and str(hn_display or "").strip() != "",
               {"row_id": hn_row.get("id") if hn_row else None, "display": hn_display, "lackNo_raw_field": hn_row.get("lackNo") if hn_row else None})
    if hn_display:
        r_hn_filter = lack_call(h, {"lackNo": str(hn_display), "registerStart": LS, "registerEnd": LE}, 1, 200)
        add_result(results, "lack.historical_lackNo.filter_matches_display",
                   ok(r_hn_filter) and "910855868579508282" in result_ids(r_hn_filter),
                   {"lackNo": hn_display, "total": total_of(r_hn_filter["payload"])})
        r_hn_prefix = lack_call(h, {"lackNo": str(hn_display)[:-2]}, 1, 50)
        add_result(results, "lack.lackNo.exact_no_fuzzy_prefix",
                   ok(r_hn_prefix) and total_of(r_hn_prefix["payload"]) == 0,
                   {"value": str(hn_display)[:-2], "total": total_of(r_hn_prefix["payload"])})

    # lack positionName tests
    pos_a, pos_b = "4D22-10", "4D10-11"
    r_pa = lack_call(h, {"positionName": pos_a, "registerStart": LS, "registerEnd": LE}, 1, 200)
    pos_pair_ids = set()
    add_result(results, "lack.positionName.single_fuzzy",
               ok(r_pa) and total_of(r_pa["payload"]) > 0,
               {"value": pos_a, "total": total_of(r_pa["payload"])})
    r_p_prefix = lack_call(h, {"positionName": "4D22", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.positionName.single_fuzzy_prefix",
               ok(r_p_prefix) and total_of(r_p_prefix["payload"]) > 0,
               {"value": "4D22", "total": total_of(r_p_prefix["payload"])})
    r_p_multi_prefix = lack_call(h, {"positionName": "4D22,4D10", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.positionName.multi_exact_prefix_no_match",
               ok(r_p_multi_prefix) and total_of(r_p_multi_prefix["payload"]) == 0,
               {"value": "4D22,4D10", "total": total_of(r_p_multi_prefix["payload"])})
    r_p_pair = lack_call(h, {"positionName": f"{pos_a},{pos_b}", "registerStart": LS, "registerEnd": LE}, 1, 200)
    pos_pair_ids = result_ids(r_p_pair)
    add_result(results, "lack.positionName.multi_valid",
               ok(r_p_pair) and total_of(r_p_pair["payload"]) > 0 and len(pos_pair_ids) > 0,
               {"total": total_of(r_p_pair["payload"])})
    pos_pair_rows = rows_of(r_p_pair["payload"])
    add_result(results, "lack.positionName.multi_results_match_exact",
               all(str(x.get("positionName")) in {pos_a, pos_b} for x in pos_pair_rows) if pos_pair_rows else False,
               {"sample": [(x.get("id"), x.get("positionName")) for x in pos_pair_rows[:5]]})
    # note: fixed value 4D22-10 appears in > 1 position? check results may include 4D22-10 and 4D10-11 only
    for sep_name, sep in [("cn_comma", "，"), ("newline", "\n"), ("crlf", "\r\n"), ("tab", "\t"), ("mixed", " ,，\r\n\t ")]:
        r = lack_call(h, {"positionName": f" {pos_a}{sep}{pos_b} ", "registerStart": LS, "registerEnd": LE}, 1, 200)
        add_result(results, f"lack.positionName.separator.{sep_name}",
                   ok(r) and result_ids(r) == pos_pair_ids,
                   {"total": total_of(r["payload"]), "expected": total_of(r_p_pair["payload"])})
    r_p_space = lack_call(h, {"positionName": f"{pos_a} {pos_b}", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.positionName.internal_space_not_split",
               ok(r_p_space) and total_of(r_p_space["payload"]) == 0,
               {"value": f"{pos_a} {pos_b}", "total": total_of(r_p_space["payload"])})
    r_p_dup = lack_call(h, {"positionName": f"{pos_a},{pos_a}", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.positionName.duplicate_dedupe_single_fuzzy",
               ok(r_p_dup) and total_of(r_p_dup["payload"]) == total_of(r_pa["payload"]),
               {"total": total_of(r_p_dup["payload"]), "single_fuzzy": total_of(r_pa["payload"])})
    r_p_mix = lack_call(h, {"positionName": f"{pos_a},NO_SUCH_POS", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.positionName.mixed_valid_invalid",
               ok(r_p_mix) and result_ids(r_p_mix) <= set(x.get("id") and str(x.get("id")) for x in rows_of(r_pa["payload"]))
               and set(x.get("id") and str(x.get("id")) for x in rows_of(r_p_mix["payload"])) >= {str(x.get("id")) for x in rows_of(r_pa["payload"]) if str(x.get("positionName")) == pos_a},
               {"total": total_of(r_p_mix["payload"]), "single_total": total_of(r_pa["payload"])})
    r_p_bad = lack_call(h, {"positionName": "NO_SUCH_POS1,NO_SUCH_POS2", "registerStart": LS, "registerEnd": LE}, 1, 20)
    add_result(results, "lack.positionName.all_invalid_empty", ok(r_p_bad) and total_of(r_p_bad["payload"]) == 0,
               {"total": total_of(r_p_bad["payload"])})
    r_p_sep = lack_call(h, {"positionName": ",，\n\t"}, 1, 20)
    add_result(results, "lack.positionName.only_separators_error", check_error(r_p_sep, "请输入有效的库位"),
               {"code": r_p_sep["code"], "msg": r_p_sep["msg"]})
    for n in (199, 200, 201):
        r = lack_call(h, {"positionName": ",".join([f"BADPOS{i:04d}" for i in range(n)])}, 1, 20)
        if n <= 200:
            add_result(results, f"lack.positionName.{n}_allowed", ok(r) and total_of(r["payload"]) == 0,
                       {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})
        else:
            add_result(results, "lack.positionName.201_rejected",
                       check_error(r, "最多支持 200 个值") and "库位" in str(r.get("msg")),
                       {"code": r["code"], "msg": r["msg"]})

    # lack sku
    sku1, sku2 = "MT220075-BK1f-S", "B180123-BN5-S"
    r_sk1 = lack_call(h, {"sku": sku1, "registerStart": LS, "registerEnd": LE}, 1, 200)
    sk1_ids = result_ids(r_sk1)
    add_result(results, "lack.sku.single_valid", ok(r_sk1) and total_of(r_sk1["payload"]) > 0 and "920576400149393434" in sk1_ids,
               {"sku": sku1, "total": total_of(r_sk1["payload"])})
    r_sk_none = lack_call(h, {"sku": "NO_SUCH_SKU_XYZ"}, 1, 20)
    add_result(results, "lack.sku.single_invalid_empty", ok(r_sk_none) and total_of(r_sk_none["payload"]) == 0,
               {"total": total_of(r_sk_none["payload"])})
    r_sk_pref = lack_call(h, {"sku": sku1[:-1]}, 1, 50)
    add_result(results, "lack.sku.exact_no_fuzzy_prefix", ok(r_sk_pref) and total_of(r_sk_pref["payload"]) == 0,
               {"value": sku1[:-1], "total": total_of(r_sk_pref["payload"])})
    r_sk2 = lack_call(h, {"sku": sku2, "registerStart": LS, "registerEnd": LE}, 1, 200)
    r_skpair = lack_call(h, {"sku": f"{sku1},{sku2}", "registerStart": LS, "registerEnd": LE}, 1, 200)
    skpair_ids = result_ids(r_skpair)
    add_result(results, "lack.sku.multi_valid_union",
               ok(r_skpair) and skpair_ids == (sk1_ids | result_ids(r_sk2)),
               {"pair_total": total_of(r_skpair["payload"]), "sk1": total_of(r_sk1["payload"]), "sk2": total_of(r_sk2["payload"])})
    for sep_name, sep in [("cn_comma", "，"), ("newline", "\n"), ("tab", "\t"), ("space", " "), ("mixed", " ,，\n\t ")]:
        r = lack_call(h, {"sku": f" {sku1}{sep}{sku2} ", "registerStart": LS, "registerEnd": LE}, 1, 200)
        add_result(results, f"lack.sku.separator.{sep_name}", ok(r) and result_ids(r) == skpair_ids,
                   {"total": total_of(r["payload"]), "expected": total_of(r_skpair["payload"])})
    r_skdup = lack_call(h, {"sku": f"{sku1},{sku1}", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.sku.duplicate_dedupe", ok(r_skdup) and result_ids(r_skdup) == sk1_ids,
               {"total": total_of(r_skdup["payload"])})
    r_skmix = lack_call(h, {"sku": f"{sku1},NO_SUCH_SKU", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.sku.mixed_valid_invalid", ok(r_skmix) and result_ids(r_skmix) == sk1_ids,
               {"total": total_of(r_skmix["payload"])})
    r_skbad = lack_call(h, {"sku": "NO_SKU1,NO_SKU2"}, 1, 20)
    add_result(results, "lack.sku.all_invalid_empty", ok(r_skbad) and total_of(r_skbad["payload"]) == 0,
               {"total": total_of(r_skbad["payload"])})
    r_sks = lack_call(h, {"sku": ",， "}, 1, 20)
    add_result(results, "lack.sku.only_separators_error", check_error(r_sks, "请输入有效的SKU"),
               {"code": r_sks["code"], "msg": r_sks["msg"]})
    for n in (199, 200, 201):
        r = lack_call(h, {"sku": ",".join([f"BADSKU{i:04d}" for i in range(n)])}, 1, 20)
        if n <= 200:
            add_result(results, f"lack.sku.{n}_allowed", ok(r) and total_of(r["payload"]) == 0,
                       {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})
        else:
            add_result(results, "lack.sku.201_rejected", check_error(r, "最多支持 200 个值") and "SKU" in str(r.get("msg")),
                       {"code": r["code"], "msg": r["msg"]})

    # lack countNo
    cn1, cn2 = "IC202612151006", "IC202612151009"
    r_cn1 = lack_call(h, {"countNo": cn1, "registerStart": LS, "registerEnd": LE}, 1, 200)
    cn1_ids = result_ids(r_cn1)
    add_result(results, "lack.countNo.single_valid", ok(r_cn1) and total_of(r_cn1["payload"]) > 0 and "920576400149393434" in cn1_ids,
               {"countNo": cn1, "total": total_of(r_cn1["payload"])})
    r_cn2 = lack_call(h, {"countNo": cn2, "registerStart": LS, "registerEnd": LE}, 1, 200)
    r_cnpair = lack_call(h, {"countNo": f"{cn1},{cn2}", "registerStart": LS, "registerEnd": LE}, 1, 200)
    cn_pair_ids = result_ids(r_cnpair)
    add_result(results, "lack.countNo.multi_valid_union",
               ok(r_cnpair) and cn_pair_ids == (cn1_ids | result_ids(r_cn2)),
               {"total": total_of(r_cnpair["payload"]), "cn1": total_of(r_cn1["payload"]), "cn2": total_of(r_cn2["payload"])})
    for sep_name, sep in [("cn_comma", "，"), ("newline", "\n"), ("tab", "\t"), ("space", " "), ("mixed", " ,，\n\t ")]:
        r = lack_call(h, {"countNo": f" {cn1}{sep}{cn2} ", "registerStart": LS, "registerEnd": LE}, 1, 200)
        add_result(results, f"lack.countNo.separator.{sep_name}", ok(r) and result_ids(r) == cn_pair_ids,
                   {"total": total_of(r["payload"])})
    r_cndup = lack_call(h, {"countNo": f"{cn1},{cn1}", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.countNo.duplicate_dedupe", ok(r_cndup) and result_ids(r_cndup) == cn1_ids,
               {"total": total_of(r_cndup["payload"])})
    r_cnmix = lack_call(h, {"countNo": f"{cn1},NO_SUCH_COUNT", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.countNo.mixed_valid_invalid", ok(r_cnmix) and result_ids(r_cnmix) == cn1_ids,
               {"total": total_of(r_cnmix["payload"])})
    r_cnbad = lack_call(h, {"countNo": "NO_COUNT1,NO_COUNT2"}, 1, 20)
    add_result(results, "lack.countNo.all_invalid_empty", ok(r_cnbad) and total_of(r_cnbad["payload"]) == 0,
               {"total": total_of(r_cnbad["payload"])})
    r_cnpref = lack_call(h, {"countNo": cn1[:-1]}, 1, 50)
    add_result(results, "lack.countNo.exact_no_fuzzy_prefix", ok(r_cnpref) and total_of(r_cnpref["payload"]) == 0,
               {"value": cn1[:-1], "total": total_of(r_cnpref["payload"])})
    r_cnsep = lack_call(h, {"countNo": ",， "}, 1, 20)
    add_result(results, "lack.countNo.only_separators_error", check_error(r_cnsep, "请输入有效的盘点单号"),
               {"code": r_cnsep["code"], "msg": r_cnsep["msg"]})
    for n in (199, 200, 201):
        r = lack_call(h, {"countNo": ",".join([f"BADCN{i:04d}" for i in range(n)])}, 1, 20)
        if n <= 200:
            add_result(results, f"lack.countNo.{n}_allowed", ok(r) and total_of(r["payload"]) == 0,
                       {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})
        else:
            add_result(results, "lack.countNo.201_rejected", check_error(r, "最多支持 200 个值") and "盘点单号" in str(r.get("msg")),
                       {"code": r["code"], "msg": r["msg"]})

    # lack outboundOrderNo
    ob1, ob2 = "WOS26121501610", "WOS26121501393"
    r_ob1 = lack_call(h, {"outboundOrderNo": ob1, "registerStart": LS, "registerEnd": LE}, 1, 200)
    ob1_ids = result_ids(r_ob1)
    add_result(results, "lack.outboundOrderNo.single_valid", ok(r_ob1) and total_of(r_ob1["payload"]) > 0 and "920576400149393434" in ob1_ids,
               {"value": ob1, "total": total_of(r_ob1["payload"])})
    r_ob2 = lack_call(h, {"outboundOrderNo": ob2, "registerStart": LS, "registerEnd": LE}, 1, 200)
    r_obpair = lack_call(h, {"outboundOrderNo": f"{ob1},{ob2}", "registerStart": LS, "registerEnd": LE}, 1, 200)
    ob_pair_ids = result_ids(r_obpair)
    add_result(results, "lack.outboundOrderNo.multi_valid_union",
               ok(r_obpair) and ob_pair_ids == (ob1_ids | result_ids(r_ob2)),
               {"total": total_of(r_obpair["payload"]), "ob1": total_of(r_ob1["payload"]), "ob2": total_of(r_ob2["payload"])})
    for sep_name, sep in [("cn_comma", "，"), ("newline", "\n"), ("tab", "\t"), ("space", " "), ("mixed", " ,，\n\t ")]:
        r = lack_call(h, {"outboundOrderNo": f" {ob1}{sep}{ob2} ", "registerStart": LS, "registerEnd": LE}, 1, 200)
        add_result(results, f"lack.outboundOrderNo.separator.{sep_name}", ok(r) and result_ids(r) == ob_pair_ids,
                   {"total": total_of(r["payload"])})
    r_obdup = lack_call(h, {"outboundOrderNo": f"{ob1},{ob1}", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.outboundOrderNo.duplicate_dedupe", ok(r_obdup) and result_ids(r_obdup) == ob1_ids,
               {"total": total_of(r_obdup["payload"])})
    r_obmix = lack_call(h, {"outboundOrderNo": f"{ob1},NO_SUCH_OUT", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.outboundOrderNo.mixed_valid_invalid", ok(r_obmix) and result_ids(r_obmix) == ob1_ids,
               {"total": total_of(r_obmix["payload"])})
    r_obbad = lack_call(h, {"outboundOrderNo": "NO_OUT1,NO_OUT2"}, 1, 20)
    add_result(results, "lack.outboundOrderNo.all_invalid_empty", ok(r_obbad) and total_of(r_obbad["payload"]) == 0,
               {"total": total_of(r_obbad["payload"])})
    r_obpref = lack_call(h, {"outboundOrderNo": ob1[:-1]}, 1, 50)
    add_result(results, "lack.outboundOrderNo.exact_no_fuzzy_prefix", ok(r_obpref) and total_of(r_obpref["payload"]) == 0,
               {"value": ob1[:-1], "total": total_of(r_obpref["payload"])})
    r_obsep = lack_call(h, {"outboundOrderNo": ",， "}, 1, 20)
    add_result(results, "lack.outboundOrderNo.only_separators_error", check_error(r_obsep, "请输入有效的出库计划"),
               {"code": r_obsep["code"], "msg": r_obsep["msg"]})
    for n in (199, 200, 201):
        r = lack_call(h, {"outboundOrderNo": ",".join([f"BADOB{i:04d}" for i in range(n)])}, 1, 20)
        if n <= 200:
            add_result(results, f"lack.outboundOrderNo.{n}_allowed", ok(r) and total_of(r["payload"]) == 0,
                       {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})
        else:
            add_result(results, "lack.outboundOrderNo.201_rejected", check_error(r, "最多支持 200 个值") and "出库计划" in str(r.get("msg")),
                       {"code": r["code"], "msg": r["msg"]})

    # lack lackNo
    ln1 = str(hn_display) if hn_display else "BO20261215001140"
    ln2 = "BO20261215001044"
    r_ln1 = lack_call(h, {"lackNo": ln1, "registerStart": LS, "registerEnd": LE}, 1, 200)
    ln1_ids = result_ids(r_ln1)
    add_result(results, "lack.lackNo.single_valid", ok(r_ln1) and total_of(r_ln1["payload"]) > 0,
               {"value": ln1, "total": total_of(r_ln1["payload"])})
    r_ln2 = lack_call(h, {"lackNo": ln2, "registerStart": LS, "registerEnd": LE}, 1, 200)
    r_lnpair = lack_call(h, {"lackNo": f"{ln1},{ln2}", "registerStart": LS, "registerEnd": LE}, 1, 200)
    ln_pair_ids = result_ids(r_lnpair)
    add_result(results, "lack.lackNo.multi_valid_union",
               ok(r_lnpair) and ln_pair_ids == (ln1_ids | result_ids(r_ln2)),
               {"total": total_of(r_lnpair["payload"]), "ln1": total_of(r_ln1["payload"]), "ln2": total_of(r_ln2["payload"])})
    for sep_name, sep in [("cn_comma", "，"), ("newline", "\n"), ("tab", "\t"), ("space", " "), ("mixed", " ,，\n\t ")]:
        r = lack_call(h, {"lackNo": f" {ln1}{sep}{ln2} ", "registerStart": LS, "registerEnd": LE}, 1, 200)
        add_result(results, f"lack.lackNo.separator.{sep_name}", ok(r) and result_ids(r) == ln_pair_ids,
                   {"total": total_of(r["payload"])})
    r_lndup = lack_call(h, {"lackNo": f"{ln1},{ln1}", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.lackNo.duplicate_dedupe", ok(r_lndup) and result_ids(r_lndup) == ln1_ids,
               {"total": total_of(r_lndup["payload"])})
    r_lnmix = lack_call(h, {"lackNo": f"{ln1},NO_SUCH_LACK", "registerStart": LS, "registerEnd": LE}, 1, 200)
    add_result(results, "lack.lackNo.mixed_valid_invalid", ok(r_lnmix) and result_ids(r_lnmix) == ln1_ids,
               {"total": total_of(r_lnmix["payload"])})
    r_lnbad = lack_call(h, {"lackNo": "NO_LACK1,NO_LACK2"}, 1, 20)
    add_result(results, "lack.lackNo.all_invalid_empty", ok(r_lnbad) and total_of(r_lnbad["payload"]) == 0,
               {"total": total_of(r_lnbad["payload"])})
    r_lnsep = lack_call(h, {"lackNo": ",， "}, 1, 20)
    add_result(results, "lack.lackNo.only_separators_error", check_error(r_lnsep, "请输入有效的缺货单号"),
               {"code": r_lnsep["code"], "msg": r_lnsep["msg"]})
    for n in (199, 200, 201):
        r = lack_call(h, {"lackNo": ",".join([f"BADLN{i:04d}" for i in range(n)])}, 1, 20)
        if n <= 200:
            add_result(results, f"lack.lackNo.{n}_allowed", ok(r) and total_of(r["payload"]) == 0,
                       {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})
        else:
            add_result(results, "lack.lackNo.201_rejected", check_error(r, "最多支持 200 个值") and "缺货单号" in str(r.get("msg")),
                       {"code": r["code"], "msg": r["msg"]})

    # lack combo filters
    r_combo = lack_call(h, {"sku": sku1, "positionName": pos_a, "warehouseId": 565,
                            "registerStart": LS, "registerEnd": LE, "inventoryStatus": "FINISHED",
                            "lackType": "QC"}, 1, 50)
    combo_rows = rows_of(r_combo["payload"])
    add_result(results, "lack.combination.multi_fields",
               ok(r_combo) and all(str(x.get("warehouseId")) == "565" and str(x.get("sku")) == sku1 for x in combo_rows),
               {"total": total_of(r_combo["payload"]), "rows": [(x.get("sku"), x.get("positionName"), x.get("inventoryStatusName")) for x in combo_rows[:5]]})
    r_time = lack_call(h, {"registerStart": "2026-12-15", "registerEnd": "2026-12-15"}, 1, 200)
    add_result(results, "lack.combination.register_time",
               ok(r_time) and all(str(x.get("registerTime", "")).startswith("2026-12-15") for x in rows_of(r_time["payload"])),
               {"total": total_of(r_time["payload"]), "sample": [x.get("registerTime") for x in rows_of(r_time["payload"])[:3]]})

    # lack pagination
    lp1 = lack_call(h, lack_base_body, 1, 20)
    lp2 = lack_call(h, lack_base_body, 2, 20)
    lack_paged_ids = []
    for pg in range(1, 40):
        rp = lack_call(h, lack_base_body, pg, 20)
        batch = rows_of(rp["payload"]) if ok(rp) else []
        lack_paged_ids.extend(ids_of(batch))
        if len(batch) < 20 or len(lack_paged_ids) >= lack_total:
            break
    add_result(results, "lack.pagination.consistent",
               ok(lp1) and ok(lp2) and total_of(lp1["payload"]) == lack_total and total_of(lp2["payload"]) == lack_total
               and len(rows_of(lp1["payload"])) == 20 and len(rows_of(lp2["payload"])) == 20
               and not (set(ids_of(rows_of(lp1["payload"]))) & set(ids_of(rows_of(lp2["payload"]))))
               and len(lack_paged_ids) == lack_total and len(set(lack_paged_ids)) == lack_total
               and set(lack_paged_ids) == set(ids_of(lack_rows)),
               {"total": lack_total, "p1": len(rows_of(lp1["payload"])), "p2": len(rows_of(lp2["payload"])),
                "all_pages": len(lack_paged_ids), "unique": len(set(lack_paged_ids))})

    # ================= TRANSFER ABNORMAL (OLD GET) =================
    tr_base = {"pageNum": 1, "pageSize": 20, "registerStart": LS, "registerEnd": LE, "lackType": "TRANSFER"}
    r_tr = h.api("GET", "/wms/lackAbnormal/list", params=tr_base)
    tr_rows = rows_of(r_tr["payload"])
    tr_total = total_of(r_tr["payload"])
    extra["transfer_base"] = {"code": r_tr["code"], "msg": r_tr["msg"], "total": tr_total,
                              "row_keys": sorted(tr_rows[0].keys()) if tr_rows else []}
    add_result(results, "transfer.base.ok", ok(r_tr) and tr_total is not None and tr_total > 0,
               {"code": r_tr["code"], "msg": r_tr["msg"], "total": tr_total})
    add_result(results, "transfer.base.lackType_transfer",
               all(str(x.get("lackType") or "").upper() == "TRANSFER" for x in tr_rows),
               {"types": sorted(set(str(x.get("lackType")) for x in tr_rows))})
    # old GET includes hx data when no lackType filter (data range not changed by new count endpoint)
    r_tr_all = h.api("GET", "/wms/lackAbnormal/list", params={"pageNum": 1, "pageSize": 20, "registerStart": LS, "registerEnd": LE})
    tr_all_rows = rows_of(r_tr_all["payload"])
    tr_all_total = total_of(r_tr_all["payload"])
    r_lack_all = lack_call(h, lack_base_body, 1, 20)
    lack_all_total = total_of(r_lack_all["payload"])
    add_result(results, "transfer.isolation.old_get_not_hx_excluded",
               ok(r_tr_all) and tr_all_total is not None and tr_all_total > lack_total,
               {"get_total": tr_all_total, "post_count_total": lack_all_total,
                "hx_wh_in_get": sorted(set(str(x.get("warehouseId")) for x in tr_all_rows if str(x.get("warehouseId")) in hx_ids))[:5]})
    # old GET batch params ignored
    r_tr_lackno = h.api("GET", "/wms/lackAbnormal/list", params={**tr_base, "lackNo": "NO_SUCH_LACK_XYZ"})
    r_tr_countno = h.api("GET", "/wms/lackAbnormal/list", params={**tr_base, "countNo": "NO_SUCH_COUNT_XYZ"})
    r_tr_outno = h.api("GET", "/wms/lackAbnormal/list", params={**tr_base, "outboundOrderNo": "NO_SUCH_OUT_XYZ"})
    add_result(results, "transfer.isolation.new_batch_params_ignored",
               ok(r_tr_lackno) and total_of(r_tr_lackno["payload"]) == tr_total
               and ok(r_tr_countno) and total_of(r_tr_countno["payload"]) == tr_total
               and ok(r_tr_outno) and total_of(r_tr_outno["payload"]) == tr_total,
               {"base": tr_total, "lackNo": total_of(r_tr_lackno["payload"]),
                "countNo": total_of(r_tr_countno["payload"]), "outboundOrderNo": total_of(r_tr_outno["payload"])})
    # old GET positionName whole like, sku comma IN
    r_tr_pos = h.api("GET", "/wms/lackAbnormal/list", params={**tr_base, "positionName": "4D10"})
    r_tr_pos_multi = h.api("GET", "/wms/lackAbnormal/list", params={**tr_base, "positionName": "4D10-11,4D22-10"})
    add_result(results, "transfer.old_behavior.position_like_whole",
               ok(r_tr_pos) and total_of(r_tr_pos["payload"]) > 0
               and ok(r_tr_pos_multi),
               {"single_4D10": total_of(r_tr_pos["payload"]), "comma_whole": total_of(r_tr_pos_multi["payload"])})
    r_tr_sku = h.api("GET", "/wms/lackAbnormal/list", params={**tr_base, "sku": "B180123-BN5-S,MT220075-BK1-S"})
    add_result(results, "transfer.old_behavior.sku_comma_split",
               ok(r_tr_sku) and total_of(r_tr_sku["payload"]) > 0,
               {"total": total_of(r_tr_sku["payload"])})
    # old GET paging
    r_tr_p2 = h.api("GET", "/wms/lackAbnormal/list", params={**tr_base, "pageNum": 2, "pageSize": 5})
    add_result(results, "transfer.pagination",
               ok(r_tr_p2) and total_of(r_tr_p2["payload"]) == tr_total and len(rows_of(r_tr_p2["payload"])) <= 5,
               {"total": total_of(r_tr_p2["payload"]), "rows": len(rows_of(r_tr_p2["payload"]))})

    path, summary = save_results("daily_lack", results, extra)
    print("RESULT_FILE", path)
    print("SUMMARY", summary["total"], summary["passed"], summary["failed"])
    for f in summary["failures"]:
        print("FAIL", f["name"], json.dumps(f["detail"], ensure_ascii=False)[:600])
    return {"file": path, "passed": summary["passed"], "failed": summary["failed"], "total": summary["total"]}
