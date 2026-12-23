"""T-17707 independent API verification: annual count batches, tasks, reference, summary."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from t17707_indep_common import Harness, add_result, save_results, rows_of, total_of, ids_of, sanitize_msg

HX_TASK = "YC918824772782161975"
HX_TASK_ID = "918824772782161975"
HX_BATCH = "YCP918824772761190412"
HX_SOURCE = "PD2026121000008"
NORMAL_TASK = "YC918773356558422050"
NORMAL_TASK_ID = "918773356558422050"
NORMAL_BATCH = "YCP918773324727848964"
NORMAL_BATCH_AUTO = "YCP912698726819237892"


def ok(r):
    return r["http"] == 200 and r["code"] in (200, 0)


def batch_call(h, body=None, page=1, size=100):
    return h.api("POST", "/wms/annualInventoryCount/list", body=body or {},
                 params={"pageNum": page, "pageSize": size})


def task_call(h, body=None, page=1, size=200):
    payload = {"pageNum": page, "pageSize": size}
    if body:
        payload.update(body)
    return h.api("POST", "/wms/annualInventoryCount/workbench/tasks", body=payload)


def fetch_all_batches(h, body, size=100, max_pages=20):
    rows = []
    total = None
    for pg in range(1, max_pages + 1):
        r = batch_call(h, body, pg, size)
        if not ok(r):
            return r, rows, total
        p = r["payload"]
        if total is None:
            total = total_of(p)
        batch = rows_of(p)
        rows.extend(batch)
        if not batch or (total is not None and len(rows) >= total) or len(batch) < size:
            break
    return r, rows, total


def fetch_all_tasks(h, body, size=200, max_pages=20):
    rows = []
    total = None
    for pg in range(1, max_pages + 1):
        r = task_call(h, body, pg, size)
        if not ok(r):
            return r, rows, total
        p = r["payload"]
        if total is None:
            total = total_of(p)
        batch = rows_of(p)
        rows.extend(batch)
        if not batch or (total is not None and len(rows) >= total) or len(batch) < size:
            break
    return r, rows, total


def task_nos(rows):
    out = []
    for x in rows:
        t = x.get("task") if isinstance(x.get("task"), dict) else x
        if t and t.get("taskNo"):
            out.append(str(t.get("taskNo")))
    return out


def task_ids(rows):
    out = []
    for x in rows:
        t = x.get("task") if isinstance(x.get("task"), dict) else x
        if t and t.get("id") is not None:
            out.append(str(t.get("id")))
    return out


def batch_nos(rows):
    return [str(x.get("batchNo")) for x in rows if x.get("batchNo")]


def check_error(r, keyword):
    return r["http"] in (200, 400, 500) and not ok(r) and keyword in str(r.get("msg") or "")


def run(ctx):
    h = Harness(ctx)
    results = []
    extra = {}

    # ---------- batches baseline ----------
    r_b, batches, b_total = fetch_all_batches(h, {}, 100)
    extra["batch_baseline"] = {"code": r_b["code"], "msg": r_b["msg"], "total": b_total,
                               "fetched": len(batches), "row_keys": sorted(batches[0].keys()) if batches else [],
                               "sample": [(x.get("batchNo"), x.get("title"), x.get("method"), x.get("status"),
                                           x.get("sourceNo"), x.get("warehouseNames")) for x in batches[:3]]}
    add_result(results, "annual.batch.base.ok", ok(r_b), {"code": r_b["code"], "msg": r_b["msg"], "total": b_total})
    add_result(results, "annual.batch.base.total_matches_rows",
               b_total is not None and b_total == len(batches) and b_total > 0,
               {"total": b_total, "rows": len(batches)})
    bnos = set(batch_nos(batches))
    add_result(results, "annual.batch.hx_only_absent", HX_BATCH not in bnos,
               {"contains_hx_batch": HX_BATCH in bnos, "total": b_total})
    add_result(results, "annual.batch.non_hx_present", NORMAL_BATCH in bnos and NORMAL_BATCH_AUTO in bnos,
               {"has_normal": NORMAL_BATCH in bnos, "has_normal_auto": NORMAL_BATCH_AUTO in bnos})
    src_nonempty = [x for x in batches if str(x.get("sourceNo") or "").strip()]
    extra["batch_source_nonempty_count"] = len(src_nonempty)
    add_result(results, "annual.batch.sourceNo_data_presence_recorded", True,
               {"nonempty_source_count_in_visible": len(src_nonempty),
                "sample": [(x.get("batchNo"), x.get("sourceNo")) for x in src_nonempty[:3]]})

    # batch hx direct
    for label, body in [
        ("batchNo_hx", {"batchNo": HX_BATCH}),
        ("sourceNo_hx_exact", {"sourceNo": HX_SOURCE}),
        ("sourceNo_hx_fuzzy", {"sourceNo": "PD20261210"}),
        ("title_hx", {"title": "海外仓年度盘点"}),
        ("sourceNo_hx_multi", {"sourceNo": f"{HX_SOURCE},PD2026120900004"}),
    ]:
        r = batch_call(h, body, 1, 20)
        add_result(results, f"annual.batch.hx_direct.{label}.empty", ok(r) and total_of(r["payload"]) == 0,
                   {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})

    # batch pagination
    b_paged = []
    for pg in range(1, 40):
        rp = batch_call(h, {}, pg, 20)
        rows = rows_of(rp["payload"]) if ok(rp) else []
        b_paged.extend(batch_nos(rows))
        if len(rows) < 20 or len(b_paged) >= b_total:
            break
    add_result(results, "annual.batch.pagination.consistent",
               len(b_paged) == b_total and len(set(b_paged)) == b_total
               and set(b_paged) == bnos and HX_BATCH not in set(b_paged),
               {"total": b_total, "paged": len(b_paged), "unique": len(set(b_paged))})

    # batch batchNo field
    r_b1 = batch_call(h, {"batchNo": NORMAL_BATCH}, 1, 20)
    add_result(results, "annual.batch.batchNo.single_valid",
               ok(r_b1) and total_of(r_b1["payload"]) == 1 and batch_nos(rows_of(r_b1["payload"])) == [NORMAL_BATCH],
               {"total": total_of(r_b1["payload"]), "rows": batch_nos(rows_of(r_b1["payload"]))})
    r_b_single2 = batch_call(h, {"batchNo": NORMAL_BATCH_AUTO}, 1, 20)
    r_b_pair = batch_call(h, {"batchNo": f"{NORMAL_BATCH},{NORMAL_BATCH_AUTO}"}, 1, 20)
    b_pair_set = set(batch_nos(rows_of(r_b_pair["payload"])))
    add_result(results, "annual.batch.batchNo.multi_valid",
               ok(r_b_pair) and b_pair_set == {NORMAL_BATCH, NORMAL_BATCH_AUTO},
               {"total": total_of(r_b_pair["payload"]), "rows": sorted(b_pair_set)})
    for sep_name, sep in [("cn_comma", "，"), ("newline", "\n"), ("tab", "\t"), ("space", " "), ("mixed", " ,，\n\t ")]:
        r = batch_call(h, {"batchNo": f" {NORMAL_BATCH}{sep}{NORMAL_BATCH_AUTO} "}, 1, 20)
        add_result(results, f"annual.batch.batchNo.separator.{sep_name}",
                   ok(r) and set(batch_nos(rows_of(r["payload"]))) == b_pair_set,
                   {"total": total_of(r["payload"])})
    r = batch_call(h, {"batchNo": f"{NORMAL_BATCH},{NORMAL_BATCH}"}, 1, 20)
    add_result(results, "annual.batch.batchNo.duplicate_dedupe",
               ok(r) and total_of(r["payload"]) == 1, {"total": total_of(r["payload"])})
    r = batch_call(h, {"batchNo": f"{NORMAL_BATCH},NO_SUCH_BATCH"}, 1, 20)
    add_result(results, "annual.batch.batchNo.mixed_valid_invalid",
               ok(r) and batch_nos(rows_of(r["payload"])) == [NORMAL_BATCH], {"total": total_of(r["payload"])})
    r = batch_call(h, {"batchNo": "NO_BATCH1,NO_BATCH2"}, 1, 20)
    add_result(results, "annual.batch.batchNo.all_invalid_empty",
               ok(r) and total_of(r["payload"]) == 0, {"total": total_of(r["payload"])})
    r = batch_call(h, {"batchNo": ",，  "}, 1, 20)
    add_result(results, "annual.batch.batchNo.only_separators_error",
               check_error(r, "请输入有效的盘点批次号"), {"code": r["code"], "msg": r["msg"]})
    r = batch_call(h, {"batchNo": NORMAL_BATCH[:-1]}, 1, 20)
    add_result(results, "annual.batch.batchNo.exact_no_fuzzy",
               ok(r) and total_of(r["payload"]) == 0, {"total": total_of(r["payload"])})
    for n in (199, 200, 201):
        r = batch_call(h, {"batchNo": ",".join([f"BADB{i:04d}" for i in range(n)])}, 1, 20)
        if n <= 200:
            add_result(results, f"annual.batch.batchNo.{n}_allowed", ok(r) and total_of(r["payload"]) == 0,
                       {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})
        else:
            add_result(results, "annual.batch.batchNo.201_rejected",
                       check_error(r, "200") and "盘点批次号" in str(r.get("msg")), {"code": r["code"], "msg": r["msg"]})
    r = batch_call(h, {"batchNo": "B" * 121}, 1, 20)
    add_result(results, "annual.batch.batchNo.single_over_120_chars_error", not ok(r),
               {"code": r["code"], "msg": r["msg"]})

    # batch sourceNo validation & separators (positive match unavailable if no visible sourceNo data)
    r = batch_call(h, {"sourceNo": ",，  "}, 1, 20)
    add_result(results, "annual.batch.sourceNo.only_separators_error",
               check_error(r, "请输入有效的来源单号"), {"code": r["code"], "msg": r["msg"]})
    r = batch_call(h, {"sourceNo": ",".join([f"BADS{i:04d}" for i in range(201)])}, 1, 20)
    add_result(results, "annual.batch.sourceNo.201_rejected",
               check_error(r, "200") and "来源单号" in str(r.get("msg")), {"code": r["code"], "msg": r["msg"]})
    r = batch_call(h, {"sourceNo": "S" * 65}, 1, 20)
    add_result(results, "annual.batch.sourceNo.single_over_64_chars_error", not ok(r),
               {"code": r["code"], "msg": r["msg"]})
    if len(src_nonempty) >= 1:
        s = str(src_nonempty[0].get("sourceNo"))
        r1 = batch_call(h, {"sourceNo": s}, 1, 20)
        add_result(results, "annual.batch.sourceNo.single_fuzzy_visible", ok(r1) and total_of(r1["payload"]) >= 1,
                   {"sourceNo": s, "total": total_of(r1["payload"])})
    else:
        extra["annual_batch_sourceNo_positive"] = "unverified: visible batches have no non-empty sourceNo"

    # ---------- tasks baseline ----------
    r_t, tasks, t_total = fetch_all_tasks(h, {}, 200)
    extra["task_baseline"] = {"code": r_t["code"], "msg": r_t["msg"], "total": t_total,
                              "fetched": len(tasks), "row_keys": sorted(tasks[0].keys()) if tasks else [],
                              "sample": [(x.get("task", {}).get("taskNo"), x.get("task", {}).get("warehouseId"),
                                          x.get("presentation", {}).get("batchNo")) for x in tasks[:3]]}
    add_result(results, "annual.task.base.ok", ok(r_t), {"code": r_t["code"], "msg": r_t["msg"], "total": t_total})
    add_result(results, "annual.task.base.total_matches_rows",
               t_total is not None and t_total == len(tasks) and t_total > 0,
               {"total": t_total, "rows": len(tasks)})
    tnos = set(task_nos(tasks))
    add_result(results, "annual.task.hx_absent", HX_TASK not in tnos and "1372" not in {str(x.get("task", {}).get("warehouseId")) for x in tasks},
               {"contains_hx_task": HX_TASK in tnos, "total": t_total})
    add_result(results, "annual.task.normal_present", NORMAL_TASK in tnos,
               {"contains_normal": NORMAL_TASK in tnos})
    # table task page sizes in body work
    r_small = task_call(h, {}, 1, 5)
    rows_small = rows_of(r_small["payload"])
    add_result(results, "annual.task.pageSize_body_honored",
               ok(r_small) and len(rows_small) == 5 and total_of(r_small["payload"]) == t_total,
               {"total": total_of(r_small["payload"]), "rows": len(rows_small)})
    r_page2 = task_call(h, {}, 2, 5)
    add_result(results, "annual.task.pageNum_body_honored",
               ok(r_page2) and len(rows_of(r_page2["payload"])) == 5
               and not (set(task_ids(rows_small)) & set(task_ids(rows_of(r_page2["payload"])))),
               {"p1": task_ids(rows_small), "p2": task_ids(rows_of(r_page2["payload"]))})
    # fetch all pages by 50 for pagination consistency
    t_paged = []
    for pg in range(1, 60):
        rp = task_call(h, {}, pg, 50)
        rows = rows_of(rp["payload"]) if ok(rp) else []
        t_paged.extend(task_ids(rows))
        if len(rows) < 50 or len(t_paged) >= t_total:
            break
    add_result(results, "annual.task.pagination.all_pages",
               len(t_paged) == t_total and len(set(t_paged)) == t_total and set(t_paged) == set(task_ids(tasks)),
               {"total": t_total, "paged": len(t_paged), "unique": len(set(t_paged))})

    # task taskNos field
    r_t1 = task_call(h, {"taskNos": NORMAL_TASK}, 1, 20)
    add_result(results, "annual.task.taskNos.single_valid",
               ok(r_t1) and total_of(r_t1["payload"]) == 1 and task_nos(rows_of(r_t1["payload"])) == [NORMAL_TASK],
               {"total": total_of(r_t1["payload"]), "rows": task_nos(rows_of(r_t1["payload"]))})
    other_task = "YC914470594295320586"
    r_t2 = task_call(h, {"taskNos": other_task}, 1, 20)
    r_tpair = task_call(h, {"taskNos": f"{NORMAL_TASK},{other_task}"}, 1, 20)
    t_pair_set = set(task_nos(rows_of(r_tpair["payload"])))
    add_result(results, "annual.task.taskNos.multi_valid",
               ok(r_tpair) and t_pair_set == {NORMAL_TASK, other_task},
               {"total": total_of(r_tpair["payload"]), "rows": sorted(t_pair_set)})
    for sep_name, sep in [("cn_comma", "，"), ("newline", "\n"), ("tab", "\t"), ("space", " "), ("mixed", " ,，\n\t ")]:
        r = task_call(h, {"taskNos": f" {NORMAL_TASK}{sep}{other_task} "}, 1, 20)
        add_result(results, f"annual.task.taskNos.separator.{sep_name}",
                   ok(r) and set(task_nos(rows_of(r["payload"]))) == t_pair_set,
                   {"total": total_of(r["payload"])})
    r = task_call(h, {"taskNos": f"{NORMAL_TASK},{NORMAL_TASK}"}, 1, 20)
    add_result(results, "annual.task.taskNos.duplicate_dedupe",
               ok(r) and total_of(r["payload"]) == 1, {"total": total_of(r["payload"])})
    r = task_call(h, {"taskNos": f"{NORMAL_TASK},NO_SUCH_TASK"}, 1, 20)
    add_result(results, "annual.task.taskNos.mixed_valid_invalid",
               ok(r) and task_nos(rows_of(r["payload"])) == [NORMAL_TASK], {"total": total_of(r["payload"])})
    r = task_call(h, {"taskNos": f"{HX_TASK},{NORMAL_TASK}"}, 1, 20)
    add_result(results, "annual.task.taskNos.hx_mixed_excluded",
               ok(r) and task_nos(rows_of(r["payload"])) == [NORMAL_TASK],
               {"total": total_of(r["payload"])})
    r = task_call(h, {"taskNos": HX_TASK}, 1, 20)
    add_result(results, "annual.task.taskNos.hx_empty", ok(r) and total_of(r["payload"]) == 0,
               {"total": total_of(r["payload"])})
    r = task_call(h, {"taskNos": "NO_TASK1,NO_TASK2"}, 1, 20)
    add_result(results, "annual.task.taskNos.all_invalid_empty", ok(r) and total_of(r["payload"]) == 0,
               {"total": total_of(r["payload"])})
    r = task_call(h, {"taskNos": ",，  "}, 1, 20)
    add_result(results, "annual.task.taskNos.only_separators_error",
               check_error(r, "请输入有效的盘点单号"), {"code": r["code"], "msg": r["msg"]})
    r = task_call(h, {"taskNos": NORMAL_TASK[:-2]}, 1, 20)
    add_result(results, "annual.task.taskNos.exact_no_fuzzy", ok(r) and total_of(r["payload"]) == 0,
               {"total": total_of(r["payload"])})
    for n in (199, 200, 201):
        r = task_call(h, {"taskNos": ",".join([f"BADT{i:04d}" for i in range(n)])}, 1, 20)
        if n <= 200:
            add_result(results, f"annual.task.taskNos.{n}_allowed", ok(r) and total_of(r["payload"]) == 0,
                       {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})
        else:
            add_result(results, "annual.task.taskNos.201_rejected",
                       check_error(r, "200") and "盘点单号" in str(r.get("msg")), {"code": r["code"], "msg": r["msg"]})
    r = task_call(h, {"taskNos": "T" * 121}, 1, 20)
    add_result(results, "annual.task.taskNos.single_over_120_chars_error", not ok(r),
               {"code": r["code"], "msg": r["msg"]})

    # task batchNo field
    r_bn1 = task_call(h, {"batchNo": NORMAL_BATCH}, 1, 50)
    add_result(results, "annual.task.batchNo.single_valid",
               ok(r_bn1) and total_of(r_bn1["payload"]) >= 1
               and all(str(x.get("presentation", {}).get("batchNo")) == NORMAL_BATCH for x in rows_of(r_bn1["payload"])),
               {"total": total_of(r_bn1["payload"])})
    r_bn_hx = task_call(h, {"batchNo": HX_BATCH}, 1, 50)
    add_result(results, "annual.task.batchNo.hx_batch_empty", ok(r_bn_hx) and total_of(r_bn_hx["payload"]) == 0,
               {"total": total_of(r_bn_hx["payload"])})
    r_bn_pair = task_call(h, {"batchNo": f"{NORMAL_BATCH},{NORMAL_BATCH_AUTO}"}, 1, 50)
    bn_pair_ids = set(task_ids(rows_of(r_bn_pair["payload"])))
    r_bn_auto = task_call(h, {"batchNo": NORMAL_BATCH_AUTO}, 1, 50)
    add_result(results, "annual.task.batchNo.multi_valid",
               ok(r_bn_pair) and bn_pair_ids == (set(task_ids(rows_of(r_bn1["payload"]))) | set(task_ids(rows_of(r_bn_auto["payload"])))),
               {"total": total_of(r_bn_pair["payload"]), "auto_total": total_of(r_bn_auto["payload"])})
    for sep_name, sep in [("cn_comma", "，"), ("newline", "\n"), ("tab", "\t"), ("space", " "), ("mixed", " ,，\n\t ")]:
        r = task_call(h, {"batchNo": f" {NORMAL_BATCH}{sep}{NORMAL_BATCH_AUTO} "}, 1, 50)
        add_result(results, f"annual.task.batchNo.separator.{sep_name}",
                   ok(r) and set(task_ids(rows_of(r["payload"]))) == bn_pair_ids,
                   {"total": total_of(r["payload"])})
    r = task_call(h, {"batchNo": f"{NORMAL_BATCH},{NORMAL_BATCH}"}, 1, 50)
    add_result(results, "annual.task.batchNo.duplicate_dedupe",
               ok(r) and set(task_ids(rows_of(r["payload"]))) == set(task_ids(rows_of(r_bn1["payload"]))),
               {"total": total_of(r["payload"])})
    r = task_call(h, {"batchNo": f"{NORMAL_BATCH},NO_SUCH_BATCH"}, 1, 50)
    add_result(results, "annual.task.batchNo.mixed_valid_invalid",
               ok(r) and set(task_ids(rows_of(r["payload"]))) == set(task_ids(rows_of(r_bn1["payload"]))),
               {"total": total_of(r["payload"])})
    r = task_call(h, {"batchNo": "NO_BATCH1,NO_BATCH2"}, 1, 20)
    add_result(results, "annual.task.batchNo.all_invalid_empty", ok(r) and total_of(r["payload"]) == 0,
               {"total": total_of(r["payload"])})
    r = task_call(h, {"batchNo": ",，  "}, 1, 20)
    add_result(results, "annual.task.batchNo.only_separators_error",
               check_error(r, "请输入有效的盘点批次号"), {"code": r["code"], "msg": r["msg"]})
    r = task_call(h, {"batchNo": ",".join([f"BADBN{i:04d}" for i in range(201)])}, 1, 20)
    add_result(results, "annual.task.batchNo.201_rejected",
               check_error(r, "200") and "盘点批次号" in str(r.get("msg")), {"code": r["code"], "msg": r["msg"]})

    # task sourceNo (no visible positive data expected)
    for label, body in [
        ("hx_exact", {"sourceNo": HX_SOURCE}),
        ("hx_fuzzy", {"sourceNo": "PD20261210"}),
        ("hx_multi", {"sourceNo": f"{HX_SOURCE},PD2026120900004"}),
        ("nonexistent", {"sourceNo": "NO_SUCH_SOURCE"}),
        ("only_separators", {"sourceNo": ",，  "}),
    ]:
        r = task_call(h, body, 1, 20)
        if label == "only_separators":
            add_result(results, f"annual.task.sourceNo.{label}.error",
                       check_error(r, "请输入有效的来源单号"), {"code": r["code"], "msg": r["msg"]})
        else:
            add_result(results, f"annual.task.sourceNo.{label}.empty",
                       ok(r) and total_of(r["payload"]) == 0, {"total": total_of(r["payload"]), "code": r["code"], "msg": r["msg"]})
    r = task_call(h, {"sourceNo": ",".join([f"BADS{i:04d}" for i in range(201)])}, 1, 20)
    add_result(results, "annual.task.sourceNo.201_rejected",
               check_error(r, "200") and "来源单号" in str(r.get("msg")), {"code": r["code"], "msg": r["msg"]})

    # task skus
    sku1, sku2 = "MT240027-BK1-XL", "OEb61012-BK1-M-1"
    r_sk1 = task_call(h, {"skus": sku1}, 1, 50)
    add_result(results, "annual.task.skus.single_valid",
               ok(r_sk1) and task_nos(rows_of(r_sk1["payload"])) == [NORMAL_TASK],
               {"sku": sku1, "total": total_of(r_sk1["payload"]), "rows": task_nos(rows_of(r_sk1["payload"]))})
    r_sk2 = task_call(h, {"skus": sku2}, 1, 50)
    add_result(results, "annual.task.skus.single_valid_2",
               ok(r_sk2) and total_of(r_sk2["payload"]) >= 1, {"sku": sku2, "total": total_of(r_sk2["payload"])})
    r_skpair = task_call(h, {"skus": f"{sku1},{sku2}"}, 1, 50)
    sk_pair_ids = set(task_ids(rows_of(r_skpair["payload"])))
    add_result(results, "annual.task.skus.multi_valid",
               ok(r_skpair) and sk_pair_ids == (set(task_ids(rows_of(r_sk1["payload"]))) | set(task_ids(rows_of(r_sk2["payload"])))),
               {"total": total_of(r_skpair["payload"])})
    for sep_name, sep in [("cn_comma", "，"), ("newline", "\n"), ("tab", "\t"), ("space", " "), ("mixed", " ,，\n\t ")]:
        r = task_call(h, {"skus": f" {sku1}{sep}{sku2} "}, 1, 50)
        add_result(results, f"annual.task.skus.separator.{sep_name}",
                   ok(r) and set(task_ids(rows_of(r["payload"]))) == sk_pair_ids,
                   {"total": total_of(r["payload"])})
    r = task_call(h, {"skus": f"{sku1},{sku1}"}, 1, 50)
    add_result(results, "annual.task.skus.duplicate_dedupe",
               ok(r) and set(task_ids(rows_of(r["payload"]))) == set(task_ids(rows_of(r_sk1["payload"]))),
               {"total": total_of(r["payload"])})
    r = task_call(h, {"skus": f"{sku1},NO_SUCH_SKU"}, 1, 50)
    add_result(results, "annual.task.skus.mixed_valid_invalid",
               ok(r) and set(task_ids(rows_of(r["payload"]))) == set(task_ids(rows_of(r_sk1["payload"]))),
               {"total": total_of(r["payload"])})
    r = task_call(h, {"skus": "NO_SKU1,NO_SKU2"}, 1, 20)
    add_result(results, "annual.task.skus.all_invalid_empty", ok(r) and total_of(r["payload"]) == 0,
               {"total": total_of(r["payload"])})
    r = task_call(h, {"skus": ",，  "}, 1, 20)
    add_result(results, "annual.task.skus.only_separators_error",
               check_error(r, "请输入有效的SKU"), {"code": r["code"], "msg": r["msg"]})
    r = task_call(h, {"skus": sku1[:-1]}, 1, 20)
    add_result(results, "annual.task.skus.exact_no_fuzzy", ok(r) and total_of(r["payload"]) == 0,
               {"total": total_of(r["payload"])})
    for n in (199, 200, 201):
        r = task_call(h, {"skus": ",".join([f"BADSK{i:04d}" for i in range(n)])}, 1, 20)
        if n <= 200:
            add_result(results, f"annual.task.skus.{n}_allowed", ok(r) and total_of(r["payload"]) == 0,
                       {"code": r["code"], "msg": r["msg"], "total": total_of(r["payload"])})
        else:
            add_result(results, "annual.task.skus.201_rejected",
                       check_error(r, "200") and "SKU" in str(r.get("msg")), {"code": r["code"], "msg": r["msg"]})

    # task warehouseAreaName
    r_ar_z = task_call(h, {"warehouseAreaName": "Z"}, 1, 100)
    r_ar_z_multi = task_call(h, {"warehouseAreaName": "Z,ZZZZ_NO_AREA"}, 1, 100)
    add_result(results, "annual.task.area.single_fuzzy_vs_multi_exact",
               ok(r_ar_z) and total_of(r_ar_z["payload"]) > 0
               and ok(r_ar_z_multi) and total_of(r_ar_z_multi["payload"]) == 0,
               {"single_fuzzy_Z": total_of(r_ar_z["payload"]), "multi_exact_Z_ZZZZ": total_of(r_ar_z_multi["payload"])})
    r_ar_pair = task_call(h, {"warehouseAreaName": "D,4F"}, 1, 100)
    ar_pair_ids = set(task_ids(rows_of(r_ar_pair["payload"])))
    add_result(results, "annual.task.area.multi_valid_nonempty",
               ok(r_ar_pair) and total_of(r_ar_pair["payload"]) > 0,
               {"total": total_of(r_ar_pair["payload"])})
    for sep_name, sep in [("cn_comma", "，"), ("newline", "\n"), ("tab", "\t"), ("mixed", " ,，\r\n\t ")]:
        r = task_call(h, {"warehouseAreaName": f" D{sep}4F "}, 1, 100)
        add_result(results, f"annual.task.area.separator.{sep_name}",
                   ok(r) and set(task_ids(rows_of(r["payload"]))) == ar_pair_ids,
                   {"total": total_of(r["payload"])})
    r_space = task_call(h, {"warehouseAreaName": "D ZDK"}, 1, 100)
    add_result(results, "annual.task.area.internal_space_not_split",
               ok(r_space) and total_of(r_space["payload"]) == 0,
               {"value": "D ZDK", "total": total_of(r_space["payload"])})
    r = task_call(h, {"warehouseAreaName": "NO_AREA1,NO_AREA2"}, 1, 20)
    add_result(results, "annual.task.area.all_invalid_empty", ok(r) and total_of(r["payload"]) == 0,
               {"total": total_of(r["payload"])})
    r = task_call(h, {"warehouseAreaName": ",，  "}, 1, 20)
    add_result(results, "annual.task.area.only_separators_error",
               check_error(r, "请输入有效的库区"), {"code": r["code"], "msg": r["msg"]})
    r = task_call(h, {"warehouseAreaName": ",".join([f"BADAR{i:04d}" for i in range(201)])}, 1, 20)
    add_result(results, "annual.task.area.201_rejected",
               check_error(r, "200") and "库区" in str(r.get("msg")), {"code": r["code"], "msg": r["msg"]})

    # task combinations & regression filters
    r_combo = task_call(h, {"skus": sku1, "warehouseAreaName": "D", "warehouseIds": "563", "status": "WAIT_APPROVAL"}, 1, 50)
    add_result(results, "annual.task.combination.filters",
               ok(r_combo) and NORMAL_TASK in task_nos(rows_of(r_combo["payload"])),
               {"total": total_of(r_combo["payload"]), "rows": task_nos(rows_of(r_combo["payload"]))})
    r_wh_hx = task_call(h, {"warehouseIds": "1372"}, 1, 50)
    add_result(results, "annual.task.warehouseIds_hx_empty", ok(r_wh_hx) and total_of(r_wh_hx["payload"]) == 0,
               {"total": total_of(r_wh_hx["payload"])})
    r_wh_n = task_call(h, {"warehouseIds": "563"}, 1, 50)
    add_result(results, "annual.task.warehouseIds_normal",
               ok(r_wh_n) and total_of(r_wh_n["payload"]) >= 1
               and all(str(x.get("task", {}).get("warehouseId")) == "563" for x in rows_of(r_wh_n["payload"])),
               {"total": total_of(r_wh_n["payload"])})

    # summary
    r_sum_base = h.api("POST", "/wms/annualInventoryCount/workbench/summary", body={})
    r_sum_sku = h.api("POST", "/wms/annualInventoryCount/workbench/summary", body={"skus": sku1})
    r_sum_hx = h.api("POST", "/wms/annualInventoryCount/workbench/summary", body={"taskNos": HX_TASK})
    r_sum_n = h.api("POST", "/wms/annualInventoryCount/workbench/summary", body={"taskNos": NORMAL_TASK})
    sum_base_data = r_sum_base["payload"].get("data") if isinstance(r_sum_base["payload"], dict) else None
    extra["annual_summary"] = {"base": r_sum_base["payload"], "normal_task": r_sum_n["payload"]}
    add_result(results, "annual.summary.base_ok", ok(r_sum_base),
               {"code": r_sum_base["code"], "msg": r_sum_base["msg"], "data": sum_base_data})
    add_result(results, "annual.summary.hx_task_empty",
               ok(r_sum_hx) and (not isinstance(r_sum_hx["payload"].get("data"), dict) or
                                 all(v in (0, None, "0") for v in r_sum_hx["payload"]["data"].values() if isinstance(v, (int, float, str)))),
               {"payload": r_sum_hx["payload"]})
    add_result(results, "annual.summary.normal_task_ok", ok(r_sum_n),
               {"payload": r_sum_n["payload"]})
    add_result(results, "annual.summary.filtered_sku_ok", ok(r_sum_sku),
               {"payload": r_sum_sku["payload"]})

    # reference
    for label, task_no, should_ok, expected_task in [
        ("hx_task", HX_TASK, True, HX_TASK),
        ("normal_task", NORMAL_TASK, True, NORMAL_TASK),
        ("nonexistent", "YC000000000000000000", True, None),
        ("similar_prefix", HX_TASK[:-1], True, None),
    ]:
        r = h.api("GET", "/wms/annualInventoryCount/workbench/reference", params={"taskNo": task_no})
        rows = rows_of(r["payload"])
        ref_ok = ok(r)
        if should_ok and expected_task:
            got_task = None
            if rows:
                row = rows[0]
                task = row.get("task") if isinstance(row, dict) and isinstance(row.get("task"), dict) else row
                if isinstance(task, dict):
                    got_task = (str(task.get("id")), str(task.get("taskNo")))
            passed = ref_ok and total_of(r["payload"]) == 1 and got_task is not None and got_task[1] == expected_task and got_task[0] == (
                HX_TASK_ID if expected_task == HX_TASK else NORMAL_TASK_ID)
            add_result(results, f"annual.reference.{label}", passed,
                       {"code": r["code"], "total": total_of(r["payload"]), "rows": rows[:1], "got": got_task})
        else:
            passed = ref_ok and total_of(r["payload"]) == 0 and not rows
            add_result(results, f"annual.reference.{label}", passed,
                       {"code": r["code"], "total": total_of(r["payload"]), "rows": rows[:1]})
    r = h.api("GET", "/wms/annualInventoryCount/workbench/reference", params={"taskNo": f"{HX_TASK},{NORMAL_TASK}"})
    add_result(results, "annual.reference.comma_rejected", not ok(r), {"code": r["code"], "msg": r["msg"]})
    r = h.api("GET", "/wms/annualInventoryCount/workbench/reference", params={"taskNo": "Y" * 121})
    add_result(results, "annual.reference.too_long_rejected", not ok(r), {"code": r["code"], "msg": r["msg"]})
    r = h.api("GET", "/wms/annualInventoryCount/workbench/reference", params={"taskNo": "  "})
    add_result(results, "annual.reference.blank_rejected", not ok(r), {"code": r["code"], "msg": r["msg"]})

    # hx task detail accessible
    r_hx_detail = h.api("GET", f"/wms/annualInventoryCount/workbench/tasks/{HX_TASK_ID}")
    detail_data = r_hx_detail["payload"].get("data") if isinstance(r_hx_detail["payload"], dict) else None
    detail_task_no = None
    if isinstance(detail_data, dict):
        ex = detail_data.get("execution") if isinstance(detail_data.get("execution"), dict) else detail_data
        if isinstance(ex, dict):
            detail_task_no = ex.get("taskNo")
            if detail_task_no is None and isinstance(ex.get("task"), dict):
                detail_task_no = ex["task"].get("taskNo")
    add_result(results, "annual.hx_task.detail_accessible",
               ok(r_hx_detail) and str(detail_task_no) == HX_TASK,
               {"code": r_hx_detail["code"], "msg": r_hx_detail["msg"], "taskNo": detail_task_no,
                "data_keys": sorted(detail_data.keys()) if isinstance(detail_data, dict) else None})

    path, summary = save_results("annual", results, extra)
    print("RESULT_FILE", path)
    print("SUMMARY", summary["total"], summary["passed"], summary["failed"])
    for f in summary["failures"]:
        print("FAIL", f["name"], json.dumps(f["detail"], ensure_ascii=False)[:900])
    return {"file": path, "passed": summary["passed"], "failed": summary["failed"], "total": summary["total"]}
