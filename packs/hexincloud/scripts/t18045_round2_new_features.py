"""T-18045 第二轮新增功能 API 补测：模板/导入记录/CSV/批量上传/ZIP导出/筛选排序/明细分页。"""

from __future__ import annotations

import io
import json
import sys
import time
import traceback
import zipfile
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import t18045_retest as rt  # noqa: E402

hc = rt.hc
need = rt.need
dec = rt.dec
MONTH = "2027-10"
COMPANY_ID = 56
COMPANY_NAME = "厦门和新国际贸易有限公司"
INVOICE_COMPANY = "红红加工厂有限公司"
PNG_BYTES = rt.PNG_BYTES
TS = str(int(time.time()))
REPORT: list[tuple[str, bool, str]] = []
STATEMENT_HEADERS = [
    "结算月份", "对账单号", "对账状态", "开票状态", "委外对账附件", "费用主体", "工厂开票公司",
    "加工工厂", "结算币种", "对账含税金额", "对账不含税金额", "关联完工单数", "关联SKU款数",
    "关联SKU件数", "导入者", "导入时间", "关账审核者", "最新审核时间", "对账确认者", "对账确认时间",
    "提交关账者", "提交关账时间",
]


def record(name: str, passed: bool, detail: object = "") -> None:
    REPORT.append((name, bool(passed), str(detail)))
    print(f"[{'PASS' if passed else 'FAIL'}] {name} {str(detail)[:700]}", flush=True)


def must(name: str, passed: bool, detail: object = "") -> None:
    record(name, passed, detail)
    if not passed:
        raise AssertionError(f"{name}: {detail}")


def soft(name: str, passed: bool, detail: object = "") -> None:
    record(name, passed, detail)


def multipart(c: hc.HexinClient, path: str, fields: dict | None, files: list, params: dict | None = None):
    return rt.multipart_post(c, path, fields, files, params)


def csv_bytes(rows: list[str], blank_after_header: bool = False) -> bytes:
    lines = [",".join(rt.HEADERS)]
    if blank_after_header:
        lines.append("")
    lines.extend(rows)
    return ("\ufeff" + "\r\n".join(lines) + "\r\n").encode("utf-8")


def find_candidates(count: int) -> list[dict]:
    from probe_step import fetch_all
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
    picked: list[dict] = []
    seen: set[str] = set()
    for r in rows:
        if len(picked) >= count:
            break
        in_no = r[1]
        if in_no in active or in_no in seen:
            continue
        seen.add(in_no)
        (wms_id, _, status, company_id, wh_id, wh_name, detail_id, sku, num,
         dec_name, dec_unit, orig_sku, plan_id, plan_no, factory_id, plan_platform_id,
         package_no, ext_order_no, source_type, source_no, in_time) = r
        if not package_no:
            continue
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
        picked.append({
            "wms_id": str(wms_id), "in_no": in_no, "in_status": status,
            "company_id": company_id, "warehouse_id": str(wh_id), "warehouse_name": wh_name,
            "detail_id": str(detail_id), "sku": sku, "num": int(num),
            "orig_sku": orig_sku, "declare_name": dec_name, "declare_unit": dec_unit,
            "plan_id": str(plan_id), "plan_no": plan_no, "factory_id": str(factory_id),
            "in_time": str(in_time), "source_type": source_type, "source_no": source_no,
            "snapshot": {
                "package_id": str(pk[0]),
                "platform_id": str(pk[2] if pk[2] is not None else plan_platform_id)
                if (pk[2] is not None or plan_platform_id is not None) else "",
                "store_id": str(pk[3]) if pk[3] is not None else "",
                "store_code": pk[4] or "",
                "external_order_no": pk[5] or ext_order_no or "",
            },
        })
    must("获取到足够的新鲜入库单候选", len(picked) >= count, len(picked))
    return picked


def auth_get_bytes(c: hc.HexinClient, path: str, params: dict | None = None, timeout: int = 120):
    headers = c._headers()
    return c.session.get(f"{hc.BASE_URL}{path}", params=params, headers=headers, timeout=timeout)


def auth_post_bytes(c: hc.HexinClient, path: str, body: dict, timeout: int = 180):
    headers = c._headers()
    return c.session.post(
        f"{hc.BASE_URL}{path}", data=json.dumps(body, ensure_ascii=False),
        headers=headers, timeout=timeout,
    )


def zip_names(content: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        names = zf.namelist()
        for name in names:
            info = zf.getinfo(name)
            soft(f"ZIP 条目非空 {name}", info.file_size > 0, info.file_size)
        return names


def create_bill_xlsx(c: hc.HexinClient, key: str, rows_spec: list[tuple[dict, str, str]]):
    rows = [rt.excel_row(INVOICE_COMPANY, cand, excl, incl) for cand, excl, incl in rows_spec]
    res = rt.import_excel(c, MONTH, COMPANY_ID, COMPANY_NAME, "ADD", rows, f"round2_{key}.xlsx")
    data = need(res, f"{key} 导入")
    must(f"{key} 导入成功行数", int(data.get("successCount", -1)) == len(rows), data)
    must(f"{key} 无行级错误", not (data.get("errors") or []), data.get("errors"))
    nos = data.get("billNos") or []
    must(f"{key} 返回单个对账单号", len(nos) == 1, nos)
    return rt.find_bill(c, nos[0])


def main() -> None:
    c = rt.client()
    init = need(c.get("/oms/processingStatement/init"), "init")
    invoice_company = next(
        (x["factoryInvoiceCompany"] for x in (init.get("invoiceCompanies") or [])
         if x.get("factoryInvoiceCompany") == INVOICE_COMPANY), None)
    must("init 包含开票公司红红加工厂有限公司", invoice_company == INVOICE_COMPANY,
         [x.get("factoryInvoiceCompany") for x in init.get("invoiceCompanies") or []])
    cands = find_candidates(5)
    X1, X2, X3, X4, X5 = cands[:5]

    # ===== 导入模板 =====
    print("\n===== 导入模板 ===== ", flush=True)
    resp = auth_get_bytes(c, "/oms/processingStatement/importTemplate")
    soft("下载导入模板 HTTP 200", resp.status_code == 200 and len(resp.content) > 0,
         f"status={resp.status_code} len={len(resp.content)} ct={resp.headers.get('content-type')}")
    try:
        wb = load_workbook(io.BytesIO(resp.content), read_only=True, data_only=True)
        rows_tpl = list(wb.active.iter_rows(values_only=True))
        soft("导入模板表头 6 列与导入解析一致",
             bool(rows_tpl) and list(rows_tpl[0]) == list(rt.HEADERS), rows_tpl[0] if rows_tpl else None)
        soft("导入模板无预设数据行", len(rows_tpl) == 1, len(rows_tpl))
    except Exception as ex:
        soft("导入模板可解析为 Excel", False, str(ex))

    # ===== 新建 X（2 明细）/Y（1 明细）xlsx，Z 通过 CSV 新建 =====
    print("\n===== 建立本轮测试对账单 ===== ", flush=True)
    bill_x = create_bill_xlsx(c, "X", [(X1, "10.00", "11.30"), (X2, "20.00", "22.60")])
    bill_y = create_bill_xlsx(c, "Y", [(X3, "50.00", "56.50")])
    xid, yid = int(bill_x["id"]), int(bill_y["id"])
    xno, yno = bill_x["statementNo"], bill_y["statementNo"]
    z_rows = [rt.excel_row(INVOICE_COMPANY, X4, "5.00", "5.65")]
    z_csv = csv_bytes([",".join(str(v) for v in z_rows[0])])
    res_z = multipart(c, "/oms/processingStatement/import", {
        "settlementMonth": MONTH, "companyId": str(COMPANY_ID),
        "companyName": COMPANY_NAME, "importType": "ADD",
    }, [("file", ("round2_Z.csv", z_csv, "text/csv"))])
    data_z = need(res_z, "CSV 新建 Z")
    soft("CSV 导入成功行数", int(data_z.get("successCount", -1)) == 1 and not (data_z.get("errors") or []), data_z)
    z_nos = data_z.get("billNos") or []
    must("CSV 导入返回单个对账单号", len(z_nos) == 1, z_nos)
    bill_z = rt.find_bill(c, z_nos[0])
    zid, zno = int(bill_z["id"]), bill_z["statementNo"]

    # ===== CSV 物理行号 + 导入记录 =====
    print("\n===== CSV 行号与导入记录 ===== ", flush=True)
    bad_row = rt.excel_row(INVOICE_COMPANY, X5, "-1.00", "1.13")
    bad_csv = csv_bytes([",".join(str(v) for v in bad_row)], blank_after_header=True)
    res_bad = multipart(c, "/oms/processingStatement/import", {
        "settlementMonth": MONTH, "companyId": str(COMPANY_ID),
        "companyName": COMPANY_NAME, "importType": "ADD",
    }, [("file", ("round2_bad.csv", bad_csv, "text/csv"))])
    soft("CSV 负数金额导入返回行级错误",
         res_bad.ok and (res_bad.data or {}).get("successCount") == 0
         and bool((res_bad.data or {}).get("errors")), f"{res_bad}")
    bad_errs = (res_bad.data or {}).get("errors") or []
    soft("CSV 错误行号为物理第 3 行（含空行）",
         bool(bad_errs) and all(int(e.get("row", -1)) == 3 for e in bad_errs), bad_errs)
    soft("CSV 负数金额错误文案含不含税金额必须为数字",
         any("不含税金额必须为数字" in str(e.get("message")) for e in bad_errs), bad_errs)

    rec_list = c.get("/oms/processingStatement/importRecord/list", {
        "pageNum": 1, "pageSize": 20, "monthAt": MONTH, "fileName": "round2_bad.csv"})
    soft("导入记录列表按月份+文件名查询成功", rec_list.ok, f"code={rec_list.code} msg={rec_list.msg}")
    rec_rows = rec_list.raw.get("rows") or []
    soft("失败导入生成 FAILED 记录且行数/失败数正确",
         len(rec_rows) == 1 and rec_rows[0].get("importStatus") == "FAILED"
         and int(rec_rows[0].get("totalRows", -1)) == 1
         and int(rec_rows[0].get("successRows", -1)) == 0
         and int(rec_rows[0].get("failRows", -1)) == 1,
         rec_rows[:1])
    if rec_rows:
        bad_rec_id = rec_rows[0]["id"]
        rec_detail = c.get(f"/oms/processingStatement/importRecord/{bad_rec_id}")
        detail_data = need(rec_detail, "导入记录详情")
        fail_detail = detail_data.get("failDetail") or []
        soft("导入记录详情返回失败行 RowNum=3",
             len(fail_detail) >= 1 and int(fail_detail[0].get("rowNum", -1)) == 3
             and "不含税金额必须为数字" in str(fail_detail[0].get("reason")),
             fail_detail[:2])
        soft("导入记录详情 bizType 为委外加工对账单",
             (detail_data.get("record") or {}).get("bizType") == "processingStatement",
             (detail_data.get("record") or {}).get("bizType"))
    else:
        bad_rec_id = None
    ok_recs = c.get("/oms/processingStatement/importRecord/list", {
        "pageNum": 1, "pageSize": 20, "monthAt": MONTH, "fileName": "round2_X.xlsx"})
    ok_rows = ok_recs.raw.get("rows") or []
    soft("成功导入记录为 DONE 且成功行数=2",
         len(ok_rows) == 1 and ok_rows[0].get("importStatus") == "DONE"
         and int(ok_rows[0].get("successRows", -1)) == 2
         and int(ok_rows[0].get("failRows", -1)) == 0, ok_rows[:1])
    rec_none = c.get("/oms/processingStatement/importRecord/999999999999999999")
    soft("查询不存在导入记录被拒绝",
         (not rec_none.ok) and "导入记录不存在" in (rec_none.msg or ""),
         f"code={rec_none.code} msg={rec_none.msg}")

    # ===== 附件批量上传 =====
    print("\n===== 附件批量上传 ===== ", flush=True)
    def attach_list(bill_id):
        return need(c.get("/oms/processingStatement/attachment/list", {"billId": bill_id}), "附件列表") or []

    def batch_attach(files: list[tuple[str, bytes]], is_cover=False, is_confirm=False):
        return multipart(c, "/oms/processingStatement/attachment/batchUpload", {
            "isCover": "true" if is_cover else "false",
            "isConfirm": "true" if is_confirm else "false",
        }, [("files", (name, content, "text/plain")) for name, content in files])

    res = batch_attach([(f"{xno}-annex1.txt", b"annex one")])
    data = need(res, "附件批量上传首文件")
    soft("附件批量上传成功计数=1", data.get("successCount") == 1 and data.get("failCount") == 0
         and data.get("billNos") == [xno], data)
    a1 = attach_list(xid)
    soft("附件列表返回 1 个且主表附件已上传",
         len(a1) == 1 and rt.get_bill(c, xid).get("attachmentStatus") == "UPLOADED", a1)
    old_oss_id = str(a1[0].get("ossId")) if a1 else ""

    res = batch_attach([(f"{xno}-annex1.txt", b"annex one dup")], is_cover=False)
    data = need(res, "附件重复上传不带覆盖")
    soft("同名附件不覆盖上传失败",
         data.get("successCount") == 0 and data.get("failCount") == 1
         and any("附件重复上传" in str(e.get("message")) for e in data.get("errors") or []), data)
    soft("重复上传失败后附件仍 1 个", len(attach_list(xid)) == 1, len(attach_list(xid)))

    res = batch_attach([(f"{xno}-annex1.txt", b"annex one covered")], is_cover=True)
    data = need(res, "附件覆盖上传")
    soft("同名附件覆盖上传成功", data.get("successCount") == 1 and data.get("failCount") == 0, data)
    a2 = attach_list(xid)
    soft("覆盖后同名附件仍 1 个且 OSS 已替换",
         len(a2) == 1 and str(a2[0].get("ossId")) != old_oss_id, a2)
    soft("覆盖后附件列表文件名仍为原名",
         len(a2) == 1 and a2[0].get("fileName") == f"{xno}-annex1.txt", a2)

    res = batch_attach([
        (f"{xno}-annex2.txt", b"annex two"),
        ("UNKNOWN999-annex.txt", b"bad prefix"),
        (f"{xno}-bad.exe", b"bad ext"),
    ])
    data = need(res, "附件混合批量上传")
    soft("附件混合批量上传部分成功",
         data.get("successCount") == 1 and data.get("failCount") == 2
         and len(data.get("errors") or []) == 2, data)
    soft("未知对账单号前缀错误提示",
         any("系统不存在" in str(e.get("message")) for e in data.get("errors") or []), data.get("errors"))
    soft("不支持附件格式错误提示",
         any("不支持的附件格式" in str(e.get("message")) for e in data.get("errors") or []), data.get("errors"))

    res = batch_attach([(f"{xno}-annex3.txt", b"annex three confirm")], is_confirm=True)
    data = need(res, "附件上传并自动确认")
    soft("附件自动确认上传成功", data.get("successCount") == 1, data)
    bx = rt.get_bill(c, xid)
    soft("附件 isConfirm 上传后主表自动变已对账并写确认人时间",
         bx.get("statementStatus") == "RECONCILED" and bx.get("confirmBy") is not None
         and bool(bx.get("confirmName")) and bool(bx.get("confirmTime")),
         {k: bx.get(k) for k in ("statementStatus", "confirmBy", "confirmName", "confirmTime")})
    soft("X 附件列表共 3 个", len(attach_list(xid)) == 3, len(attach_list(xid)))
    empty_att = multipart(c, "/oms/processingStatement/attachment/batchUpload", {
        "isCover": "false", "isConfirm": "false"},
        [("files", ("empty.txt", b"", "text/plain"))])
    soft("附件批量上传空文件被拒绝", (not empty_att.ok) and "请选择要上传的附件" in (empty_att.msg or ""),
         f"code={empty_att.code} msg={empty_att.msg}")

    # ===== 发票批量上传 + 手工补填 + 金额校验 + 下载 =====
    print("\n===== 发票批量上传与发票下载 ===== ", flush=True)
    need(c.post("/oms/processingStatement/confirm", [yid]), "确认对账 Y")

    def inv_list(bill_id):
        return need(c.get("/oms/processingStatement/invoice/list", {"billId": bill_id}), "发票列表") or []

    def batch_invoice(files: list[tuple[str, bytes, str]], is_cover=False):
        return multipart(c, "/oms/processingStatement/invoice/batchUpload", {
            "isCover": "true" if is_cover else "false",
        }, [("files", (name, content, mime)) for name, content, mime in files])

    res = batch_invoice([(f"{yno}-inv1.png", PNG_BYTES, "image/png")])
    data = need(res, "发票批量上传首张")
    soft("发票批量上传成功计数=1", data.get("successCount") == 1 and data.get("failCount") == 0
         and data.get("billNos") == [yno], data)
    invs = inv_list(yid)
    soft("Y 发票列表 1 张且 OCR 状态/文件地址存在",
         len(invs) == 1 and invs[0].get("ocrStatus") in ("NORMAL", "ABNORMAL")
         and bool(invs[0].get("fileUrl")), invs)
    inv1_id = int(invs[0]["id"]) if invs else None

    res = batch_invoice([
        (f"{yno}-inv2.png", PNG_BYTES, "image/png"),
        ("UNKNOWN999-inv.png", PNG_BYTES, "image/png"),
        (f"{yno}-bad.txt", b"bad", "text/plain"),
    ])
    data = need(res, "发票混合批量上传")
    soft("发票混合批量上传部分成功",
         data.get("successCount") == 1 and data.get("failCount") == 2
         and len(data.get("errors") or []) == 2, data)
    invs2 = inv_list(yid)
    soft("Y 发票列表 2 张", len(invs2) == 2, len(invs2))
    inv2_id = int(next(x["id"] for x in invs2 if int(x["id"]) != inv1_id)) if inv1_id and len(invs2) == 2 else None

    inv_no = f"R2INV{TS}1"
    if inv1_id:
        upd = {
            "id": inv1_id, "statementBillId": yid, "invoiceNo": inv_no,
            "totalAmount": 100.00, "subtotalAmount": 88.50, "subtotalTax": 11.50,
            "issueDate": "2026-12-20",
        }
        res = c.post("/oms/processingStatement/invoice/update", upd)
        soft("手工补填发票成功", res.ok, f"code={res.code} msg={res.msg}")
        inv_after = next((x for x in inv_list(yid) if int(x["id"]) == inv1_id), None)
        soft("补填后发票字段生效且异常状态转 NORMAL/清空 errMsg",
             inv_after is not None and inv_after.get("invoiceNo") == inv_no
             and inv_after.get("ocrStatus") == "NORMAL" and not inv_after.get("ocrErrMsg")
             and dec(inv_after.get("totalAmount")) == Decimal("100.00"),
             {k: inv_after.get(k) for k in ("invoiceNo", "ocrStatus", "ocrErrMsg", "totalAmount")}
             if inv_after else None)
        for field, label, value in (
            ("totalAmount", "含税总额", -1.00),
            ("subtotalAmount", "不含税金额", -1.00),
            ("subtotalTax", "税额", -1.00),
            ("totalAmount", "含税总额", 10.123),
            ("totalAmount", "含税总额", 10000000000000000),
        ):
            payload = dict(upd)
            payload[field] = value
            bad = c.post("/oms/processingStatement/invoice/update", payload)
            expect_text = "不能为负数" if value == -1.00 else ("最多支持两位小数" if value == 10.123 else "超出范围")
            soft(f"发票编辑 {label}={value} 被拒绝且提示{expect_text}",
                 (not bad.ok) and expect_text in (bad.msg or ""),
                 f"ok={bad.ok} code={bad.code} msg={bad.msg}")
        if inv2_id:
            need(c.post("/oms/processingStatement/invoice/delete",
                        params={"billId": yid, "invoiceId": inv2_id}), "删除异常发票2")
        by = rt.get_bill(c, yid)
        soft("清理异常发票后主表开票/识别状态恢复 INVOICED/NORMAL",
             by.get("invoiceStatus") == "INVOICED" and by.get("invoiceOcrStatus") == "NORMAL",
             {k: by.get(k) for k in ("invoiceStatus", "invoiceOcrStatus")})
        soft("发票明细接口可调用", isinstance(c.get("/oms/processingStatement/invoice/details",
                                                    {"invoiceIds": str(inv1_id)}).data, list))

        resp = auth_get_bytes(c, "/oms/processingStatement/invoice/download",
                              {"billId": yid, "invoiceIds": str(inv1_id)})
        soft("单张发票下载 HTTP 200 且为 ZIP",
             resp.status_code == 200 and len(resp.content) > 0
             and resp.content[:2] == b"PK",
             f"status={resp.status_code} len={len(resp.content)} ct={resp.headers.get('content-type')}")
        if resp.status_code == 200 and resp.content[:2] == b"PK":
            names = zip_names(resp.content)
            soft("单张发票 ZIP 含 1 个条目且名称含对账单号",
                 len(names) == 1 and yno in names[0], names)
        resp = auth_get_bytes(c, "/oms/processingStatement/invoice/download", {"billId": yid})
        soft("按对账单下载全部有效发票 ZIP HTTP 200",
             resp.status_code == 200 and resp.content[:2] == b"PK", f"status={resp.status_code}")

    # ===== 列表筛选与排序、明细分页 =====
    print("\n===== 列表筛选/排序与明细分页 ===== ", flush=True)
    def list_rows(params: dict):
        raw = rt.list_raw(c, {"pageNum": 1, "pageSize": 200, **params})
        return raw, raw.get("rows") or []

    raw, rows = list_rows({"id": xid})
    soft("列表 id 过滤返回唯一指定对账单",
         len(rows) == 1 and str(rows[0]["id"]) == str(xid), [r.get("statementNo") for r in rows])
    raw, rows = list_rows({"settlementMonth": MONTH, "statementNo": xno})
    soft("列表单号模糊查询命中 X",
         any(str(r["id"]) == str(xid) for r in rows), len(rows))
    raw, rows = list_rows({"settlementMonth": MONTH, "keywordType": "statementNo", "keyword": xno})
    soft("keywordType=statementNo 精确命中 X",
         len(rows) == 1 and str(rows[0]["id"]) == str(xid), [r.get("statementNo") for r in rows])
    raw, rows = list_rows({"settlementMonth": MONTH, "keywordType": "statementNo",
                           "keyword": f"{xno},{yno}"})
    soft("keywordType=statementNo 逗号多值精确命中 X/Y",
         {str(r["id"]) for r in rows} == {str(xid), str(yid)},
         [r.get("statementNo") for r in rows])
    x_details_all = rt.get_details(c, xid)
    x_artno = next((d.get("artno") for d in x_details_all
                    if d.get("inNo") == X1["in_no"] and d.get("artno")), None)
    soft("X 明细返回工厂货号 artno", bool(x_artno), [d.get("artno") for d in x_details_all])
    for kw_type, kw_value, label in (
        ("inNo", X1["in_no"], "入库单号"),
        ("artno", x_artno, "工厂货号"),
        ("processingNo", X1["plan_no"], "加工计划号"),
        ("externalOrderNo", X1["snapshot"]["external_order_no"], "外部单号"),
    ):
        raw, rows = list_rows({"settlementMonth": MONTH, "keywordType": kw_type, "keyword": kw_value})
        soft(f"keywordType={kw_type} 命中 X（{label}）",
             any(str(r["id"]) == str(xid) for r in rows), [r.get("statementNo") for r in rows])
    for legacy_type, kw_value in (
        ("reconciliation_code", xno),
        ("in_no", X1["in_no"]),
        ("artno", x_artno),
        ("processing_no", X1["plan_no"]),
        ("plat_order_id", X1["snapshot"]["external_order_no"]),
    ):
        raw, rows = list_rows({"settlementMonth": MONTH, "keywordType": legacy_type, "keyword": kw_value})
        soft(f"旧ERP关键字类型 {legacy_type} 兼容命中 X",
             any(str(r["id"]) == str(xid) for r in rows), [r.get("statementNo") for r in rows])
    res_bad_kw = c.get("/oms/processingStatement/list", {
        "pageNum": 1, "pageSize": 10, "keywordType": "badType", "keyword": "abc"})
    soft("非法 keywordType 被拒绝并提示关键字查询类型不正确",
         (not res_bad_kw.ok) and "关键字查询类型不正确" in (res_bad_kw.msg or ""),
         f"ok={res_bad_kw.ok} code={res_bad_kw.code} msg={res_bad_kw.msg}")
    raw, rows = list_rows({"settlementMonth": MONTH, "statementStatuses": ["UNRECONCILED", "RECONCILED"]})
    soft("statementStatuses 多选筛选返回 X/Y/Z",
         {str(r["id"]) for r in rows} >= {str(xid), str(yid), str(zid)},
         [r.get("statementNo") for r in rows])
    raw, rows = list_rows({"settlementMonth": MONTH, "factoryIds": [int(X1["factory_id"])]})
    soft("factoryIds 集合筛选命中 X",
         any(str(r["id"]) == str(xid) for r in rows), len(rows))
    raw, rows = list_rows({"settlementMonth": MONTH,
                           "factoryInvoiceCompanyIds": [int(bill_x["factoryInvoiceCompanyId"])]})
    soft("factoryInvoiceCompanyIds 筛选命中 X/Y/Z",
         {str(r["id"]) for r in rows} >= {str(xid), str(yid), str(zid)}, len(rows))
    raw, rows = list_rows({"settlementMonthFrom": MONTH, "settlementMonthTo": MONTH,
                           "companyId": COMPANY_ID})
    soft("月份区间+费用主体筛选只返回 MONTH 的费用主体56数据",
         len(rows) >= 3 and all(r.get("settlementMonth") == MONTH
                                and str(r.get("companyId")) == str(COMPANY_ID) for r in rows),
         sorted({r.get("settlementMonth") for r in rows}))

    raw, rows = list_rows({"settlementMonth": MONTH, "orderByColumn": "settlementAmountInclTax",
                           "isAsc": "desc"})
    soft("列表按含税金额倒序 Y 在 X 前",
         len(rows) >= 2 and {str(r["id"]) for r in rows[:2]} == {str(yid), str(xid)}
         and str(rows[0]["id"]) == str(yid),
         [(r["statementNo"], r.get("settlementAmountInclTax")) for r in rows])
    raw, rows = list_rows({"settlementMonth": MONTH, "orderByColumn": "settlementAmountInclTax",
                           "isAsc": "asc"})
    soft("列表按含税金额正序 Z/X/Y 依次排列",
         [str(r["id"]) for r in rows if str(r["id"]) in {str(zid), str(xid), str(yid)}]
         == [str(zid), str(xid), str(yid)],
         [(r["statementNo"], r.get("settlementAmountInclTax")) for r in rows])
    raw_null_asc, rows_asc = list_rows({"settlementMonth": MONTH, "orderByColumn": "confirmTime",
                                        "isAsc": "asc"})
    raw_null_desc, rows_desc = list_rows({"settlementMonth": MONTH, "orderByColumn": "confirmTime",
                                          "isAsc": "desc"})
    soft("排序 confirmTime ASC 时 NULL 排最后（Z 未确认为 NULL）",
         bool(rows_asc) and str(rows_asc[-1]["id"]) == str(zid),
         [(r["statementNo"], r.get("confirmTime")) for r in rows_asc])
    soft("排序 confirmTime DESC 时 NULL 仍排最后（Z 未确认为 NULL）",
         bool(rows_desc) and str(rows_desc[-1]["id"]) == str(zid),
         [(r["statementNo"], r.get("confirmTime")) for r in rows_desc])
    raw_bad_sort = rt.list_raw(c, {"pageNum": 1, "pageSize": 10, "settlementMonth": MONTH,
                                   "orderByColumn": "evilColumn", "isAsc": "asc"})
    soft("非法排序字段不拼接 SQL 且回退默认排序",
         isinstance(raw_bad_sort.get("rows"), list) and len(raw_bad_sort.get("rows") or []) > 0,
         len(raw_bad_sort.get("rows") or []))

    raw, rows = list_rows({"settlementMonth": MONTH})
    row_x = next((r for r in rows if str(r["id"]) == str(xid)), None)
    soft("X 列表行展示开票/附件/识别状态正确",
         row_x is not None and row_x.get("statementStatus") == "RECONCILED"
         and row_x.get("attachmentStatus") == "UPLOADED"
         and row_x.get("invoiceStatus") == "UNINVOICED"
         and row_x.get("invoiceOcrStatus") == "NOT_UPLOADED",
         {k: row_x.get(k) for k in ("statementStatus", "attachmentStatus", "invoiceStatus", "invoiceOcrStatus")}
         if row_x else None)
    raw, rows = list_rows({"settlementMonth": MONTH, "attachmentStatus": "UPLOADED"})
    soft("按附件已上传筛选仅返回 X",
         {str(r["id"]) for r in rows} == {str(xid)}, [r.get("statementNo") for r in rows])
    raw, rows = list_rows({"settlementMonth": MONTH, "invoiceStatus": "INVOICED",
                           "invoiceOcrStatus": "NORMAL"})
    soft("按已开票+识别正常筛选返回 Y",
         {str(r["id"]) for r in rows} == {str(yid)}, [r.get("statementNo") for r in rows])

    page1 = c.get(f"/oms/processingStatement/{xid}/details/page", {"pageNum": 1, "pageSize": 1}).raw
    page2 = c.get(f"/oms/processingStatement/{xid}/details/page", {"pageNum": 2, "pageSize": 1}).raw
    p1, p2 = page1.get("rows") or [], page2.get("rows") or []
    soft("明细分页每页 1 条且 total=2",
         int(page1.get("total", -1)) == 2 and len(p1) == 1 and len(p2) == 1,
         f"total={page1.get('total')} p1={len(p1)} p2={len(p2)}")
    soft("明细分页两页数据不重复且并集为 X 的 2 张入库单",
         len(p1) == 1 and len(p2) == 1 and str(p1[0]["id"]) != str(p2[0]["id"])
         and {p1[0].get("inNo"), p2[0].get("inNo")} == {X1["in_no"], X2["in_no"]},
         [p1[0].get("inNo"), p2[0].get("inNo")])
    dp_desc = c.get(f"/oms/processingStatement/{xid}/details/page", {
        "pageNum": 1, "pageSize": 10, "orderByColumn": "inclusiveAmount", "isAsc": "desc"}).raw
    dp_asc = c.get(f"/oms/processingStatement/{xid}/details/page", {
        "pageNum": 1, "pageSize": 10, "orderByColumn": "inclusiveAmount", "isAsc": "asc"}).raw
    soft("明细分页按含税金额倒序首行为 22.60",
         dec((dp_desc.get("rows") or [{}])[0].get("inclusiveAmount")) == Decimal("22.60"),
         [(r.get("inclusiveAmount")) for r in dp_desc.get("rows") or []])
    soft("明细分页按含税金额正序首行为 11.30",
         dec((dp_asc.get("rows") or [{}])[0].get("inclusiveAmount")) == Decimal("11.30"),
         [(r.get("inclusiveAmount")) for r in dp_asc.get("rows") or []])
    sum_x = need(c.get(f"/oms/processingStatement/{xid}/details/summary"), "X 明细汇总")
    soft("明细汇总数量/不含税/含税金额正确",
         int(sum_x.get("num") or 0) == X1["num"] + X2["num"]
         and dec(sum_x.get("exclusiveAmount")) == Decimal("30.00")
         and dec(sum_x.get("inclusiveAmount")) == Decimal("33.90"), sum_x)

    # ===== 导出：明细汇总行、对账单信息 22 列、发票/附件 ZIP =====
    print("\n===== 导出（明细/对账单信息/发票ZIP/附件ZIP） ===== ", flush=True)
    res_exp_x = c.post("/oms/processingStatement/export", {"ids": [xid]})
    task_id_x = need(res_exp_x, "勾选导出 X 明细")
    task_x = rt.poll_user_task(c, str(task_id_x))
    soft("勾选导出 X 任务成功", task_x.get("bizStatus") == "SUCCESS", task_x.get("bizStatus"))
    if task_x.get("bizStatus") == "SUCCESS":
        path_x = rt.download_export(c, task_x, "t18045_round2_export_x.xlsx")
        wb = load_workbook(path_x, read_only=True, data_only=True)
        export_rows = list(wb.active.iter_rows(values_only=True))
        soft("明细导出表头 26 列顺序正确",
             bool(export_rows) and list(export_rows[0]) == rt.EXPORT_HEADERS,
             export_rows[0] if export_rows else None)
        data_rows = export_rows[1:]
        soft("明细导出首行为汇总行且数量/金额正确",
             bool(data_rows) and str(data_rows[0][0]) == "汇总"
             and int(data_rows[0][18] or 0) == X1["num"] + X2["num"]
             and dec(data_rows[0][20]) == Decimal("30.00")
             and dec(data_rows[0][21]) == Decimal("33.90"),
             data_rows[0] if data_rows else None)
        soft("明细导出包含 X 的两条明细",
             len(data_rows) == 3 and {str(r[9]) for r in data_rows[1:]} == {X1["in_no"], X2["in_no"]},
             [r[9] for r in data_rows[1:]])

    res_exp_stmt = c.post("/oms/processingStatement/export", {
        "settlementMonth": MONTH, "exportType": "reconciliation_statement"})
    task_id_stmt = need(res_exp_stmt, "提交对账单信息导出")
    task_stmt = rt.poll_user_task(c, str(task_id_stmt))
    soft("对账单信息导出任务成功", task_stmt.get("bizStatus") == "SUCCESS", task_stmt.get("bizStatus"))
    if task_stmt.get("bizStatus") == "SUCCESS":
        path_stmt = rt.download_export(c, task_stmt, "t18045_round2_export_statement.xlsx")
        wb = load_workbook(path_stmt, read_only=True, data_only=True)
        rows_stmt = list(wb.active.iter_rows(values_only=True))
        soft("对账单信息导出表头 22 列与旧ERP一致",
             bool(rows_stmt) and list(rows_stmt[0]) == STATEMENT_HEADERS,
             rows_stmt[0] if rows_stmt else None)
        data_stmt = rows_stmt[1:]
        soft("对账单信息导出包含 X/Y/Z 且无汇总行",
             {str(r[1]) for r in data_stmt} >= {xno, yno, zno}
             and all(str(r[0]) != "汇总" for r in data_stmt),
             [r[1] for r in data_stmt])
        x_stmt = next((r for r in data_stmt if str(r[1]) == xno), None)
        soft("对账单信息导出 X 行状态/主体/金额/聚合字段正确",
             x_stmt is not None and x_stmt[0] == MONTH and x_stmt[2] == "已对账"
             and x_stmt[4] == "已上传" and x_stmt[5] == COMPANY_NAME
             and x_stmt[6] == INVOICE_COMPANY and x_stmt[8] == "CNY"
             and dec(x_stmt[9]) == Decimal("33.90") and dec(x_stmt[10]) == Decimal("30.00")
             and int(x_stmt[11]) == 2 and int(x_stmt[13]) == X1["num"] + X2["num"]
             and bool(x_stmt[14]) and bool(x_stmt[15])
             and bool(x_stmt[18]) and bool(x_stmt[19]),
             x_stmt)
    res_bad_export = c.post("/oms/processingStatement/export", {"exportType": "bogus"})
    soft("非法导出类型被拒绝",
         (not res_bad_export.ok) and "导出类型不正确" in (res_bad_export.msg or ""),
         f"ok={res_bad_export.ok} code={res_bad_export.code} msg={res_bad_export.msg}")
    res_dedicated = c.post("/oms/processingStatement/export", {
        "settlementMonth": MONTH, "exportType": "invoice"})
    soft("发票/附件类型走 /export 被引导至专用接口",
         (not res_dedicated.ok) and "专用下载接口" in (res_dedicated.msg or ""),
         f"ok={res_dedicated.ok} msg={res_dedicated.msg}")

    resp = auth_post_bytes(c, "/oms/processingStatement/export/invoice",
                           {"settlementMonth": MONTH})
    soft("按条件导出对账发票 ZIP HTTP 200",
         resp.status_code == 200 and len(resp.content) > 0 and resp.content[:2] == b"PK",
         f"status={resp.status_code} len={len(resp.content)} ct={resp.headers.get('content-type')}")
    if resp.status_code == 200 and resp.content[:2] == b"PK":
        names = zip_names(resp.content)
        soft("发票导出 ZIP 含 Y 发票且文件名含对账单号/发票号",
             len(names) >= 1 and any(yno in n and inv_no in n for n in names), names)
    resp = auth_post_bytes(c, "/oms/processingStatement/export/invoice", {"ids": [xid]})
    soft("勾选无发票对账单导出发票 ZIP 被拒绝",
         (resp.status_code != 200) or resp.content[:2] != b"PK",
         f"status={resp.status_code} ct={resp.headers.get('content-type')} body={resp.text[:200]}")

    resp = auth_post_bytes(c, "/oms/processingStatement/export/attachment",
                           {"settlementMonth": MONTH})
    soft("按条件导出对账附件 ZIP HTTP 200",
         resp.status_code == 200 and len(resp.content) > 0 and resp.content[:2] == b"PK",
         f"status={resp.status_code} len={len(resp.content)} ct={resp.headers.get('content-type')}")
    if resp.status_code == 200 and resp.content[:2] == b"PK":
        names = zip_names(resp.content)
        soft("附件导出 ZIP 含 X 的 3 个附件且文件名含对账单号",
             len(names) == 3 and all(yno not in n for n in names)
             and all(xno in n for n in names), names)
    resp = auth_post_bytes(c, "/oms/processingStatement/export/attachment", {"ids": [zid]})
    soft("勾选无附件对账单导出附件 ZIP 被拒绝",
         (resp.status_code != 200) or resp.content[:2] != b"PK",
         f"status={resp.status_code} ct={resp.headers.get('content-type')} body={resp.text[:200]}")

    print("\n===== 新增功能补测汇总 =====", flush=True)
    passed = sum(1 for _, ok, _ in REPORT if ok)
    failed = [(n, d) for n, ok, d in REPORT if not ok]
    print(f"PASS {passed}/{len(REPORT)}", flush=True)
    for n, d in failed:
        print(f"[FAILED] {n}: {d[:500]}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"\n[FAILED] {type(exc).__name__}: {exc}", flush=True)
        traceback.print_exc()
        passed = sum(1 for _, ok, _ in REPORT if ok)
        print(f"PASS {passed}/{len(REPORT)}", flush=True)
        sys.exit(1)
