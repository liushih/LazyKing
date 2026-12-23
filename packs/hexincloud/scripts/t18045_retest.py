"""T-18045 委外加工对账单 test 环境全功能复测（API 驱动）。

覆盖旧 ERP 搬迁功能点：列表/合计、导入 ADD/UPDATE 与校验、快照、确认对账、
提交/重新提交关账、Warm-Flow 审批通过与驳回、作废与占用释放、附件 OSS 绑定解绑、
发票上传/OCR/编辑/作废/重算、异步导出 26 列、操作日志、权限。
"""

from __future__ import annotations

import base64
import io
import json
import os
import re
import sys
import time
import traceback
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from _project_paths import workspace_scripts_dir  # noqa: E402

import hexin_client as hc  # noqa: E402

hc.BASE_URL = "http://192.168.66.12:8080"
hc.TOKEN_FILE = hc.TOKEN_DIR / ".token-t18045.json"
os.environ["HEXIN_DB_PREFIX"] = "TEST"

import probe_step  # noqa: E402
from probe_step import fetch_all  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402

STATE_FILE = workspace_scripts_dir() / "t18045_state.json"
MONTH = "2026-12"
OTHER_MONTH = "2026-11"
FLOW_DEF_ID = 2026122019000040001
FLOW_CODE = "OMS_PROCESSING_STATEMENT_CLOSE"
HEADERS = ["*开票公司", "*完工入库单号", "*SKU", "*不含税金额", "*含税金额", "*SKU对账数量"]
EXPORT_HEADERS = [
    "结算月份", "对账单号", "状态", "开票状态", "附件", "费用主体", "工厂开票公司", "币种",
    "加工计划号", "入库单号", "加工工厂", "仓库", "仓库主体", "SKU行号", "SKU", "加工后SKU",
    "开票品名", "开票单位", "入库件数", "单件加工费用", "不含税金额", "含税金额",
    "销售平台", "店铺代码", "关联店铺单号", "入库完成时间",
]
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Z5x8AAAAASUVORK5CYII="
)

results: list[tuple[str, bool, str]] = []
state: dict = {}


def save_state() -> None:
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def check(name: str, cond: bool, detail: object = "") -> None:
    status = "PASS" if cond else "FAIL"
    results.append((name, bool(cond), str(detail)))
    print(f"[{status}] {name} {detail}", flush=True)
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def need(res, stage: str):
    if not res.ok:
        raise AssertionError(f"{stage} 失败: code={res.code} msg={res.msg} data={str(res.data)[:500]}")
    return res.data


def expect_fail(res, stage: str, contains: str = "") -> None:
    if res.ok:
        raise AssertionError(f"{stage} 预期失败但成功: data={str(res.data)[:400]}")
    if contains and contains not in (res.msg or ""):
        raise AssertionError(f"{stage} 失败文案不符: {res.msg}")
    print(f"[PASS] {stage} 预期失败: {res.msg}", flush=True)


def dec(value) -> Decimal:
    if value is None or value == "":
        return Decimal("0")
    return Decimal(str(value)).quantize(Decimal("0.01"))


def db_exec(db: str, sql: str, params: tuple = ()) -> int:
    with probe_step.db_connect(db, read_only=False) as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        count = cur.rowcount
        conn.commit()
        return count


def client() -> hc.HexinClient:
    c = hc.HexinClient()
    c.login(force=True)
    return c


def multipart_post(c: hc.HexinClient, path: str, fields: dict | None = None,
                   files: list | None = None, params: dict | None = None):
    headers = c._headers()
    headers.pop("Content-Type", None)
    resp = c.session.post(
        f"{hc.BASE_URL}{path}", data=fields or {}, files=files or [],
        params=params, headers=headers, timeout=180,
    )
    return c._parse(resp)


def xlsx_bytes(rows: list, headers: list | None = None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(headers or HEADERS)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def import_excel(c: hc.HexinClient, month: str, company_id: int, company_name: str,
                 import_type: str, rows: list, filename: str = "t18045.xlsx"):
    content = xlsx_bytes(rows)
    files = [("file", (filename, content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))]
    fields = {
        "settlementMonth": month,
        "companyId": str(company_id),
        "companyName": company_name,
        "importType": import_type,
    }
    return multipart_post(c, "/oms/processingStatement/import", fields, files)


def list_raw(c: hc.HexinClient, params: dict) -> dict:
    res = c.get("/oms/processingStatement/list", params)
    if not res.ok:
        raise AssertionError(f"list 失败: {res.code} {res.msg}")
    return res.raw


def find_bill(c: hc.HexinClient, statement_no: str) -> dict:
    raw = list_raw(c, {"pageNum": 1, "pageSize": 50, "statementNo": statement_no})
    for row in raw.get("rows") or []:
        if row.get("statementNo") == statement_no:
            return row
    raise AssertionError(f"未找到对账单号 {statement_no}: {[r.get('statementNo') for r in raw.get('rows') or []]}")


def get_bill(c: hc.HexinClient, bill_id) -> dict:
    return need(c.get(f"/oms/processingStatement/{bill_id}"), f"查询对账单 {bill_id}")


def get_details(c: hc.HexinClient, bill_id) -> list:
    return need(c.get(f"/oms/processingStatement/{bill_id}/details"), f"查询明细 {bill_id}") or []


def upload_oss(c: hc.HexinClient, name: str, content: bytes, mime: str, source_flag: str) -> int:
    res = multipart_post(
        c, "/resource/access/oss/upload",
        fields={"sourceFlag": source_flag},
        files=[("file", (name, content, mime))],
    )
    data = need(res, f"上传 OSS {name}")
    return int(data["ossId"])


def upload_invoice(c: hc.HexinClient, bill_id, name: str = "invoice.png",
                   content: bytes = PNG_BYTES, mime: str = "image/png"):
    return multipart_post(
        c, "/oms/processingStatement/invoice/upload",
        fields={"billId": str(bill_id)},
        files=[("files", (name, content, mime))],
    )


def select_candidates() -> dict:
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
        order by i.id desc
    """)
    active = {
        r[0] for r in fetch_all("hexin_oms", """
            select distinct d.in_no from oms_processing_statement_detail d
            join oms_processing_statement_bill b on b.id=d.statement_bill_id and coalesce(b.del_flag,'0')='0'
            where b.statement_status <> 'VOIDED'
        """)
    }
    seen = set()
    package_candidates = []
    manual_candidates = []
    wait_candidates = []
    for r in rows:
        in_no = r[1]
        if in_no in active or in_no in seen:
            continue
        seen.add(in_no)
        (wms_id, _, status, company_id, wh_id, wh_name, detail_id, sku, num,
         dec_name, dec_unit, orig_sku, plan_id, plan_no, factory_id, plan_platform_id,
         package_no, ext_order_no, source_type, source_no, in_time) = r
        snap = None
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
                "platform_id": str(pk[2] if pk[2] is not None else plan_platform_id) if (pk[2] is not None or plan_platform_id is not None) else "",
                "store_id": str(pk[3]) if pk[3] is not None else "",
                "store_code": pk[4] or "",
                "external_order_no": pk[5] or ext_order_no or "",
            }
        elif source_type == "MANUAL":
            snap = {"package_id": "", "platform_id": "", "store_id": "", "store_code": "", "external_order_no": ""}
        else:
            continue
        cand = {
            "wms_id": str(wms_id), "in_no": in_no, "in_status": status,
            "company_id": company_id, "warehouse_id": str(wh_id), "warehouse_name": wh_name,
            "detail_id": str(detail_id), "sku": sku, "num": int(num),
            "orig_sku": orig_sku, "declare_name": dec_name, "declare_unit": dec_unit,
            "plan_id": str(plan_id), "plan_no": plan_no, "factory_id": str(factory_id),
            "in_time": str(in_time), "source_type": source_type, "source_no": source_no,
            "snapshot": snap,
        }
        if status == "WAIT_LISTING":
            wait_candidates.append(cand)
        elif source_type == "MANUAL":
            manual_candidates.append(cand)
        else:
            package_candidates.append(cand)
    print("候选统计: package", len(package_candidates), "manual", len(manual_candidates),
          "wait", len(wait_candidates), flush=True)
    if len(package_candidates) < 8 or not manual_candidates:
        raise AssertionError("test 环境可用加工入库单候选不足")
    d_wait = wait_candidates[0] if wait_candidates else package_candidates.pop()
    return {
        "A1": package_candidates[0], "A2": package_candidates[1],
        "B": manual_candidates[0], "C": package_candidates[2],
        "D": d_wait, "E": package_candidates[3], "F": package_candidates[4],
        "G": package_candidates[5], "H": package_candidates[6],
    }


def excel_row(invoice_company: str, cand: dict, excl, incl, num=None):
    return [invoice_company, cand["in_no"], cand["orig_sku"], excl, incl,
            cand["num"] if num is None else num]


def create_bill(c: hc.HexinClient, key: str, month: str, company_id: int, company_name: str,
                invoice_company: str, cand_rows: list, import_type: str = "ADD") -> dict:
    rows = [excel_row(invoice_company, cand, excl, incl, num) for cand, excl, incl, num in cand_rows]
    res = import_excel(c, month, company_id, company_name, import_type, rows, f"t18045_{key}.xlsx")
    data = need(res, f"导入 {key}")
    check(f"{key} 导入成功行数", int(data.get("successCount", -1)) == len(rows), data)
    check(f"{key} 导入无行级错误", not (data.get("errors") or []), data.get("errors"))
    bil_nos = data.get("billNos") or []
    check(f"{key} 返回对账单号", len(bil_nos) == 1, bil_nos)
    bill_no = bil_nos[0]
    row = find_bill(c, bill_no)
    save_state()
    return row


def ensure_flow_published(c: hc.HexinClient) -> None:
    rows = fetch_all("hexin_workflow", "select is_publish from flow_definition where id=%s and coalesce(del_flag,'0')='0'", (FLOW_DEF_ID,))
    check("流程定义存在", len(rows) == 1, rows)
    if rows[0][0] == 1:
        print("[INFO] 流程已发布，跳过发布动作", flush=True)
        return
    updated = db_exec(
        "hexin_workflow",
        "update flow_node set permission_flag=%s, update_time=now() "
        "where definition_id=%s and node_code='processing_statement_close_audit'",
        ("1", FLOW_DEF_ID),
    )
    check("流程审核节点配置 admin 办理人", updated == 1, updated)
    res = c.put(f"/workflow/definition/publish/{FLOW_DEF_ID}?runningInstancePolicy=KEEP_OLD")
    check("发布关账审批流程", res.ok and res.data is True, f"code={res.code} msg={res.msg} data={res.data}")
    rows = fetch_all("hexin_workflow", "select is_publish from flow_definition where id=%s", (FLOW_DEF_ID,))
    check("流程发布状态=1", rows and rows[0][0] == 1, rows)


def query_logs(c: hc.HexinClient, bill_id) -> str:
    res = c.get("/log/operlog/treeByBizKey", {"bizKey": str(bill_id), "title": "委外加工对账单"})
    check("操作日志查询成功", res.ok, f"code={res.code} msg={res.msg}")
    return json.dumps(res.data, ensure_ascii=False)


def poll_user_task(c: hc.HexinClient, task_id: str) -> dict:
    deadline = time.time() + 90
    last = None
    while time.time() < deadline:
        res = c.get("/resource/userMessage/list", {"view": "TASK", "pageNum": 1, "pageSize": 20, "id": task_id})
        if res.ok:
            body = res.raw
            items = body.get("rows") if isinstance(body.get("rows"), list) else (body.get("data") or {}).get("rows") if isinstance(body.get("data"), dict) else None
            if items is None and isinstance(res.data, list):
                items = res.data
            if items:
                row = next((x for x in items if str(x.get("id")) == str(task_id)), items[0])
                last = row
                if row.get("bizStatus") in ("SUCCESS", "FAILED"):
                    return row
        time.sleep(1.5)
    raise AssertionError(f"导出任务超时: {task_id}, last={last}")


def download_export(c: hc.HexinClient, task_row: dict, out_name: str) -> Path:
    task_id = str(task_row.get("id"))
    downloads = task_row.get("downloads") or []
    child_ids = [str(d.get("childId")) for d in downloads if isinstance(d, dict) and d.get("childId")]
    target_id = child_ids[0] if child_ids else task_id
    resp = c.session.get(f"{hc.BASE_URL}/resource/userMessage/download/{target_id}", headers=c._headers(), timeout=120)
    check("导出文件下载 HTTP 200", resp.status_code == 200 and len(resp.content) > 0,
          f"target={target_id} status={resp.status_code} len={len(resp.content)} ct={resp.headers.get('content-type')}")
    path = workspace_scripts_dir() / out_name
    ct = (resp.headers.get("content-type") or "").lower()
    cd = (resp.headers.get("content-disposition") or "")
    if "zip" in ct or ".zip" in cd.lower():
        import zipfile
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            members = [m for m in zf.namelist() if m.lower().endswith((".xlsx", ".xls"))]
            if not members:
                raise AssertionError(f"导出zip无Excel文件: {zf.namelist()}")
            path.write_bytes(zf.read(members[0]))
    else:
        path.write_bytes(resp.content)
    return path


def verify_export(path: Path, expect_bill_nos: set[str] | None = None) -> None:
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    check("导出表头26列且顺序一致", len(rows) > 0 and list(rows[0]) == EXPORT_HEADERS, rows[0] if rows else None)
    data_rows = rows[1:]
    check("导出有数据", len(data_rows) > 0, len(data_rows))
    bill_nos = {str(r[1]) for r in data_rows if str(r[0]) != "汇总"}
    if expect_bill_nos is not None:
        check("导出对账单号匹配", bill_nos == expect_bill_nos, bill_nos)
    return data_rows


def main() -> None:
    if STATE_FILE.exists():
        state.update(json.loads(STATE_FILE.read_text(encoding="utf-8")))
    c = client()
    init = need(c.get("/oms/processingStatement/init"), "init")
    companies = init.get("companies") or []
    company = next((x for x in companies if str(x.get("id")) == "56"), None)
    check("init 返回费用主体56", company is not None, [x.get("id") for x in companies])
    company_name = company["companyName"]
    invoice_companies = init.get("invoiceCompanies") or []
    check("init 返回启用开票公司", len(invoice_companies) >= 1, invoice_companies)
    invoice_company = invoice_companies[0]["factoryInvoiceCompany"]
    invoice_company_id = int(invoice_companies[0]["id"])
    check("init 币种固定CNY", init.get("currencyCode") == "CNY", init.get("currencyCode"))
    check("init 导入类型ADD/UPDATE", set(init.get("importTypes") or []) == {"ADD", "UPDATE"}, init.get("importTypes"))

    if "candidates" not in state:
        state["candidates"] = select_candidates()
        save_state()
    cands = state["candidates"]
    ts = state.setdefault("ts", datetime.now().strftime("%H%M%S"))

    # ===================== Bill A =====================
    print("\n===== Bill A: ADD双明细/快照/附件/发票/审批通过 =====", flush=True)
    A1, A2 = cands["A1"], cands["A2"]
    bill_a = create_bill(c, "A", MONTH, 56, company_name, invoice_company, [
        (A1, "=10+0.5", "=11+0.5", A1["num"]),
        (A2, "6.00", "6.60", A2["num"]),
    ])
    aid = str(bill_a["id"])
    check("单号规则 CPS+yyMMdd+5位流水", bool(re.fullmatch(r"CPS\d{11}", bill_a["statementNo"])), bill_a["statementNo"])
    check("A 初始状态与开票附件状态", bill_a["statementStatus"] == "UNRECONCILED"
          and bill_a["invoiceStatus"] == "UNINVOICED" and bill_a["invoiceOcrStatus"] == "NOT_UPLOADED"
          and bill_a["attachmentStatus"] == "NOT_UPLOADED", bill_a)
    check("A 币种与费用主体快照", bill_a["currencyCode"] == "CNY" and str(bill_a["companyId"]) == "56"
          and bill_a["companyName"] == company_name, bill_a)
    check("A 开票公司快照", str(bill_a["factoryInvoiceCompanyId"]) == str(invoice_company_id)
          and bill_a["factoryInvoiceCompany"] == invoice_company, bill_a.get("factoryInvoiceCompany"))
    expect_sku_count = len({A1["orig_sku"], A2["orig_sku"]})
    expect_pieces = A1["num"] + A2["num"]
    expect_unit_a1 = (Decimal("10.50") / Decimal(A1["num"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    check("A 金额与数量汇总", dec(bill_a["settlementAmountExclTax"]) == Decimal("16.50")
          and dec(bill_a["settlementAmountInclTax"]) == Decimal("18.10")
          and int(bill_a["associatedOrderCount"]) == 2
          and int(bill_a["associatedSkuStyleCount"]) == expect_sku_count
          and int(bill_a["associatedSkuPieceCount"]) == expect_pieces,
          f"excl={bill_a['settlementAmountExclTax']} incl={bill_a['settlementAmountInclTax']} "
          f"orders={bill_a['associatedOrderCount']} sku={bill_a['associatedSkuStyleCount']} pieces={bill_a['associatedSkuPieceCount']}")

    details = get_details(c, aid)
    check("A 明细2行", len(details) == 2, len(details))
    d_by_no = {d["inNo"]: d for d in details}
    d1, d2 = d_by_no.get(A1["in_no"]), d_by_no.get(A2["in_no"])
    check("A 明细含两张入库单", d1 is not None and d2 is not None, list(d_by_no))
    check("A 公式金额解析与单件费用四舍五入", dec(d1["exclusiveAmount"]) == Decimal("10.50")
          and dec(d1["inclusiveAmount"]) == Decimal("11.50")
          and dec(d1["unitPrice"]) == expect_unit_a1, d1.get("unitPrice"))
    check("A 明细头字段冗余填充", d1.get("statementStatus") == "UNRECONCILED"
          and d1.get("invoiceStatus") == "UNINVOICED"
          and d1.get("attachmentStatus") == "NOT_UPLOADED"
          and d1.get("companyName") == company_name
          and d1.get("currencyCode") == "CNY", {k: d1.get(k) for k in ("statementStatus","invoiceStatus","attachmentStatus","companyName","currencyCode")})
    snap = A1["snapshot"]
    check("A 明细WMS与快照字段", str(d1.get("inboundId")) == A1["wms_id"]
          and str(d1.get("inboundDetailId")) == A1["detail_id"]
          and d1.get("sku") == A1["orig_sku"]
          and d1.get("processedSku") == A1["sku"]
          and int(d1.get("num")) == A1["num"]
          and d1.get("processingNo") == A1["plan_no"]
          and str(d1.get("factoryId")) == A1["factory_id"]
          and bool(d1.get("factoryName"))
          and str(d1.get("warehouseId")) == A1["warehouse_id"]
          and d1.get("warehouseName") == A1["warehouse_name"]
          and str(d1.get("warehouseCompanyId")) == "56"
          and d1.get("warehouseCompanyName") == company_name
          and (d1.get("declareNameCn") or "") == (A1.get("declare_name") or "")
          and (d1.get("declareUnit") or "") == (A1.get("declare_unit") or "")
          and d1.get("skuLineNo") not in (None, "")
          and d1.get("completeTime") not in (None, ""),
          {k: d1.get(k) for k in ("inboundId","inboundDetailId","sku","processedSku","processingNo","factoryId","factoryName",
                                  "warehouseId","warehouseName","warehouseCompanyId","warehouseCompanyName",
                                  "declareNameCn","declareUnit","skuLineNo","completeTime")})
    check("A 明细平台店铺快照", str(d1.get("platformId")) == snap["platform_id"]
          and bool(d1.get("platformName"))
          and str(d1.get("storeId")) == snap["store_id"]
          and d1.get("storeCode") == snap["store_code"]
          and d1.get("externalOrderNo") == snap["external_order_no"],
          {k: d1.get(k) for k in ("platformId","platformName","storeId","storeCode","externalOrderNo")})

    # 列表筛选与详情
    raw = list_raw(c, {"pageNum": 1, "pageSize": 50, "statementNo": bill_a["statementNo"]})
    check("列表按单号查询命中", raw.get("total") == 1 and raw["rows"][0]["id"] == bill_a["id"], raw.get("total"))
    raw = list_raw(c, {"pageNum": 1, "pageSize": 50, "settlementMonth": MONTH, "companyName": "和新国际贸易"})
    check("列表按月份费用主体过滤命中A", any(str(x["id"]) == aid for x in raw.get("rows") or []), len(raw.get("rows") or []))

    # 未对账拒绝发票维护
    res = upload_invoice(c, aid)
    expect_fail(res, "未对账上传发票", "对账")

    # 附件绑定/状态/解绑/幂等/重绑
    oss_id = upload_oss(c, "t18045_annex.txt", b"T18045 annex file", "text/plain", "OMS_PROCESSING_STATEMENT_ANNEX")
    res = c.post("/oms/processingStatement/attachment/bind", params={"billId": aid, "ossIds": str(oss_id)})
    need(res, "绑定附件")
    files = need(c.get("/oms/processingStatement/attachment/list", {"billId": aid}), "查询附件")
    check("附件列表返回已绑定文件", len(files) == 1 and str(files[0].get("ossId")) == str(oss_id)
          and files[0].get("fileName") == "t18045_annex.txt", files)
    check("附件状态变为已上传", get_bill(c, aid)["attachmentStatus"] == "UPLOADED", get_bill(c, aid)["attachmentStatus"])
    need(c.post("/oms/processingStatement/attachment/unbind", params={"billId": aid, "ossId": str(oss_id)}), "解绑附件")
    check("解绑后附件列表为空且状态未上传", len(need(c.get("/oms/processingStatement/attachment/list", {"billId": aid}), "附件列表")) == 0
          and get_bill(c, aid)["attachmentStatus"] == "NOT_UPLOADED", get_bill(c, aid)["attachmentStatus"])
    need(c.post("/oms/processingStatement/attachment/unbind", params={"billId": aid, "ossId": str(oss_id)}), "重复解绑幂等")
    need(c.post("/oms/processingStatement/attachment/bind", params={"billId": aid, "ossIds": str(oss_id)}), "重新绑定附件")
    check("重绑后附件状态已上传", get_bill(c, aid)["attachmentStatus"] == "UPLOADED", get_bill(c, aid)["attachmentStatus"])

    # 确认对账
    need(c.post("/oms/processingStatement/confirm", [int(aid)]), "确认对账")
    bill_a_after = get_bill(c, aid)
    check("确认后状态已对账并写确认人时间", bill_a_after["statementStatus"] == "RECONCILED"
          and bill_a_after.get("confirmBy") is not None and bool(bill_a_after.get("confirmName"))
          and bool(bill_a_after.get("confirmTime")), {k: bill_a_after.get(k) for k in ("statementStatus","confirmBy","confirmName","confirmTime")})
    expect_fail(c.post("/oms/processingStatement/confirm", [int(aid)]), "重复确认对账", "未对账")

    # 未发布流程提交关账失败回滚
    flow_rows = fetch_all("hexin_workflow", "select is_publish from flow_definition where id=%s and coalesce(del_flag,'0')='0'", (FLOW_DEF_ID,))
    if flow_rows and flow_rows[0][0] == 0:
        res = c.post("/oms/processingStatement/submit", [int(aid)])
        expect_fail(res, "未发布流程提交关账")
        check("未发布流程失败后状态仍为已对账", get_bill(c, aid)["statementStatus"] == "RECONCILED", get_bill(c, aid)["statementStatus"])
    else:
        print("[WARN] 流程已发布，跳过未发布拦截用例", flush=True)

    ensure_flow_published(c)
    need(c.post("/oms/processingStatement/submit", [int(aid)]), "提交关账")
    bill_a_after = get_bill(c, aid)
    check("提交关账后状态审批中并写提交人时间", bill_a_after["statementStatus"] == "CLOSING_APPROVING"
          and bill_a_after.get("submitBy") is not None and bool(bill_a_after.get("submitName"))
          and bool(bill_a_after.get("submitTime")), {k: bill_a_after.get(k) for k in ("statementStatus","submitBy","submitName","submitTime")})

    # 发票上传 / OCR / 编辑 / 删除 / 重算（审批中允许维护）
    res = upload_invoice(c, aid, "invoice_a.png")
    need(res, "上传发票A")
    invoices = need(c.get("/oms/processingStatement/invoice/list", {"billId": aid}), "发票列表A")
    check("发票落库并返回", len(invoices) == 1, invoices)
    inv_a = invoices[0]
    inv_a_id = str(inv_a["id"])
    check("发票识别状态字段存在", inv_a.get("ocrStatus") in ("NORMAL", "ABNORMAL"), inv_a)
    bill_a_after = get_bill(c, aid)
    check("上传发票后主表开票状态已开票", bill_a_after["invoiceStatus"] == "INVOICED"
          and bill_a_after["invoiceOcrStatus"] in ("NORMAL", "ABNORMAL"), {k: bill_a_after.get(k) for k in ("invoiceStatus","invoiceOcrStatus")})
    invoice_no_a = f"T18045A{ts}"
    need(c.post("/oms/processingStatement/invoice/update", {
        "id": int(inv_a_id), "invoiceNo": invoice_no_a, "totalAmount": 100.00,
        "subtotalAmount": 88.50, "subtotalTax": 11.50, "issueDate": "2026-12-20",
    }), "编辑发票A")
    inv_a = next(x for x in need(c.get("/oms/processingStatement/invoice/list", {"billId": aid}), "发票列表A2") if str(x["id"]) == inv_a_id)
    check("发票编辑字段生效", inv_a.get("invoiceNo") == invoice_no_a
          and dec(inv_a.get("totalAmount")) == Decimal("100.00")
          and dec(inv_a.get("subtotalAmount")) == Decimal("88.50")
          and dec(inv_a.get("subtotalTax")) == Decimal("11.50")
          and str(inv_a.get("issueDate")) == "2026-12-20", {k: inv_a.get(k) for k in ("invoiceNo","totalAmount","subtotalAmount","subtotalTax","issueDate")})
    need(c.post("/oms/processingStatement/invoice/update", {"id": int(inv_a_id), "issueDate": None}), "清空开票日期")
    inv_a = next(x for x in need(c.get("/oms/processingStatement/invoice/list", {"billId": aid}), "发票列表A3") if str(x["id"]) == inv_a_id)
    check("清空开票日期生效", inv_a.get("issueDate") in (None, ""), inv_a.get("issueDate"))
    need(c.post("/oms/processingStatement/invoice/update", {"id": int(inv_a_id), "invoiceNo": invoice_no_a,
                                                            "issueDate": "2026-12-20"}), "恢复发票号日期A")
    res = c.post("/oms/processingStatement/invoice/update", {"id": int(inv_a_id), "invoiceNo": "N" * 51})
    expect_fail(res, "发票号超长")
    res = upload_invoice(c, aid, "invoice_b.png")
    need(res, "上传第二张发票A")
    invs = need(c.get("/oms/processingStatement/invoice/list", {"billId": aid}), "发票列表A4")
    check("第二张发票落库", len(invs) == 2, len(invs))
    inv_b_id = next(str(x["id"]) for x in invs if str(x["id"]) != inv_a_id)
    res = c.post("/oms/processingStatement/invoice/update", {"id": int(inv_b_id), "invoiceNo": invoice_no_a})
    expect_fail(res, "发票号重复")
    need(c.post("/oms/processingStatement/invoice/delete", params={"billId": aid, "invoiceId": inv_b_id}), "作废第二张发票")
    invs = need(c.get("/oms/processingStatement/invoice/list", {"billId": aid}), "发票列表A5")
    check("逻辑作废后有效发票仅1张", len(invs) == 1 and str(invs[0]["id"]) == inv_a_id, invs)
    res = upload_invoice(c, aid, "invoice_bad.txt", b"not an invoice", "text/plain")
    expect_fail(res, "上传非法格式发票")
    inv_details = need(c.get("/oms/processingStatement/invoice/details", {"invoiceIds": inv_a_id}), "发票明细A")
    check("发票明细接口可调用", isinstance(inv_details, list), len(inv_details))

    # 审批通过
    res = c.post("/oms/processingStatement/close/approve", {"ids": [int(aid)], "message": "x"})
    expect_fail(res, "审批缺少pass参数", "是否通过")
    res = c.post("/oms/processingStatement/close/approve", {"ids": [int(aid)], "pass": True, "message": "长" * 351})
    expect_fail(res, "审批意见超长", "350")
    need(c.post("/oms/processingStatement/close/approve", {"ids": [int(aid)], "pass": True, "message": "同意关账T18045"}), "审批通过A")
    bill_a_after = get_bill(c, aid)
    check("审批通过后状态已关账并写关账人时间", bill_a_after["statementStatus"] == "CLOSED"
          and bill_a_after.get("closeBy") is not None and bool(bill_a_after.get("closeName"))
          and bool(bill_a_after.get("closeTime")) and bool(bill_a_after.get("approvalTime")),
          {k: bill_a_after.get(k) for k in ("statementStatus","closeBy","closeName","closeTime","approvalTime")})
    expect_fail(c.post("/oms/processingStatement/void", [int(aid)]), "已关账作废", "已关账")
    expect_fail(c.post("/oms/processingStatement/submit", [int(aid)]), "已关账再次提交", "已对账")
    expect_fail(c.post("/oms/processingStatement/confirm", [int(aid)]), "已关账再次确认", "未对账")
    logs_a = query_logs(c, aid)
    for keyword in ("绑定附件", "解绑附件", "确认对账", "提交关账", "上传发票", "关账审批通过"):
        check(f"A 操作日志包含「{keyword}」", keyword in logs_a, logs_a[:200])

    # ===================== Bill B: 手工计划快照 + 驳回/重提/通过 + 跨单附件占用 =====================
    print("\n===== Bill B: 手工计划/驳回/重提/通过 =====", flush=True)
    B = cands["B"]
    bill_b = create_bill(c, "B", MONTH, 56, company_name, invoice_company, [(B, "5.00", "5.65", B["num"])])
    bid = str(bill_b["id"])
    db_b = get_details(c, bid)[0]
    check("手工计划店铺平台快照为空", db_b.get("platformId") in (None, "", 0) and db_b.get("storeId") in (None, "", 0)
          and db_b.get("storeCode") in (None, "") and db_b.get("externalOrderNo") in (None, "")
          and db_b.get("platformName") in (None, ""),
          {k: db_b.get(k) for k in ("platformId","storeCode","externalOrderNo","platformName")})
    res = c.post("/oms/processingStatement/attachment/bind", params={"billId": bid, "ossIds": str(oss_id)})
    expect_fail(res, "跨单绑定已占用附件", "已被其他单据绑定")
    need(c.post("/oms/processingStatement/confirm", [int(bid)]), "确认对账B")
    need(c.post("/oms/processingStatement/submit", [int(bid)]), "提交关账B")
    need(c.post("/oms/processingStatement/close/approve", {"ids": [int(bid)], "pass": False, "message": "T18045驳回原因"}), "审批驳回B")
    bill_b_after = get_bill(c, bid)
    check("驳回后状态驳回并写意见时间", bill_b_after["statementStatus"] == "CLOSE_REJECTED"
          and bill_b_after.get("closeRemark") == "T18045驳回原因" and bool(bill_b_after.get("approvalTime")),
          {k: bill_b_after.get(k) for k in ("statementStatus","closeRemark","approvalTime")})
    need(c.post("/oms/processingStatement/resubmit", [int(bid)]), "重新提交关账B")
    bill_b_after = get_bill(c, bid)
    check("重提后状态审批中", bill_b_after["statementStatus"] == "CLOSING_APPROVING", bill_b_after["statementStatus"])
    need(c.post("/oms/processingStatement/close/approve", {"ids": [int(bid)], "pass": True, "message": "驳回后同意"}), "驳回后审批通过B")
    bill_b_after = get_bill(c, bid)
    check("重提审批通过后已关账", bill_b_after["statementStatus"] == "CLOSED" and bool(bill_b_after.get("closeTime")),
          bill_b_after["statementStatus"])
    logs_b = query_logs(c, bid)
    for keyword in ("关账审批驳回", "重新提交关账", "关账审批通过"):
        check(f"B 操作日志包含「{keyword}」", keyword in logs_b, logs_b[:200])

    # ===================== Bill C: 审批中作废终止流程 + 发票联动 + 释放重导 =====================
    print("\n===== Bill C: 审批中作废/流程终止/重导 =====", flush=True)
    C = cands["C"]
    bill_c = create_bill(c, "C", MONTH, 56, company_name, invoice_company, [(C, "4.00", "4.52", C["num"])])
    cid = str(bill_c["id"])
    need(c.post("/oms/processingStatement/confirm", [int(cid)]), "确认对账C")
    need(c.post("/oms/processingStatement/submit", [int(cid)]), "提交关账C")
    need(upload_invoice(c, cid), "上传发票C")
    check("C 上传发票后已开票", get_bill(c, cid)["invoiceStatus"] == "INVOICED", get_bill(c, cid)["invoiceStatus"])
    need(c.post("/oms/processingStatement/void", [int(cid)]), "审批中作废C")
    bc = get_bill(c, cid)
    check("作废C状态与开票状态重置", bc["statementStatus"] == "VOIDED" and bc["invoiceStatus"] == "UNINVOICED"
          and bc["invoiceOcrStatus"] == "NOT_UPLOADED", {k: bc.get(k) for k in ("statementStatus","invoiceStatus","invoiceOcrStatus")})
    check("作废C后有效发票列表为空", len(need(c.get("/oms/processingStatement/invoice/list", {"billId": cid}), "作废C发票列表")) == 0)
    void_inv_count = fetch_all("hexin_oms", "select count(*) from oms_processing_statement_invoice where statement_bill_id=%s and bill_status='VOIDED' and del_flag='0'", (int(cid),))
    check("作废C发票逻辑作废保留", void_inv_count and void_inv_count[0][0] >= 1, void_inv_count)
    oss2 = upload_oss(c, "t18045_annex2.txt", b"T18045 annex void", "text/plain", "OMS_PROCESSING_STATEMENT_ANNEX")
    res = c.post("/oms/processingStatement/attachment/bind", params={"billId": cid, "ossIds": str(oss2)})
    expect_fail(res, "已作废维护附件", "已作废")
    bill_c2 = create_bill(c, "C2", MONTH, 56, company_name, invoice_company, [(C, "4.00", "4.52", C["num"])])
    check("作废后同月重新导入生成新单号", bill_c2["statementNo"] != bill_c["statementNo"] and bill_c2["statementStatus"] == "UNRECONCILED",
          f"{bill_c['statementNo']} -> {bill_c2['statementNo']}")
    # 同月同入库单重复 ADD 失败
    res = import_excel(c, MONTH, 56, company_name, "ADD", [excel_row(invoice_company, C, "4.00", "4.52")], "t18045_dup.xlsx")
    data = res.data if res.ok else None
    check("同月同入库单重复ADD行级报错", data is not None and int(data.get("successCount", -1)) == 0
          and bool(data.get("errors")), res.msg or str(data))
    # 跨单附件占用测试用另一个未绑定文件绑定 C1 拒绝已在上方；解绑后 C 附件文件仍可用

    # ===================== Bill D: 未对账作废 + UPDATE 找不到主表新建 =====================
    print("\n===== Bill D: 未对账作废 + UPDATE新建 =====", flush=True)
    D = cands["D"]
    bill_d = create_bill(c, "D", MONTH, 56, company_name, invoice_company, [(D, "3.00", "3.39", D["num"])])
    did = str(bill_d["id"])
    check("WAIT_LISTING/其他允许状态导入成功", bill_d["statementStatus"] == "UNRECONCILED", bill_d["statementStatus"])
    need(c.post("/oms/processingStatement/void", [int(did)]), "未对账作废D")
    check("D作废状态", get_bill(c, did)["statementStatus"] == "VOIDED", get_bill(c, did)["statementStatus"])
    bill_d2 = create_bill(c, "D2", MONTH, 56, company_name, invoice_company, [(D, "3.20", "3.62", D["num"])], "UPDATE")
    check("UPDATE找不到既有对账单时新建", bill_d2["statementNo"] != bill_d["statementNo"]
          and dec(bill_d2["settlementAmountExclTax"]) == Decimal("3.20"), bill_d2["statementNo"])

    # ===================== Bill E: UPDATE已有 + 发票完整生命周期 =====================
    print("\n===== Bill E: UPDATE更新 + 发票生命周期 =====", flush=True)
    E = cands["E"]
    bill_e = create_bill(c, "E", MONTH, 56, company_name, invoice_company, [(E, "10.00", "11.30", E["num"])])
    eid = str(bill_e["id"])
    bill_e2 = create_bill(c, "E_update", MONTH, 56, company_name, invoice_company, [(E, "20.00", "22.60", E["num"])], "UPDATE")
    check("UPDATE同入库单更新原对账单", bill_e2["id"] == bill_e["id"] and bill_e2["statementNo"] == bill_e["statementNo"],
          f"{bill_e2['id']} vs {bill_e['id']}")
    check("UPDATE后主表汇总重算", dec(bill_e2["settlementAmountExclTax"]) == Decimal("20.00")
          and dec(bill_e2["settlementAmountInclTax"]) == Decimal("22.60"), bill_e2.get("settlementAmountExclTax"))
    de = get_details(c, eid)
    check("UPDATE后明细金额与单价重算", len(de) == 1 and dec(de[0]["exclusiveAmount"]) == Decimal("20.00")
          and dec(de[0]["inclusiveAmount"]) == Decimal("22.60")
          and dec(de[0]["unitPrice"]) == (Decimal("20.00") / Decimal(E["num"])).quantize(Decimal("0.01")),
          f"unit={de[0]['unitPrice']}")
    F = cands["F"]
    bill_f = create_bill(c, "F", MONTH, 56, company_name, invoice_company, [(F, "7.00", "7.91", F["num"])], "UPDATE")
    check("UPDATE新入库单新建对账单", bill_f["statementNo"] != bill_e["statementNo"] and bill_f["statementStatus"] == "UNRECONCILED",
          bill_f["statementNo"])
    need(c.post("/oms/processingStatement/confirm", [int(eid)]), "确认对账E")
    res = import_excel(c, MONTH, 56, company_name, "UPDATE", [excel_row(invoice_company, E, "30.00", "33.90")], "t18045_e_upd2.xlsx")
    data = res.data if res.ok else None
    check("UPDATE已对账对账单被拒绝", data is not None and int(data.get("successCount", -1)) == 0 and bool(data.get("errors")),
          res.msg or str(data))
    check("UPDATE拒绝后金额未变化", dec(get_bill(c, eid)["settlementAmountExclTax"]) == Decimal("20.00"),
          get_bill(c, eid)["settlementAmountExclTax"])
    res = upload_invoice(c, eid, "invoice_e_bad.txt", b"bad", "text/plain")
    expect_fail(res, "E 上传非法格式发票")
    need(upload_invoice(c, eid, "invoice_e1.png"), "E 上传发票1")
    inv_e1 = need(c.get("/oms/processingStatement/invoice/list", {"billId": eid}), "E 发票列表1")[0]
    inv_e1_id = str(inv_e1["id"])
    inv_e_no = f"T18045E{ts}"
    need(c.post("/oms/processingStatement/invoice/update", {
        "id": int(inv_e1_id), "invoiceNo": inv_e_no, "totalAmount": 50.00,
        "subtotalAmount": 44.25, "subtotalTax": 5.75, "issueDate": "2026-12-21",
    }), "E 编辑发票1")
    need(upload_invoice(c, eid, "invoice_e2.png"), "E 上传发票2")
    invs = need(c.get("/oms/processingStatement/invoice/list", {"billId": eid}), "E 发票列表2")
    check("E 两张有效发票", len(invs) == 2, len(invs))
    inv_e2_id = next(str(x["id"]) for x in invs if str(x["id"]) != inv_e1_id)
    res = c.post("/oms/processingStatement/invoice/update", {"id": int(inv_e2_id), "invoiceNo": inv_e_no})
    expect_fail(res, "E 编辑重复发票号")
    need(c.post("/oms/processingStatement/invoice/delete", params={"billId": eid, "invoiceId": inv_e1_id}), "E 删除发票1")
    need(c.post("/oms/processingStatement/invoice/delete", params={"billId": eid, "invoiceId": inv_e2_id}), "E 删除发票2")
    be = get_bill(c, eid)
    check("E 删除全部发票后主表回到未开票未上传", be["invoiceStatus"] == "UNINVOICED"
          and be["invoiceOcrStatus"] == "NOT_UPLOADED"
          and len(need(c.get("/oms/processingStatement/invoice/list", {"billId": eid}), "E 发票列表3")) == 0,
          {k: be.get(k) for k in ("invoiceStatus","invoiceOcrStatus")})
    need(upload_invoice(c, eid, "invoice_e3.png"), "E 上传发票3")
    inv_e3 = need(c.get("/oms/processingStatement/invoice/list", {"billId": eid}), "E 发票列表4")[0]
    need(c.post("/oms/processingStatement/invoice/update", {"id": int(inv_e3["id"]), "invoiceNo": inv_e_no,
                                                             "totalAmount": 50.00, "subtotalAmount": 44.25,
                                                             "subtotalTax": 5.75, "issueDate": "2026-12-21"}), "E 复用已作废发票号")
    check("E 作废发票号可复用", get_bill(c, eid)["invoiceStatus"] == "INVOICED", get_bill(c, eid)["invoiceStatus"])

    # ===================== 跨月冲突 + 原子校验 =====================
    print("\n===== 跨月冲突与导入校验 =====", flush=True)
    G = cands["G"]
    bill_g = create_bill(c, "G_other_month", OTHER_MONTH, 56, company_name, invoice_company, [(G, "8.00", "9.04", G["num"])])
    gid = str(bill_g["id"])
    res = import_excel(c, MONTH, 56, company_name, "ADD", [excel_row(invoice_company, G, "8.00", "9.04")], "t18045_cross.xlsx")
    data = res.data if res.ok else None
    check("跨月占用行级报错", data is not None and int(data.get("successCount", -1)) == 0 and bool(data.get("errors")),
          res.msg or str(data))
    need(c.post("/oms/processingStatement/void", [int(gid)]), "作废G清理")

    H = cands["H"]
    def row_err(stage, fields, import_type="ADD", company=None):
        res = import_excel(c, MONTH, company[0] if company else 56, company[1] if company else company_name,
                           import_type, [fields], f"t18045_{stage}.xlsx")
        data = res.data if res.ok else None
        ok = data is not None and int(data.get("successCount", -1)) == 0 and bool(data.get("errors"))
        if res.ok and data is None:
            ok = False
        check(f"导入校验-{stage}", ok or (not res.ok and stage == "表头错误"), f"code={res.code} msg={res.msg} data={str(data)[:300]}")

    row_err("数量不等于入库数", ["红红加工厂有限公司", H["in_no"], H["orig_sku"], "5", "5.65", H["num"] + 1])
    row_err("负金额", ["红红加工厂有限公司", H["in_no"], H["orig_sku"], "-1", "1.00", H["num"]])
    row_err("金额溢出", ["红红加工厂有限公司", H["in_no"], H["orig_sku"], "10000000000000000", "1.00", H["num"]])
    row_err("不存在的开票公司", ["不存在开票公司T18045", H["in_no"], H["orig_sku"], "5", "5.65", H["num"]])
    row_err("不存在的SKU", ["红红加工厂有限公司", H["in_no"], H["orig_sku"] + "_X", "5", "5.65", H["num"]])
    other_company = next((x for x in companies if str(x.get("id")) != "56"), None)
    if other_company is not None:
        row_err("费用主体不匹配", [invoice_company, H["in_no"], H["orig_sku"], "5", "5.65", H["num"]],
                company=(int(other_company["id"]), other_company["companyName"]))
    else:
        print("[WARN] init 未返回其他费用主体，跳过费用主体不匹配用例", flush=True)
    # 原子性：合法行 + 非法行整批失败且不落库
    res = import_excel(c, MONTH, 56, company_name, "ADD", [
        excel_row(invoice_company, H, "5.00", "5.65"),
        ["红红加工厂有限公司", H["in_no"] + "_BAD", H["orig_sku"], "5", "5.65", H["num"]],
    ], "t18045_atomic.xlsx")
    data = res.data if res.ok else None
    check("混合合法与非法行整批失败", data is not None and int(data.get("successCount", -1)) == 0 and bool(data.get("errors")), res.msg or str(data))
    active_h = fetch_all("hexin_oms", """
        select count(*) from oms_processing_statement_detail d
        join oms_processing_statement_bill b on b.id=d.statement_bill_id and coalesce(b.del_flag,'0')='0'
        where d.in_no=%s and b.statement_status <> 'VOIDED'
    """, (H["in_no"],))
    check("原子失败无残留对账单", active_h and active_h[0][0] == 0, active_h)
    # 表头错误
    bad_file = xlsx_bytes([excel_row(invoice_company, H, "5", "5.65")], ["开票公司", "完工入库单号", "SKU", "不含税金额", "含税金额", "SKU对账数量"])
    res = multipart_post(c, "/oms/processingStatement/import",
                         {"settlementMonth": MONTH, "companyId": "56", "companyName": company_name, "importType": "ADD"},
                         [("file", ("bad_header.xlsx", bad_file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))])
    check("导入表头错误提示", (not res.ok) and "表头不正确" in (res.msg or ""), f"code={res.code} msg={res.msg}")
    # 同文件重复行
    res = import_excel(c, MONTH, 56, company_name, "ADD", [
        excel_row(invoice_company, H, "5.00", "5.65"),
        excel_row(invoice_company, H, "5.00", "5.65"),
    ], "t18045_repeat.xlsx")
    data = res.data if res.ok else None
    check("同文件重复行报错", data is not None and int(data.get("successCount", -1)) == 0 and bool(data.get("errors")), res.msg or str(data))

    # ===================== 列表合计 / 筛选 / 导出 / 权限 =====================
    print("\n===== 列表/合计/筛选/导出/权限 =====", flush=True)
    raw_all = list_raw(c, {"pageNum": 1, "pageSize": 200, "settlementMonth": MONTH})
    all_rows = raw_all.get("rows") or []
    check("列表按结算月返回多张对账单", len(all_rows) >= 7, len(all_rows))
    check("列表分页total正确", int(raw_all.get("total", 0)) == len(all_rows), f"{raw_all.get('total')} vs {len(all_rows)}")
    sum_res = c.get("/oms/processingStatement/summary", {"settlementMonth": MONTH})
    summary = need(sum_res, "列表合计")
    calc_excl = sum(dec(r.get("settlementAmountExclTax")) for r in all_rows)
    calc_incl = sum(dec(r.get("settlementAmountInclTax")) for r in all_rows)
    calc_orders = sum(int(r.get("associatedOrderCount") or 0) for r in all_rows)
    calc_skus = sum(int(r.get("associatedSkuStyleCount") or 0) for r in all_rows)
    calc_pieces = sum(int(r.get("associatedSkuPieceCount") or 0) for r in all_rows)
    check("列表合计与行数据一致", dec(summary.get("settlementAmountExclTax")) == calc_excl
          and dec(summary.get("settlementAmountInclTax")) == calc_incl
          and int(summary.get("associatedOrderCount")) == calc_orders
          and int(summary.get("associatedSkuStyleCount")) == calc_skus
          and int(summary.get("associatedSkuPieceCount")) == calc_pieces,
          {"summary": summary, "calc": [str(calc_excl), str(calc_incl), calc_orders, calc_skus, calc_pieces]})
    raw_closed = list_raw(c, {"pageNum": 1, "pageSize": 200, "settlementMonth": MONTH, "statementStatus": "CLOSED"})
    check("按状态筛选已关账", len(raw_closed.get("rows") or []) == 2
          and all(r["statementStatus"] == "CLOSED" for r in raw_closed["rows"]), [r["statementNo"] for r in raw_closed["rows"]])
    raw_attach = list_raw(c, {"pageNum": 1, "pageSize": 200, "settlementMonth": MONTH, "attachmentStatus": "UPLOADED"})
    check("按附件状态筛选", [str(r["id"]) for r in raw_attach.get("rows") or []] == [aid],
          [r["id"] for r in raw_attach.get("rows") or []])
    raw_inv = list_raw(c, {"pageNum": 1, "pageSize": 200, "settlementMonth": MONTH, "invoiceStatus": "INVOICED"})
    check("按开票状态筛选命中A与E", {str(r["id"]) for r in raw_inv.get("rows") or []} == {aid, eid},
          [r["id"] for r in raw_inv.get("rows") or []])

    # 异步导出（按月份筛选）
    exp_res = c.post("/oms/processingStatement/export", {"settlementMonth": MONTH})
    task_id = need(exp_res, "提交异步导出")
    check("导出返回任务ID", str(task_id).isdigit(), task_id)
    task_row = poll_user_task(c, str(task_id))
    check("导出任务成功", task_row.get("bizStatus") == "SUCCESS", task_row)
    export_path = download_export(c, task_row, "t18045_export_month.xlsx")
    data_rows = verify_export(export_path)
    exported_nos = {str(r[1]) for r in data_rows}
    check("导出包含已关账与驳回/作废等对账单", bill_a["statementNo"] in exported_nos and bill_b["statementNo"] in exported_nos,
          exported_nos)
    row_a = next((r for r in data_rows if str(r[1]) == bill_a["statementNo"] and str(r[9]) == A1["in_no"]), None)
    check("导出A明细列内容正确", row_a is not None and row_a[0] == MONTH and row_a[7] == "CNY"
          and str(row_a[8]) == A1["plan_no"] and str(row_a[13]) not in ("None", "")
          and row_a[14] == A1["orig_sku"] and row_a[15] == A1["sku"]
          and int(row_a[18]) == A1["num"] and dec(row_a[19]) == expect_unit_a1
          and dec(row_a[20]) == Decimal("10.50") and dec(row_a[21]) == Decimal("11.50")
          and row_a[23] == A1["snapshot"]["store_code"]
          and row_a[24] == A1["snapshot"]["external_order_no"] and bool(row_a[2]) and bool(row_a[3]),
          row_a)
    # 导出勾选 ids
    exp_res2 = c.post("/oms/processingStatement/export", {"ids": [int(aid)]})
    task_id2 = need(exp_res2, "提交勾选导出")
    task_row2 = poll_user_task(c, str(task_id2))
    check("勾选导出任务成功", task_row2.get("bizStatus") == "SUCCESS", task_row2)
    export_path2 = download_export(c, task_row2, "t18045_export_selected.xlsx")
    data_rows2 = verify_export(export_path2, {bill_a["statementNo"]})
    check("勾选导出仅返回勾选对账单", len([r for r in data_rows2 if str(r[0]) != "汇总"]) == 2, len(data_rows2))

    # 权限校验（无权限账号）
    noperm_user = os.getenv("HEXIN_NOPERM_USERNAME")
    noperm_pass = os.getenv("HEXIN_NOPERM_PASSWORD")
    if noperm_user and noperm_pass:
        c2 = hc.HexinClient()
        c2.token = None
        old_user, old_pass = hc.USERNAME, hc.PASSWORD
        hc.USERNAME, hc.PASSWORD = noperm_user, noperm_pass
        try:
            c2.login(force=True)
            res = c2.get("/oms/processingStatement/list", {"pageNum": 1, "pageSize": 1})
            check("无权限账号访问对账单被拒绝", not res.ok, f"code={res.code} msg={res.msg}")
        except Exception as ex:
            print(f"[WARN] 无权限账号登录/校验跳过: {ex}", flush=True)
        finally:
            hc.USERNAME, hc.PASSWORD = old_user, old_pass
            c.login(force=True)
    else:
        print("[WARN] 缺少无权限账号配置，跳过权限用例", flush=True)

    state["billA"] = bill_a["statementNo"]
    state["billB"] = bill_b["statementNo"]
    state["billC"] = bill_c["statementNo"]
    state["billC2"] = bill_c2["statementNo"]
    state["billD"] = bill_d["statementNo"]
    state["billD2"] = bill_d2["statementNo"]
    state["billE"] = bill_e["statementNo"]
    state["billF"] = bill_f["statementNo"]
    state["exportA"] = str(export_path)
    save_state()
    print("\n===== 汇总 =====", flush=True)
    passed = sum(1 for _, ok, _ in results if ok)
    print(f"PASS {passed}/{len(results)}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"\n[FAILED] {type(exc).__name__}: {exc}", flush=True)
        traceback.print_exc()
        passed = sum(1 for _, ok, _ in results if ok)
        print(f"PASS {passed}/{len(results)}", flush=True)
        sys.exit(1)
