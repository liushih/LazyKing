"""T-18045 全流程演示数据准备（API 造数 + 演示文件）。"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _project_paths import workspace_scripts_dir  # noqa: E402

import t18045_retest as rt  # noqa: E402
import t18045_round2_new_features as nf  # noqa: E402
from probe_step import fetch_all  # noqa: E402

MONTH = os.environ.get("T18045_DEMO_MONTH", "2028-02")
STATE_FILE = workspace_scripts_dir() / "t18045_demo_state.json"
FILES_DIR = workspace_scripts_dir() / "t18045_demo_files"


def find_candidates() -> list[dict]:
    rows = fetch_all("hexin_wms", """
        select i.id, i.in_no, i.in_status, i.company_id, i.warehouse_id, i.warehouse_name,
               d.id, d.sku, d.in_num, coalesce(d.declare_name_cn,''), coalesce(d.declare_unit,''),
               ext.original_sku, p.id, p.plan_no, p.factory_id, p.platform_id, p.package_no,
               p.external_order_no, p.source_type, p.source_no, i.in_time
        from wms_order_in i
        join wms_order_in_detail d on d.in_id=i.id and coalesce(d.del_flag,'0')='0'
        join wms_processing_inbound_line_ext ext on ext.in_detail_id=d.id and coalesce(ext.del_flag,'0')='0'
        join wms_processing_plan p on p.plan_no=i.relation_main_no and coalesce(p.del_flag,'0')='0'
        where i.biz_scenario='processing' and i.in_type2='PROCESS_FINISH_INBOUND'
          and coalesce(i.del_flag,'0')='0' and i.in_status in ('WAIT_LISTING','PART_LISTED','LISTED')
          and ext.original_sku is not null and ext.original_sku <> '' and i.company_id=56
        order by i.id asc
    """)
    active = {
        r[0] for r in fetch_all("hexin_oms", """
            select distinct d.in_no from oms_processing_statement_detail d
            join oms_processing_statement_bill b on b.id=d.statement_bill_id and coalesce(b.del_flag,'0')='0'
            where b.statement_status <> 'VOIDED'
        """)
    }
    out: list[dict] = []
    seen: set[str] = set()
    for r in rows:
        in_no = r[1]
        if in_no in active or in_no in seen:
            continue
        seen.add(in_no)
        (wms_id, _, status, company_id, wh_id, wh_name, detail_id, sku, num,
         dec_name, dec_unit, orig_sku, plan_id, plan_no, factory_id, plan_platform_id,
         package_no, ext_order_no, source_type, source_no, in_time) = r
        snap = {"package_id": "", "platform_id": "", "store_id": "", "store_code": "", "external_order_no": ""}
        if package_no:
            pkgs = fetch_all("hexin_oms", """
                select id, processing_plan_id, platform_id, store_id, store_code,
                       external_order_no, order_no
                from oms_package where package_no=%s and coalesce(del_flag,'0')='0'
            """, (package_no,))
            if len(pkgs) != 1:
                continue
            pk = pkgs[0]
            if pk[1] is not None and str(pk[1]) != str(plan_id):
                continue
            snap = {
                "package_id": str(pk[0]),
                "platform_id": str(pk[2] if pk[2] is not None else plan_platform_id)
                if (pk[2] is not None or plan_platform_id is not None) else "",
                "store_id": str(pk[3]) if pk[3] is not None else "",
                "store_code": pk[4] or "",
                "external_order_no": pk[5] or ext_order_no or "",
            }
        elif source_type != "MANUAL":
            continue
        out.append({
            "wms_id": str(wms_id), "in_no": in_no, "in_status": status,
            "company_id": company_id, "warehouse_id": str(wh_id), "warehouse_name": wh_name,
            "detail_id": str(detail_id), "sku": sku, "num": int(num),
            "orig_sku": orig_sku, "declare_name": dec_name, "declare_unit": dec_unit,
            "plan_id": str(plan_id), "plan_no": plan_no, "factory_id": str(factory_id),
            "in_time": str(in_time), "source_type": source_type, "source_no": source_no,
            "external_order_no": ext_order_no or "", "snapshot": snap,
        })
    return out


def pick_demo_candidates(all_cands: list[dict]) -> tuple[dict, dict, dict, list[dict]]:
    with_pkg = [c for c in all_cands
                if c["snapshot"].get("package_id") and c["snapshot"].get("external_order_no")]
    if len(with_pkg) < 2:
        raise AssertionError(f"可用订单计划候选不足: {len(with_pkg)}")
    a = with_pkg[0]
    b2 = with_pkg[1]
    used = {a["in_no"], b2["in_no"]}
    manual = [c for c in all_cands if c["source_type"] == "MANUAL" and c["in_no"] not in used]
    if not manual:
        raise AssertionError("可用手工计划候选不足")
    b1 = manual[0]
    used.add(b1["in_no"])
    rest_pool = [c for c in all_cands if c["in_no"] not in used]
    rest_pool.sort(key=lambda c: (0 if c["source_type"] == "MANUAL" else 1, c["in_no"]))
    if len(rest_pool) < 6:
        raise AssertionError(f"剩余可用候选不足: {len(rest_pool)}")
    return a, b1, b2, rest_pool[:6]


def main() -> None:
    FILES_DIR.mkdir(parents=True, exist_ok=True)
    for old in FILES_DIR.glob("*"):
        if old.is_file():
            old.unlink()
    c = rt.client()
    init = rt.need(c.get("/oms/processingStatement/init"), "init")
    company = next(x for x in init["companies"] if str(x["id"]) == "56")
    company_name = company["companyName"]
    invoice_company = nf.INVOICE_COMPANY
    all_cands = find_candidates()
    A_c, B1_c, B2_c, rest = pick_demo_candidates(all_cands)
    C_c, D_c, E_c, F_c, G_c, imp_c = rest

    def create(key: str, spec: list[tuple[dict, str, str]]) -> dict:
        rows = [rt.excel_row(invoice_company, cand, excl, incl) for cand, excl, incl in spec]
        res = rt.import_excel(c, MONTH, nf.COMPANY_ID, company_name, "ADD", rows, f"demo_{key}.xlsx")
        data = rt.need(res, f"{key} 导入")
        assert data.get("successCount") == len(rows), data
        nos = data.get("billNos") or []
        assert len(nos) == 1, nos
        bill = rt.find_bill(c, nos[0])
        return {
            "id": bill["id"],
            "statementNo": bill["statementNo"],
            "month": MONTH,
            "candidates": [
                {
                    "in_no": cand["in_no"], "orig_sku": cand["orig_sku"], "num": cand["num"],
                    "plan_no": cand["plan_no"], "external_order_no": cand["snapshot"].get("external_order_no", ""),
                }
                for cand, _excl, _incl in spec
            ],
        }

    A = create("A", [(A_c, "10.00", "11.30")])
    B = create("B", [(B1_c, "20.00", "22.60"), (B2_c, "30.00", "33.90")])
    C = create("C", [(C_c, "5.00", "5.65")])
    D = create("D", [(D_c, "1.00", "1.13")])
    E = create("E", [(E_c, "2.00", "2.26")])
    F = create("F", [(F_c, "3.00", "3.39")])
    G = create("G", [(G_c, "4.00", "4.52")])

    a_details = rt.get_details(c, A["id"])
    a_first = next(d for d in a_details if d.get("inNo") == A_c["in_no"])
    A["in_no"] = A_c["in_no"]
    A["artno"] = a_first.get("artno") or ""
    A["plan_no"] = a_first.get("processingNo") or A_c["plan_no"]
    A["external_order_no"] = A_c["snapshot"].get("external_order_no", "")
    assert A["artno"] and A["external_order_no"], f"A 关键字演示数据缺失: {A}"

    # 演示文件
    (FILES_DIR / "demo_dialog_annex.txt").write_text("demo dialog annex 1", encoding="utf-8")
    (FILES_DIR / "demo_dialog_annex2.txt").write_text("demo dialog annex 2", encoding="utf-8")
    (FILES_DIR / "demo_dialog_inv.png").write_bytes(rt.PNG_BYTES)
    (FILES_DIR / "demo_dialog_inv2.png").write_bytes(rt.PNG_BYTES)
    (FILES_DIR / f"{B['statementNo']}-batch_annex.txt").write_text("demo batch annex 1", encoding="utf-8")
    (FILES_DIR / f"{B['statementNo']}-batch_annex2.txt").write_text("demo batch annex 2", encoding="utf-8")
    (FILES_DIR / f"{B['statementNo']}-batch_inv.png").write_bytes(rt.PNG_BYTES)
    (FILES_DIR / "UNKNOWN999-batch_bad.txt").write_text("bad prefix", encoding="utf-8")
    import_xlsx = FILES_DIR / "demo_import.xlsx"
    import_xlsx.write_bytes(rt.xlsx_bytes([rt.excel_row(invoice_company, imp_c, "7.00", "7.91")]))

    # 失败导入记录（CSV 第 3 物理行负数金额），供导入记录抽屉演示
    bad_row = rt.excel_row(invoice_company, imp_c, "-1.00", "-1.13")
    csv_content = "\ufeff" + ",".join(rt.HEADERS) + "\r\n\r\n" + ",".join(str(v) for v in bad_row) + "\r\n"
    record_name = f"demo_record_bad_{MONTH}.csv"
    res_bad = rt.multipart_post(c, "/oms/processingStatement/import", {
        "settlementMonth": MONTH, "companyId": str(nf.COMPANY_ID),
        "companyName": company_name, "importType": "ADD",
    }, [("file", (record_name, csv_content.encode("utf-8"), "text/csv"))])
    rt.need(res_bad, "创建失败导入记录")
    assert (res_bad.data or {}).get("successCount") == 0, res_bad.data

    state = {
        "ts": str(int(time.time())),
        "month": MONTH,
        "filesDir": str(FILES_DIR),
        "A": A, "B": B, "C": C, "D": D, "E": E, "F": F, "G": G,
        "importCandidate": {"in_no": imp_c["in_no"], "orig_sku": imp_c["orig_sku"], "num": imp_c["num"]},
        "recordFileName": record_name,
    }
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[DEMO-PREP] month={MONTH} A={A['statementNo']} B={B['statementNo']} C={C['statementNo']} "
          f"D={D['statementNo']} E={E['statementNo']} F={F['statementNo']} G={G['statementNo']}", flush=True)
    print(f"[DEMO-PREP] 失败导入返回: {str(res_bad.data)[:200]}", flush=True)
    print(str(STATE_FILE), flush=True)


if __name__ == "__main__":
    main()
