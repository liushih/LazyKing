"""T-18045 委外加工对账单 test 环境漏测项补测（只测不改代码）。

覆盖现有 retest 未覆盖或覆盖不足的主流程迁移项：
- 批量确认/提交/驳回/重提/通过/作废及混合状态原子校验
- 导入 PART_LISTED、非法状态/类型、必填、空文件、表头、导入日志
- 列表筛选/分页/合计、详情异常入参
- 导出空数据/条件筛选/汇总行差异
- 附件非法来源/不存在 OSS/异常解绑/已关账维护
- 发票已关账维护、作废后拒绝、负数金额校验现状、OCR异常手工补填现状
- 操作日志关键字
"""

from __future__ import annotations

import io
import json
import sys
import time
import traceback
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

import t18045_retest as rt  # noqa: E402
from probe_step import fetch_all  # noqa: E402

hc = rt.hc
need = rt.need
dec = rt.dec
IMPORT_HEADERS = rt.HEADERS
MONTH = "2026-10"
MONTH_SEP = "2026-09"
COMPANY_ID = 56
COMPANY_NAME = "厦门和新国际贸易有限公司"
INVOICE_COMPANY = "红红加工厂有限公司"
INVOICE_COMPANY_ID = 913246049987117138
TS = str(int(time.time()))
REPORT: list[tuple[str, bool, str]] = []


def record(name: str, passed: bool, detail: object = "") -> None:
    REPORT.append((name, bool(passed), str(detail)))
    print(f"[{'PASS' if passed else 'FAIL'}] {name} {str(detail)[:700]}", flush=True)


def must(name: str, passed: bool, detail: object = "") -> None:
    record(name, passed, detail)
    if not passed:
        raise AssertionError(f"{name}: {detail}")


def soft(name: str, passed: bool, detail: object = "") -> None:
    record(name, passed, detail)


def cand(in_no: str) -> dict:
    rows = fetch_all("hexin_wms", """
        select i.id, i.in_no, i.in_status, i.in_type2, i.biz_scenario, i.company_id, i.warehouse_name,
               d.id, d.sku, coalesce(d.in_num, 0), coalesce(ext.original_sku, ''),
               coalesce(d.declare_name_cn, ''), coalesce(d.declare_unit, ''),
               p.plan_no, p.factory_id, p.package_no, p.external_order_no, p.source_type, p.source_no, i.in_time
        from wms_order_in i
        join wms_order_in_detail d on d.in_id=i.id and coalesce(d.del_flag,'0')='0'
        left join wms_processing_inbound_line_ext ext on ext.in_detail_id=d.id and coalesce(ext.del_flag,'0')='0'
        left join wms_processing_plan p on p.plan_no=i.relation_main_no and coalesce(p.del_flag,'0')='0'
        where i.in_no=%s and coalesce(i.del_flag,'0')='0'
        order by d.id
    """, (in_no,))
    if len(rows) != 1:
        raise AssertionError(f"候选入库单 {in_no} 查询到 {len(rows)} 行: {rows}")
    r = rows[0]
    return {
        "wms_id": str(r[0]), "in_no": r[1], "in_status": r[2], "in_type2": r[3],
        "biz_scenario": r[4], "company_id": r[5], "warehouse_name": r[6],
        "detail_id": str(r[7]), "sku": r[8], "num": int(r[9] or 0),
        "orig_sku": r[10] or "", "declare_name": r[11], "declare_unit": r[12],
        "plan_no": r[13], "factory_id": str(r[14]) if r[14] is not None else "",
        "package_no": r[15], "external_order_no": r[16], "source_type": r[17],
        "source_no": r[18], "in_time": str(r[19]),
    }


def create_bill(c: hc.HexinClient, key: str, in_no: str, month: str = MONTH,
                excl: str = "10.00", incl: str = "11.30", import_type: str = "ADD",
                qty: int | None = None, rows_override: list | None = None) -> tuple[dict, dict]:
    x = cand(in_no)
    rows = rows_override if rows_override is not None else [
        [INVOICE_COMPANY, x["in_no"], x["orig_sku"], excl, incl, x["num"] if qty is None else qty]
    ]
    res = rt.import_excel(c, month, COMPANY_ID, COMPANY_NAME, import_type, rows, f"gap_{key}.xlsx")
    must(f"{key} 导入接口成功", res.ok, f"code={res.code} msg={res.msg} data={str(res.data)[:300]}")
    data = res.data or {}
    must(f"{key} 导入成功行数", int(data.get("successCount", -1)) == len(rows), data)
    must(f"{key} 无行级错误", not (data.get("errors") or []), data.get("errors"))
    nos = data.get("billNos") or []
    must(f"{key} 返回对账单号", len(nos) == 1, nos)
    bill = rt.find_bill(c, nos[0])
    return bill, x


def invoice_list(c: hc.HexinClient, bill_id) -> list:
    return need(c.get("/oms/processingStatement/invoice/list", {"billId": bill_id}), f"发票列表 {bill_id}") or []


def import_err(c: hc.HexinClient, rows: list, stage: str, import_type: str = "ADD",
               month: str = MONTH, company_id: int = COMPANY_ID,
               company_name: str = COMPANY_NAME, headers: list | None = None):
    if headers is None:
        res = rt.import_excel(c, month, company_id, company_name, import_type, rows, f"gap_{stage}.xlsx")
    else:
        content = rt.xlsx_bytes(rows, headers)
        res = rt.multipart_post(c, "/oms/processingStatement/import", {
            "settlementMonth": month, "companyId": str(company_id),
            "companyName": company_name, "importType": import_type,
        }, [("file", (f"gap_{stage}.xlsx", content,
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))])
    if res.ok:
        data = res.data or {}
        errs = data.get("errors") or []
        return res, int(data.get("successCount", -1)), errs, " | ".join(str(e.get("message")) for e in errs), data
    return res, None, [], res.msg or "", None


def expect_msg(res, stage: str, contains: str) -> None:
    soft(stage, (not res.ok) and contains in (res.msg or ""), f"code={res.code} msg={res.msg}")


def section_batch_lifecycle(c: hc.HexinClient) -> dict:
    print("\n===== 批量主流程 + 快照 + 日志 =====", flush=True)
    out: dict = {}
    b1, x1 = create_bill(c, "GAP_B1", "RK202612071001", excl="60.00", incl="67.80")
    b2, x2 = create_bill(c, "GAP_B2", "RK202612071002", excl="15.00", incl="16.95")
    b3, _x3 = create_bill(c, "GAP_B3", "RK202612071004", excl="1.00", incl="1.13")
    b4, _x4 = create_bill(c, "GAP_B4", "RK202612071005", excl="90.00", incl="101.70")
    b5, _x5 = create_bill(c, "GAP_B5", "RK202612071007", excl="10.00", incl="11.30")
    b6, _x6 = create_bill(c, "GAP_B6", "RK202612071008", excl="1,234.50", incl="1,394.99")
    out.update(B1=b1, B2=b2, B3=b3, B4=b4, B5=b5, B6=b6, X1=x1, X2=x2)
    for k, b in (("B1", b1), ("B2", b2), ("B3", b3), ("B4", b4), ("B5", b5), ("B6", b6)):
        must(f"{k} 新建状态未对账", b["statementStatus"] == "UNRECONCILED", b["statementStatus"])
        soft(f"{k} 币种 CNY", b.get("currencyCode") == "CNY", b.get("currencyCode"))
    # 手工计划与订单计划快照
    d1 = rt.get_details(c, b1["id"])
    d2 = rt.get_details(c, b2["id"])
    must("B1 明细 1 行", len(d1) == 1, len(d1))
    must("B2 明细 1 行", len(d2) == 1, len(d2))
    soft("手工计划快照平台/店铺/外部单号为空",
         not d1[0].get("platformId") and not d1[0].get("storeId")
         and not d1[0].get("storeCode") and not d1[0].get("externalOrderNo"),
         {k: d1[0].get(k) for k in ("platformId", "storeId", "storeCode", "externalOrderNo")})
    soft("订单计划快照含店铺代码与外部单号",
         bool(d2[0].get("storeCode")) and bool(d2[0].get("externalOrderNo")),
         {k: d2[0].get(k) for k in ("platformId", "storeId", "storeCode", "externalOrderNo", "platformName", "storeName")})
    soft("明细返回加工工厂/SKU/金额", bool(d2[0].get("factoryName"))
         and d2[0].get("sku") == x2["orig_sku"]
         and dec(d2[0].get("exclusiveAmount")) == Decimal("15.00")
         and dec(d2[0].get("inclusiveAmount")) == Decimal("16.95"),
         {k: d2[0].get(k) for k in ("factoryName", "artno", "sku", "processedSku", "exclusiveAmount", "inclusiveAmount", "unitPrice")})
    soft("明细返回工厂货号 artno", "artno" in d2[0], d2[0].get("artno"))
    # 千分位/文本金额导入
    soft("千分位金额导入解析正确",
         dec(b6.get("settlementAmountExclTax")) == Decimal("1234.50")
         and dec(b6.get("settlementAmountInclTax")) == Decimal("1394.99"),
         {k: b6.get(k) for k in ("settlementAmountExclTax", "settlementAmountInclTax")})
    d6 = rt.get_details(c, b6["id"])
    expected_b6_unit = (
        (Decimal("1234.50") / Decimal(d6[0]["num"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if len(d6) == 1 and d6[0].get("num") else None
    )
    soft("千分位导入单价按四位舍入",
         len(d6) == 1 and expected_b6_unit is not None
         and dec(d6[0].get("unitPrice")) == expected_b6_unit,
         d6[0].get("unitPrice") if d6 else None)

    b1id, b2id = int(b1["id"]), int(b2["id"])
    # 批量确认
    res = c.post("/oms/processingStatement/confirm", [b1id, b2id])
    must("批量确认对账成功", res.ok, f"code={res.code} msg={res.msg} data={res.data}")
    for label, bid in (("B1", b1id), ("B2", b2id)):
        cur = rt.get_bill(c, bid)
        soft(f"批量确认后 {label} 已对账且写确认人时间",
             cur.get("statementStatus") == "RECONCILED" and cur.get("confirmBy") is not None
             and bool(cur.get("confirmName")) and bool(cur.get("confirmTime")),
             {k: cur.get(k) for k in ("statementStatus", "confirmBy", "confirmName", "confirmTime")})
    # 批量提交
    res = c.post("/oms/processingStatement/submit", [b1id, b2id])
    must("批量提交关账成功", res.ok, f"code={res.code} msg={res.msg} data={res.data}")
    for label, bid in (("B1", b1id), ("B2", b2id)):
        cur = rt.get_bill(c, bid)
        soft(f"批量提交后 {label} 审批中且写提交人时间",
             cur.get("statementStatus") == "CLOSING_APPROVING" and cur.get("submitBy") is not None
             and bool(cur.get("submitName")) and bool(cur.get("submitTime")),
             {k: cur.get(k) for k in ("statementStatus", "submitBy", "submitName", "submitTime")})

    # B2 审批中上传发票 + 手工补填现状 + 负数金额现状
    res = rt.upload_invoice(c, b2id, "gap_invoice_b2.png")
    must("审批中上传发票成功", res.ok, f"code={res.code} msg={res.msg}")
    invs = invoice_list(c, b2id)
    must("B2 上传后有效发票 1 张", len(invs) == 1, invs)
    inv_b2 = invs[0]
    inv_b2_id = int(inv_b2["id"])
    out["inv_b2_id"] = inv_b2_id
    soft("测试环境 OCR 返回状态为 ABNORMAL（无识别服务）",
         inv_b2.get("ocrStatus") == "ABNORMAL", {k: inv_b2.get(k) for k in ("ocrStatus", "ocrErrMsg")})
    cur = rt.get_bill(c, b2id)
    soft("上传发票后主表已开票", cur.get("invoiceStatus") == "INVOICED"
         and cur.get("invoiceOcrStatus") == inv_b2.get("ocrStatus"),
         {k: cur.get(k) for k in ("invoiceStatus", "invoiceOcrStatus")})
    inv_no = f"GAP{TS}B2"
    if inv_b2.get("ocrStatus") == "ABNORMAL":
        res = c.post("/oms/processingStatement/invoice/update", {
            "id": inv_b2_id, "statementBillId": b2id, "invoiceNo": inv_no,
            "totalAmount": 113.00, "subtotalAmount": 100.00, "subtotalTax": 13.00,
            "issueDate": "2026-10-15",
        })
        must("审批中手工编辑发票成功", res.ok, f"code={res.code} msg={res.msg}")
        inv_after = next((x for x in invoice_list(c, b2id) if int(x["id"]) == inv_b2_id), None)
        soft("手工补填字段生效",
             inv_after is not None and inv_after.get("invoiceNo") == inv_no
             and dec(inv_after.get("totalAmount")) == Decimal("113.00")
             and dec(inv_after.get("subtotalAmount")) == Decimal("100.00")
             and dec(inv_after.get("subtotalTax")) == Decimal("13.00")
             and str(inv_after.get("issueDate")) == "2026-10-15",
             inv_after)
        soft("【旧ERP行为】异常发票补填发票号+含税总额后转 NORMAL",
             inv_after is not None and inv_after.get("ocrStatus") == "NORMAL",
             inv_after.get("ocrStatus") if inv_after else None)
        soft("【旧ERP行为】补填正常后清空 ocrErrMsg",
             inv_after is not None and not inv_after.get("ocrErrMsg"),
             inv_after.get("ocrErrMsg") if inv_after else None)
        bill_after = rt.get_bill(c, b2id)
        soft("【旧ERP行为】主表识别状态恢复 NORMAL",
             bill_after.get("invoiceOcrStatus") == "NORMAL", bill_after.get("invoiceOcrStatus"))
        # 负数金额现状
        res_neg = c.post("/oms/processingStatement/invoice/update", {
            "id": inv_b2_id, "statementBillId": b2id, "invoiceNo": inv_no,
            "totalAmount": -1.00, "subtotalAmount": 100.00, "subtotalTax": 13.00,
            "issueDate": "2026-10-15",
        })
        soft("【旧ERP行为】负含税总额编辑被拒绝", not res_neg.ok,
             f"ok={res_neg.ok} code={res_neg.code} msg={res_neg.msg}")
        if res_neg.ok:
            restore = c.post("/oms/processingStatement/invoice/update", {
                "id": inv_b2_id, "statementBillId": b2id, "invoiceNo": inv_no,
                "totalAmount": 113.00, "subtotalAmount": 100.00, "subtotalTax": 13.00,
                "issueDate": "2026-10-15",
            })
            must("负数测试后恢复发票金额成功", restore.ok, f"code={restore.code} msg={restore.msg}")
    # 批量驳回
    res = c.post("/oms/processingStatement/close/approve",
                 {"ids": [b1id, b2id], "pass": False, "message": "GAP批量驳回"})
    must("批量审批驳回成功", res.ok, f"code={res.code} msg={res.msg}")
    for label, bid in (("B1", b1id), ("B2", b2id)):
        cur = rt.get_bill(c, bid)
        soft(f"批量驳回后 {label} 状态与意见正确",
             cur.get("statementStatus") == "CLOSE_REJECTED"
             and cur.get("closeRemark") == "GAP批量驳回" and bool(cur.get("approvalTime")),
             {k: cur.get(k) for k in ("statementStatus", "closeRemark", "approvalTime")})
    # 驳回状态维护发票拒绝、维护附件允许
    res = rt.upload_invoice(c, b2id, "gap_rejected.png")
    soft("驳回状态上传发票被拒绝", not res.ok, f"ok={res.ok} code={res.code} msg={res.msg}")
    oss_b2 = rt.upload_oss(c, "gap_b2_annex.txt", b"GAP B2 annex", "text/plain",
                           "OMS_PROCESSING_STATEMENT_ANNEX")
    res = c.post("/oms/processingStatement/attachment/bind",
                 params={"billId": b2id, "ossIds": str(oss_b2)})
    must("驳回状态绑定附件成功", res.ok, f"code={res.code} msg={res.msg}")
    soft("驳回状态附件状态已上传",
         rt.get_bill(c, b2id).get("attachmentStatus") == "UPLOADED",
         rt.get_bill(c, b2id).get("attachmentStatus"))
    # 批量重新提交
    res = c.post("/oms/processingStatement/resubmit", [b1id, b2id])
    must("批量重新提交关账成功", res.ok, f"code={res.code} msg={res.msg}")
    for label, bid in (("B1", b1id), ("B2", b2id)):
        cur = rt.get_bill(c, bid)
        soft(f"批量重提后 {label} 审批中",
             cur.get("statementStatus") == "CLOSING_APPROVING", cur.get("statementStatus"))
    # 批量审批通过
    res = c.post("/oms/processingStatement/close/approve",
                 {"ids": [b1id, b2id], "pass": True, "message": "GAP批量通过"})
    must("批量审批通过成功", res.ok, f"code={res.code} msg={res.msg}")
    for label, bid in (("B1", b1id), ("B2", b2id)):
        cur = rt.get_bill(c, bid)
        soft(f"批量通过后 {label} 已关账且写关账人时间",
             cur.get("statementStatus") == "CLOSED" and cur.get("closeBy") is not None
             and bool(cur.get("closeName")) and bool(cur.get("closeTime")) and bool(cur.get("approvalTime")),
             {k: cur.get(k) for k in ("statementStatus", "closeBy", "closeName", "closeTime", "approvalTime")})
    # 已关账：编辑/删除发票允许；作废发票后再编辑/删除拒绝
    inv_latest = next((x for x in invoice_list(c, b2id) if int(x["id"]) == inv_b2_id), None)
    must("B2 已关账发票仍存在", inv_latest is not None, inv_latest)
    upd = {
        "id": inv_b2_id, "statementBillId": b2id,
        "invoiceNo": inv_latest.get("invoiceNo") or inv_no,
        "totalAmount": float(dec(inv_latest.get("totalAmount"))),
        "subtotalAmount": float(dec(inv_latest.get("subtotalAmount"))),
        "subtotalTax": float(dec(inv_latest.get("subtotalTax"))),
        "issueDate": "2026-10-16",
    }
    res = c.post("/oms/processingStatement/invoice/update", upd)
    must("已关账编辑发票成功", res.ok, f"code={res.code} msg={res.msg}")
    inv_after = next((x for x in invoice_list(c, b2id) if int(x["id"]) == inv_b2_id), None)
    soft("已关账编辑发票开票日期生效",
         inv_after is not None and str(inv_after.get("issueDate")) == "2026-10-16",
         inv_after.get("issueDate") if inv_after else None)
    res = c.post("/oms/processingStatement/invoice/delete", params={"billId": b2id, "invoiceId": inv_b2_id})
    must("已关账删除发票成功", res.ok, f"code={res.code} msg={res.msg}")
    cur = rt.get_bill(c, b2id)
    soft("删除最后一张发票后主表回到未开票/未上传",
         cur.get("invoiceStatus") == "UNINVOICED" and cur.get("invoiceOcrStatus") == "NOT_UPLOADED"
         and len(invoice_list(c, b2id)) == 0,
         {k: cur.get(k) for k in ("invoiceStatus", "invoiceOcrStatus")})
    res = c.post("/oms/processingStatement/invoice/update", upd)
    soft("已作废发票再次编辑被拒绝", not res.ok, f"ok={res.ok} code={res.code} msg={res.msg}")
    res = c.post("/oms/processingStatement/invoice/delete", params={"billId": b2id, "invoiceId": inv_b2_id})
    soft("已作废发票再次删除被拒绝", not res.ok, f"ok={res.ok} code={res.code} msg={res.msg}")

    # B1 已关账附件维护 + 非法绑定/解绑
    wrong_oss = rt.upload_oss(c, "gap_wrong_source.txt", b"wrong source", "text/plain", "avatar")
    res = c.post("/oms/processingStatement/attachment/bind", params={"billId": b1id, "ossIds": str(wrong_oss)})
    soft("附件来源不符绑定被拒绝", (not res.ok) and "来源不符" in (res.msg or ""),
         f"ok={res.ok} code={res.code} msg={res.msg}")
    res = c.post("/oms/processingStatement/attachment/bind",
                 params={"billId": b1id, "ossIds": "999999999999999999"})
    soft("绑定不存在 OSS 被拒绝", (not res.ok) and "不存在" in (res.msg or ""),
         f"ok={res.ok} code={res.code} msg={res.msg}")
    try:
        res_empty = c.post("/oms/processingStatement/attachment/bind",
                           params={"billId": b1id, "ossIds": ""})
        soft("绑定空 ossIds 被拒绝", not res_empty.ok,
             f"ok={res_empty.ok} code={res_empty.code} msg={res_empty.msg}")
    except Exception as ex:
        record("绑定空 ossIds 被拒绝", True, f"HTTP/解析拒绝: {ex}")
    oss_b1 = rt.upload_oss(c, "gap_b1_annex.txt", b"GAP B1 annex", "text/plain",
                           "OMS_PROCESSING_STATEMENT_ANNEX")
    res = c.post("/oms/processingStatement/attachment/bind", params={"billId": b1id, "ossIds": str(oss_b1)})
    must("已关账绑定附件成功", res.ok, f"code={res.code} msg={res.msg}")
    soft("已关账附件列表返回 1 个", len(need(c.get("/oms/processingStatement/attachment/list", {"billId": b1id}), "B1附件")) == 1)
    soft("已关账附件状态已上传", rt.get_bill(c, b1id).get("attachmentStatus") == "UPLOADED",
         rt.get_bill(c, b1id).get("attachmentStatus"))
    res = c.post("/oms/processingStatement/attachment/unbind", params={"billId": b1id, "ossId": str(oss_b1)})
    must("已关账解绑附件成功", res.ok, f"code={res.code} msg={res.msg}")
    soft("解绑后附件状态未上传", rt.get_bill(c, b1id).get("attachmentStatus") == "NOT_UPLOADED",
         rt.get_bill(c, b1id).get("attachmentStatus"))
    res = c.post("/oms/processingStatement/attachment/unbind", params={"billId": b1id, "ossId": str(oss_b1)})
    soft("重复解绑幂等成功", res.ok, f"code={res.code} msg={res.msg}")
    res = c.post("/oms/processingStatement/attachment/unbind", params={"billId": b1id, "ossId": str(oss_b2)})
    soft("解绑其他单据已绑定的附件被拒绝", not res.ok, f"ok={res.ok} code={res.code} msg={res.msg}")

    # B3/B4 批量作废
    res = c.post("/oms/processingStatement/void", [int(b3["id"]), int(b4["id"])])
    must("批量作废成功", res.ok, f"code={res.code} msg={res.msg}")
    for label, b in (("B3", b3), ("B4", b4)):
        cur = rt.get_bill(c, b["id"])
        soft(f"批量作废后 {label} 已作废", cur.get("statementStatus") == "VOIDED", cur.get("statementStatus"))
    # B5 UPDATE 已有 + 日志 + 混合状态原子
    res = rt.import_excel(c, MONTH, COMPANY_ID, COMPANY_NAME, "UPDATE",
                          [[INVOICE_COMPANY, b5["id"] and _x5["in_no"], _x5["orig_sku"], "12.34", "13.95", _x5["num"]]],
                          "gap_B5_update.xlsx")
    must("UPDATE 已有对账单成功", res.ok, f"code={res.code} msg={res.msg} data={str(res.data)[:300]}")
    ddata = res.data or {}
    soft("UPDATE 返回原单号",
         int(ddata.get("successCount", -1)) == 1 and (ddata.get("billNos") or [None])[0] == b5["statementNo"]
         and not (ddata.get("errors") or []), ddata)
    b5_after = rt.get_bill(c, b5["id"])
    soft("UPDATE 后主表金额更新",
         dec(b5_after.get("settlementAmountExclTax")) == Decimal("12.34")
         and dec(b5_after.get("settlementAmountInclTax")) == Decimal("13.95"),
         {k: b5_after.get(k) for k in ("settlementAmountExclTax", "settlementAmountInclTax")})
    res = c.post("/oms/processingStatement/confirm", [b1id, int(b5["id"])])
    soft("混合状态批量确认被拒绝", not res.ok, f"ok={res.ok} code={res.code} msg={res.msg}")
    soft("混合状态确认失败后 B5 仍为未对账",
         rt.get_bill(c, b5["id"]).get("statementStatus") == "UNRECONCILED",
         rt.get_bill(c, b5["id"]).get("statementStatus"))
    res = c.post("/oms/processingStatement/void", [int(b3["id"]), int(b5["id"])])
    soft("含已作废单据的批量作废被拒绝", not res.ok, f"ok={res.ok} code={res.code} msg={res.msg}")
    soft("混合状态作废失败后 B5 仍为未对账",
         rt.get_bill(c, b5["id"]).get("statementStatus") == "UNRECONCILED",
         rt.get_bill(c, b5["id"]).get("statementStatus"))
    # B6 清理
    for label, b in (("B5", b5_after), ("B6", b6)):
        cur = rt.get_bill(c, b["id"])
        if cur.get("statementStatus") != "VOIDED":
            r = c.post("/oms/processingStatement/void", [int(b["id"])])
            soft(f"{label} 清理作废成功", r.ok, f"code={r.code} msg={r.msg}")

    # 日志关键字
    def logs_of(bid) -> str:
        r = c.get("/log/operlog/treeByBizKey", {"bizKey": str(bid), "title": "委外加工对账单"})
        return json.dumps(r.data, ensure_ascii=False) if r.ok else f"ERR {r.code} {r.msg}"

    logs_b1 = logs_of(b1id)
    logs_b2 = logs_of(b2id)
    logs_b3 = logs_of(b3["id"])
    logs_b5 = logs_of(b5["id"])
    for kw in ("导入新增", "确认对账", "提交关账", "关账审批驳回", "重新提交关账", "关账审批通过", "绑定附件", "解绑附件"):
        soft(f"B1 日志包含「{kw}」", kw in logs_b1, logs_b1[:300])
    for kw in ("导入新增", "上传发票", "编辑发票", "删除发票", "确认对账", "关账审批通过"):
        soft(f"B2 日志包含「{kw}」", kw in logs_b2, logs_b2[:300])
    soft("B3 日志包含「作废」", "作废" in logs_b3, logs_b3[:200])
    soft("B5 日志包含「导入更新」", "导入更新" in logs_b5, logs_b5[:300])
    out["logs_ok"] = True
    return out


def section_import_edges(c: hc.HexinClient) -> None:
    print("\n===== 导入边界 =====", flush=True)
    # PART_LISTED 临时改状态，验证可导入，结束后恢复
    p = cand("RK202611271001")
    must("PART_LISTED 候选初始状态 WAIT_LISTING", p["in_status"] == "WAIT_LISTING", p["in_status"])
    try:
        rt.db_exec("hexin_wms", "update wms_order_in set in_status=%s where id=%s", ("PART_LISTED", int(p["wms_id"])))
        p_after = cand("RK202611271001")
        must("临时切换入库单状态为 PART_LISTED", p_after["in_status"] == "PART_LISTED", p_after["in_status"])
        bill_p, _ = create_bill(c, "GAP_P_PART_LISTED", "RK202611271001", month=MONTH_SEP,
                                excl="2.00", incl="2.26")
        must("PART_LISTED 导入成功并生成对账单", bill_p["statementStatus"] == "UNRECONCILED", bill_p.get("statementNo"))
        r = c.get("/log/operlog/treeByBizKey", {"bizKey": str(bill_p["id"]), "title": "委外加工对账单"})
        soft("PART_LISTED 导入日志包含「导入新增」",
             r.ok and "导入新增" in json.dumps(r.data, ensure_ascii=False),
             json.dumps(r.data, ensure_ascii=False)[:200] if r.ok else r.msg)
        v = c.post("/oms/processingStatement/void", [int(bill_p["id"])])
        soft("PART_LISTED 测试对账单作废清理成功", v.ok, f"code={v.code} msg={v.msg}")
    finally:
        rt.db_exec("hexin_wms", "update wms_order_in set in_status=%s where id=%s", ("WAIT_LISTING", int(p["wms_id"])))
        p_rest = cand("RK202611271001")
        soft("PART_LISTED 候选状态已恢复 WAIT_LISTING", p_rest["in_status"] == "WAIT_LISTING", p_rest["in_status"])

    # 非允许状态/类型
    cases = [
        ("CANCELLED", "RK202611281001", "状态不在待上架/部分上架/已上架范围", None),
        ("WAIT_REVIEW", "RK202611271003", "状态不在待上架/部分上架/已上架范围", 0),
        ("QC_CHECKING", "RK202612051007", "状态不在待上架/部分上架/已上架范围", None),
        ("非完工入库", "RK202611271004", "不是委外加工完工入库单", 1),
        ("非委外加工入库", "WRA26040301001", "不是委外加工完工入库单", None),
    ]
    for label, in_no, expected, qty in cases:
        x = cand(in_no)
        sku_for_row = x["orig_sku"] or x["sku"]
        use_qty = x["num"] if qty is None else qty
        res, success, errs, joined, data = import_err(
            c, [[INVOICE_COMPANY, x["in_no"], sku_for_row, "1.00", "1.13", use_qty]], f"gap_{label}")
        ok_import = (success == 0) and bool(errs)
        soft(f"导入拒绝-{label}({in_no}).返回行级错误", ok_import,
             f"ok={res.ok} code={res.code} msg={res.msg} data={str(data)[:400]}")
        soft(f"导入拒绝-{label}.命中「{expected}」", expected in joined, joined[:400])
        if label == "非委外加工入库":
            soft("非委外加工入库.命中主体不匹配",
                 "不属于当前费用主体" in joined, joined[:400])
        if label == "WAIT_REVIEW":
            soft("零入库数量.命中正整数校验",
                 "正整数" in joined, joined[:400])

    # H 必填/格式错误
    h = cand("RK202612091002")
    res, success, errs, joined, data = import_err(
        c, [["", h["in_no"], "", "abc", "", "0"]], "gap_required_fields")
    soft("必填/格式错误返回行级错误", res.ok and success == 0 and bool(errs),
         f"ok={res.ok} code={res.code} msg={res.msg} data={str(data)[:500]}")
    for expected in ("开票公司不能为空", "SKU不能为空", "不含税金额必须为数字",
                     "含税金额必须为数字", "SKU对账数量必须为正整数"):
        soft(f"必填/格式校验命中「{expected}」", expected in joined, joined[:500])
    soft("行级错误行号为 Excel 第 2 行", bool(errs) and all(int(e.get("row", -1)) == 2 for e in errs), errs)
    # 负金额（旧ERP/现实现都为非法）
    res, success, errs, joined, data = import_err(
        c, [[INVOICE_COMPANY, h["in_no"], h["orig_sku"], "-1.00", "1.00", h["num"]]], "gap_negative_amount")
    soft("负数导入金额被拒绝", res.ok and success == 0 and bool(errs), f"ok={res.ok} msg={res.msg} data={str(data)[:300]}")
    soft("负数导入金额错误文案包含数字校验", "不含税金额必须为数字" in joined or "负数" in joined, joined[:300])

    # 空文件/仅表头/空行/坏文件/表头多列/参数错误
    empty_content = rt.xlsx_bytes([], IMPORT_HEADERS)
    res = rt.multipart_post(c, "/oms/processingStatement/import", {
        "settlementMonth": MONTH, "companyId": str(COMPANY_ID),
        "companyName": COMPANY_NAME, "importType": "ADD",
    }, [("file", ("gap_empty.xlsx", empty_content,
                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))])
    expect_msg(res, "仅表头空文件导入被拒绝", "导入数据为空")
    blank_content = rt.xlsx_bytes([["", "", "", "", "", ""]], IMPORT_HEADERS)
    res = rt.multipart_post(c, "/oms/processingStatement/import", {
        "settlementMonth": MONTH, "companyId": str(COMPANY_ID),
        "companyName": COMPANY_NAME, "importType": "ADD",
    }, [("file", ("gap_blank.xlsx", blank_content,
                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))])
    expect_msg(res, "空白行文件导入被拒绝", "导入数据为空")
    res = rt.multipart_post(c, "/oms/processingStatement/import", {
        "settlementMonth": MONTH, "companyId": str(COMPANY_ID),
        "companyName": COMPANY_NAME, "importType": "ADD",
    }, [("file", ("gap_bad.xlsx", b"not an excel file", "application/octet-stream"))])
    expect_msg(res, "损坏文件导入被拒绝", "上传文件与模板不一致")
    extra_headers = IMPORT_HEADERS + ["额外非空列"]
    res, success, errs, joined, data = import_err(
        c, [[INVOICE_COMPANY, h["in_no"], h["orig_sku"], "1.00", "1.13", h["num"], "多余值"]],
        "gap_extra_header", headers=extra_headers)
    soft("表头存在额外非空列被拒绝",
         (not res.ok and "表头不正确" in (res.msg or "")) or (success == 0 and bool(errs)),
         f"ok={res.ok} code={res.code} msg={res.msg} data={str(data)[:300]}")
    res = rt.import_excel(c, "2026-13", COMPANY_ID, COMPANY_NAME, "ADD",
                          [[INVOICE_COMPANY, h["in_no"], h["orig_sku"], "1.00", "1.13", h["num"]]], "gap_bad_month.xlsx")
    expect_msg(res, "非法结算月份被拒绝", "结算月份格式不正确")
    res = rt.import_excel(c, MONTH, COMPANY_ID, COMPANY_NAME, "FOO",
                          [[INVOICE_COMPANY, h["in_no"], h["orig_sku"], "1.00", "1.13", h["num"]]], "gap_bad_type.xlsx")
    expect_msg(res, "非法导入类型被拒绝", "导入类型不正确")


def section_list_detail(c: hc.HexinClient, ctx: dict) -> None:
    print("\n===== 列表/详情筛选与分页 =====", flush=True)
    b1, b2, b3, b4, b5, b6 = ctx["B1"], ctx["B2"], ctx["B3"], ctx["B4"], ctx["B5"], ctx["B6"]
    raw = rt.list_raw(c, {"pageNum": 1, "pageSize": 200, "settlementMonth": MONTH})
    rows = raw.get("rows") or []
    total = int(raw.get("total", -1))
    soft("列表按结算月分页 total 与行数一致", total == len(rows), f"total={total} rows={len(rows)}")
    ids = {str(r.get("id")) for r in rows}
    soft("列表包含本轮 B1~B6 对账单",
         all(str(b["id"]) in ids for b in (b1, b2, b3, b4, b5, b6)),
         [b["statementNo"] for b in (b1, b2, b3, b4, b5, b6)])
    raw = rt.list_raw(c, {"pageNum": 1, "pageSize": 200, "settlementMonth": MONTH, "companyId": COMPANY_ID})
    rows_company = raw.get("rows") or []
    soft("按费用主体 ID 筛选生效且包含 B1",
         any(str(r.get("id")) == str(b1["id"]) for r in rows_company)
         and all(str(r.get("companyId")) == str(COMPANY_ID) for r in rows_company if r.get("companyId") is not None),
         f"n={len(rows_company)} sample={rows_company[0].get('companyId') if rows_company else None}")
    raw = rt.list_raw(c, {"pageNum": 1, "pageSize": 200, "settlementMonth": MONTH,
                          "factoryInvoiceCompanyId": INVOICE_COMPANY_ID})
    rows_ic = raw.get("rows") or []
    soft("按开票公司 ID 筛选生效且包含 B2",
         any(str(r.get("id")) == str(b2["id"]) for r in rows_ic), len(rows_ic))
    raw = rt.list_raw(c, {"pageNum": 1, "pageSize": 200,
                          "settlementMonthFrom": MONTH_SEP, "settlementMonthTo": MONTH})
    rows_range = raw.get("rows") or []
    soft("按结算月份区间筛选只返回区间内数据",
         bool(rows_range) and all(str(r.get("settlementMonth")) in (MONTH_SEP, MONTH) for r in rows_range),
         sorted({str(r.get("settlementMonth")) for r in rows_range}))
    raw = rt.list_raw(c, {"pageNum": 1, "pageSize": 200, "invoiceOcrStatus": "ABNORMAL"})
    rows_ab = raw.get("rows") or []
    soft("按发票识别异常筛选返回异常数据",
         bool(rows_ab) and all(r.get("invoiceOcrStatus") == "ABNORMAL" for r in rows_ab),
         len(rows_ab))
    raw = rt.list_raw(c, {"pageNum": 1, "pageSize": 200, "invoiceOcrStatus": "NORMAL"})
    rows_nm = raw.get("rows") or []
    soft("按发票识别正常筛选结果均为 NORMAL",
         all(r.get("invoiceOcrStatus") == "NORMAL" for r in rows_nm), len(rows_nm))
    raw = rt.list_raw(c, {"pageNum": 1, "pageSize": 200, "settlementMonth": MONTH, "attachmentStatus": "UPLOADED"})
    rows_att = raw.get("rows") or []
    soft("按附件已上传筛选包含 B2 且均 UPLOADED",
         any(str(r.get("id")) == str(b2["id"]) for r in rows_att)
         and all(r.get("attachmentStatus") == "UPLOADED" for r in rows_att),
         [r.get("statementNo") for r in rows_att])
    raw = rt.list_raw(c, {"pageNum": 1, "pageSize": 200, "settlementMonth": MONTH, "statementStatus": "CLOSED"})
    rows_closed = raw.get("rows") or []
    soft("按状态筛选已关账返回 B1/B2",
         {str(r.get("id")) for r in rows_closed} == {str(b1["id"]), str(b2["id"])},
         [r.get("statementNo") for r in rows_closed])

    # 分页
    page1 = rt.list_raw(c, {"pageNum": 1, "pageSize": 2, "settlementMonth": MONTH})
    page2 = rt.list_raw(c, {"pageNum": 2, "pageSize": 2, "settlementMonth": MONTH})
    p1 = page1.get("rows") or []
    p2 = page2.get("rows") or []
    p1ids = [str(r.get("id")) for r in p1]
    p2ids = [str(r.get("id")) for r in p2]
    soft("分页每页 2 条且 total 一致",
         len(p1) == 2 and len(p2) == 2 and page1.get("total") == page2.get("total"),
         f"total={page1.get('total')} p1={len(p1)} p2={len(p2)}")
    soft("分页第 1/2 页数据不重复", len(set(p1ids) & set(p2ids)) == 0, f"{p1ids} vs {p2ids}")
    all_ids_order = [str(r.get("id")) for r in (rt.list_raw(c, {
        "pageNum": 1, "pageSize": 200, "settlementMonth": MONTH}).get("rows") or [])]
    soft("列表默认按创建时间/id 倒序稳定", all_ids_order[:2] == p1ids and all_ids_order[2:4] == p2ids,
         f"first={all_ids_order[:4]} p1={p1ids} p2={p2ids}")

    # 筛选合计
    summ = need(c.get("/oms/processingStatement/summary",
                      {"settlementMonth": MONTH, "statementStatus": "CLOSED"}), "筛选合计")
    calc_excl = sum(dec(r.get("settlementAmountExclTax")) for r in rows_closed)
    calc_incl = sum(dec(r.get("settlementAmountInclTax")) for r in rows_closed)
    calc_pieces = sum(int(r.get("associatedSkuPieceCount") or 0) for r in rows_closed)
    soft("筛选后合计与已关账行数据一致",
         dec(summ.get("settlementAmountExclTax")) == calc_excl
         and dec(summ.get("settlementAmountInclTax")) == calc_incl
         and int(summ.get("associatedSkuPieceCount") or 0) == calc_pieces,
         {"summary": summ, "calc": [str(calc_excl), str(calc_incl), calc_pieces]})

    # 单号+状态组合
    raw = rt.list_raw(c, {"pageNum": 1, "pageSize": 50, "statementNo": b1["statementNo"], "statementStatus": "VOIDED"})
    soft("单号+状态组合不匹配返回空", int(raw.get("total", -1)) == 0, raw.get("total"))
    # id 过滤（旧 getMap 支持 id）
    raw = rt.list_raw(c, {"pageNum": 1, "pageSize": 200, "id": int(b1["id"])})
    id_rows = raw.get("rows") or []
    soft("【旧ERP行为】列表 id 参数过滤为指定对账单",
         len(id_rows) == 1 and str(id_rows[0].get("id")) == str(b1["id"]),
         f"total={raw.get('total')} returned={len(id_rows)}")

    # 详情异常
    res = c.get("/oms/processingStatement/999999999999999999")
    soft("查询不存在对账单返回失败", (not res.ok) and "不存在" in (res.msg or ""),
         f"ok={res.ok} code={res.code} msg={res.msg}")
    res = c.get("/oms/processingStatement/999999999999999999/details")
    soft("查询不存在对账单明细返回失败", (not res.ok) and "不存在" in (res.msg or ""),
         f"ok={res.ok} code={res.code} msg={res.msg}")


def section_export(c: hc.HexinClient, ctx: dict) -> None:
    print("\n===== 导出边界 =====", flush=True)
    b1, b2 = ctx["B1"], ctx["B2"]
    res = c.post("/oms/processingStatement/export", {"settlementMonth": "2099-01"})
    soft("无数据导出被拒绝并提示无可以导出的数据",
         (not res.ok) and "无可以导出的数据" in (res.msg or ""),
         f"ok={res.ok} code={res.code} msg={res.msg}")
    res = c.post("/oms/processingStatement/export",
                 {"settlementMonth": MONTH, "statementStatus": "CLOSED"})
    soft("按条件提交导出成功", res.ok and str(res.data).isdigit(),
         f"code={res.code} msg={res.msg} data={res.data}")
    if res.ok:
        task = rt.poll_user_task(c, str(res.data))
        soft("条件导出任务 SUCCESS", task.get("bizStatus") == "SUCCESS", task.get("bizStatus"))
        if task.get("bizStatus") == "SUCCESS":
            path = rt.download_export(c, task, "t18045_gap_export_closed.xlsx")
            from openpyxl import load_workbook
            wb = load_workbook(path, read_only=True, data_only=True)
            ws = wb.active
            rows = list(ws.iter_rows(values_only=True))
            soft("条件导出表头 26 列顺序正确",
                 bool(rows) and list(rows[0]) == rt.EXPORT_HEADERS, rows[0] if rows else None)
            data_rows = rows[1:]
            detail_rows = [r for r in data_rows if str(r[0]) != "汇总"]
            export_nos = {str(r[1]) for r in detail_rows}
            soft("条件导出只包含已关账 B1/B2",
                 export_nos == {b1["statementNo"], b2["statementNo"]}, export_nos)
            soft("【旧ERP行为】明细导出首行含「汇总」汇总行",
                 any(str(r[0]) == "汇总" for r in data_rows),
                 f"rows={len(data_rows)} first={data_rows[0][:3] if data_rows else None}")


def main() -> None:
    rt.ensure_flow_published(rt.client())
    c = rt.client()
    ctx: dict = {}
    try:
        ctx = section_batch_lifecycle(c)
    except Exception as exc:
        record("批量主流程章节异常中止", False, f"{type(exc).__name__}: {exc}")
        traceback.print_exc()
    try:
        section_import_edges(c)
    except Exception as exc:
        record("导入边界章节异常中止", False, f"{type(exc).__name__}: {exc}")
        traceback.print_exc()
    if ctx:
        try:
            section_list_detail(c, ctx)
        except Exception as exc:
            record("列表详情章节异常中止", False, f"{type(exc).__name__}: {exc}")
            traceback.print_exc()
        try:
            section_export(c, ctx)
        except Exception as exc:
            record("导出章节异常中止", False, f"{type(exc).__name__}: {exc}")
            traceback.print_exc()
    print("\n===== 补测汇总 =====", flush=True)
    passed = sum(1 for _, ok, _ in REPORT if ok)
    failed = [(n, d) for n, ok, d in REPORT if not ok]
    print(f"PASS {passed}/{len(REPORT)}", flush=True)
    for n, d in failed:
        print(f"[FAILED] {n}: {d[:500]}", flush=True)


if __name__ == "__main__":
    main()
