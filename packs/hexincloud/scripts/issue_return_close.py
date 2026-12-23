"""收口：作废拦截、缺疵品仓、整批不审、质检作废、非质检员、缺质检单、不质检上架。"""

import json
import subprocess
from pathlib import Path

import sys as _sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))

from _project_paths import query_script, repo_root, toolkit_python

ROOT = repo_root()
PY = toolkit_python()
QUERY = query_script()
APP_DUP = "906176515417563221"
LINE_REAL = "906176526448582667"
GOOD = ("906383875490607119", "LYR906383875368972381G", "LISTED")
DEFECT = ("906386596029427734", "LYR906383875368972381D", "WAIT_LISTING")
QC_MARK = ("906392587231981575", "LYR906392587169067096G")
QC_DONE = ("906392603187114029", "LYR906392603099033610G", "QA261106001005")
WRONG = ("906392673324265535", "LYR906392673248768049G", "QA261106001006")
MISSING = ("906392504763576417", "LYR906392504671301661G")
LEFTOVERS = (
    ("906392545649651794", "LYR906392545565765714G"),
    ("906392751610949641", "LYR906392751539646524G"),
)
NO_QC = "LYR906393923734368314G"


def sql(statement, db=None, commit=False):
    cmd = [str(PY), str(QUERY), "--env", "dev", "--sql", statement]
    if db:
        cmd.extend(["--db", db])
    if commit:
        cmd.append("--commit")
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    return [line for line in out.splitlines() if line and "行，影响" not in line]


def close_out(ctx):
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    results = []

    def step(name, fn):
        try:
            results.append(f"PASS {name}：{fn() or '通过'}")
        except Exception as ex:
            results.append(f"FAIL {name}：{ex}")
        print(results[-1], flush=True)

    step("已上架和待上架不能作废", lambda: _reject_both(page, base))
    step("原仓未配置关联疵品仓", lambda: _missing_warehouse(page, base))
    step("质检中的单让整批审核失败", lambda: _batch_blocked(page))
    step("质检中作废显示已取消", lambda: _void_mark(page, base))
    step("已完成质检不随作废改变", lambda: _void_done(page, base))
    step("非当前质检员不能提交", lambda: _wrong(page, base))
    step("没有质检单不能审核", lambda: _missing_qc(page, base))
    step("多余待审核单作废", lambda: _leftovers(page, base))
    step("不质检单上架后回写已退还", lambda: _putaway(page, base))
    report = "\n".join(results)
    if any(item.startswith("FAIL") for item in results):
        raise AssertionError(report)
    return {"close_report": report.replace("\n", " | ")}


def _message(page, text):
    page.get_by_text(text, exact=False).last.wait_for(timeout=12000)


def _void(page, base, in_id, in_no, expect):
    page.goto(f"{base}/wms/orderInChild/create?id={in_id}", wait_until="domcontentloaded")
    page.locator("form").get_by_text(in_no, exact=True).first.wait_for()
    page.get_by_role("button", name="作废", exact=True).click()
    box = page.locator(".el-message-box")
    box.wait_for()
    box.get_by_role("button", name="确定", exact=True).click()
    _message(page, expect)


def _reject_both(page, base):
    for in_id, in_no, keep in (GOOD, DEFECT):
        _void(page, base, in_id, in_no, "状态不等于待审核")
        status = sql(f"select in_status from wms_order_in where id = {in_id}")[0]
        if status != keep:
            raise AssertionError(f"{in_no} 变成 {status}")
    return "两张单都仍保持原状态"


def _api(page, method, path, body=None):
    return page.evaluate(
        """async ({method, path, body}) => {
          const headers = {
            Authorization: 'Bearer ' + localStorage.getItem('Admin-Token'),
            clientid: 'e5cd7e4891bf95d1d19206ce24a7b32e',
            'Content-Type': 'application/json'
          };
          const res = await fetch('/dev-api' + path, {
            method,
            headers,
            body: body == null ? undefined : JSON.stringify(body)
          });
          return await res.text();
        }""",
        {"method": method, "path": path, "body": body},
    )


def _missing_warehouse(page, base):
    raw = _api(page, "GET", "/masterdata/warehouse/565")
    data = json.loads(raw)["data"]
    original = data.get("associatedDefectInsideStorageId")
    data["associatedDefectInsideStorageId"] = None
    saved = json.loads(_api(page, "PUT", "/masterdata/warehouse", data))
    if saved.get("code") != 200:
        raise AssertionError(saved)
    try:
        page.goto(f"{base}/requisitionChild/detail?id={APP_DUP}", wait_until="domcontentloaded")
        page.get_by_role("button", name="申请退还", exact=True).click()
        dialog = page.locator("section.standard-modal").last
        dialog.wait_for()
        dialog.locator("table.detail-table tbody tr input").last.fill("1")
        page.get_by_role("button", name="确认申请退还", exact=True).click()
        _message(page, "原仓未配置关联疵品仓")
    finally:
        data["associatedDefectInsideStorageId"] = original
        restored = json.loads(_api(page, "PUT", "/masterdata/warehouse", data))
        if restored.get("code") != 200:
            raise AssertionError(f"恢复失败 {restored}")
    linked = sql(
        "select associated_defect_inside_storage_id from md_warehouse where id = 565",
        db="hexin_masterdata",
    )[0]
    if linked != "971":
        raise AssertionError(f"关联没有恢复：{linked}")
    return "未配置时不能确认，关联已恢复"


def _batch_blocked(page):
    text = _api(page, "PUT", "/wms/orderIn/batchApprovePurchaseOrderIn", [int(QC_MARK[0]), int(QC_DONE[0])])
    if "质检未完成，无法审核" not in text:
        raise AssertionError(text[:300])
    for in_id in (QC_MARK[0], QC_DONE[0]):
        status = sql(f"select in_status from wms_order_in where id = {in_id}")[0]
        if status != "WAIT_REVIEW":
            raise AssertionError(f"{in_id} 变成 {status}")
    return "两张都还是待审核"


def _void_mark(page, base):
    in_id, in_no = QC_MARK
    _void(page, base, in_id, in_no, "作废成功")
    qc = sql(f"select status from oms_qc_inspection where source_doc_no = '{in_no}'", db="hexin_oms")[0]
    if qc != "cancelled":
        raise AssertionError(qc)
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    page.get_by_placeholder("请输入入库单号").fill(in_no)
    page.keyboard.press("Enter")
    text = page.locator("table tbody tr").filter(has_text=in_no).first.inner_text()
    if "已取消" not in text:
        raise AssertionError(text[:180])
    pending = sql(
        "select return_pending_qty from wms_requisition_document_line l "
        "join wms_requisition_document d on d.id = l.document_id "
        "where d.application_id = 906187024053297215 and d.kind = 'OUTBOUND'"
    )[0]
    if pending != "0":
        raise AssertionError(f"退还中没有释放：{pending}")
    return f"质检 {qc}，列表已取消，退还中 {pending}"


def _void_done(page, base):
    in_id, in_no, qc_no = QC_DONE
    _void(page, base, in_id, in_no, "作废成功")
    qc = sql(f"select status from oms_qc_inspection where qc_order_no = '{qc_no}'", db="hexin_oms")[0]
    if qc != "completed":
        raise AssertionError(qc)
    return f"{qc_no} 仍是 completed"


def _wrong(page, base):
    in_id, in_no, qc_no = WRONG
    page.goto(f"{base}/purchase/qc/otherInboundQc", wait_until="domcontentloaded")
    page.get_by_placeholder("支持模糊搜索").fill(qc_no)
    page.keyboard.press("Enter")
    row = page.locator("table tbody tr").filter(has_text=qc_no).first
    row.wait_for()
    row.get_by_role("button", name="更多").click()
    page.get_by_role("button", name="分配", exact=True).click()
    page.get_by_text("分配质检员", exact=True).wait_for()
    page.locator(".el-dialog .el-select__wrapper").click()
    page.locator(".el-dialog .el-select__input").fill("测试")
    item = page.locator(".el-select-dropdown__item").filter(has_text="测试").first
    item.wait_for(state="attached")
    item.evaluate("el => el.click()")
    page.locator(".el-dialog").get_by_role("button", name="确定", exact=True).click()
    _message(page, "分配成功")
    page.goto(f"{base}/purchase/qc/otherInboundQc", wait_until="domcontentloaded")
    page.get_by_placeholder("支持模糊搜索").fill(qc_no)
    page.keyboard.press("Enter")
    page.locator("table tbody tr").filter(has_text=qc_no).first.get_by_role("button", name="编辑", exact=True).click()
    page.get_by_text("其他入库质检编辑", exact=True).wait_for()
    page.locator("table.order-table tbody tr td:nth-child(6) input").fill("1")
    page.locator("table.order-table tbody tr td:nth-child(7) input").fill("0")
    page.get_by_role("button", name="提交结果", exact=True).click()
    _message(page, "你不是当前质检单的质检员")
    _void(page, base, in_id, in_no, "作废成功")
    return f"{qc_no} 不能由当前账号提交"


def _missing_qc(page, base):
    in_id, in_no = MISSING
    sql(f"update oms_qc_inspection set del_flag = '1' where source_doc_no = '{in_no}'", db="hexin_oms", commit=True)
    try:
        text = _api(page, "PUT", "/wms/orderIn/batchApprovePurchaseOrderIn", [int(in_id)])
        if "质检未完成，无法审核" not in text:
            raise AssertionError(text[:300])
        if sql(f"select in_status from wms_order_in where id = {in_id}")[0] != "WAIT_REVIEW":
            raise AssertionError("被审核了")
    finally:
        sql(f"update oms_qc_inspection set del_flag = '0' where source_doc_no = '{in_no}'", db="hexin_oms", commit=True)
    _void(page, base, in_id, in_no, "作废成功")
    return f"{in_no} 缺质检单时不能审核"


def _leftovers(page, base):
    for in_id, in_no in LEFTOVERS:
        if sql(f"select in_status from wms_order_in where id = {in_id}")[0] == "WAIT_REVIEW":
            _void(page, base, in_id, in_no, "作废成功")
    return "已作废"


def _putaway(page, base):
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    page.get_by_placeholder("请输入入库单号").fill(NO_QC)
    page.keyboard.press("Enter")
    page.locator("table tbody tr").filter(has_text=NO_QC).first.locator("input.standard-checkbox").click()
    page.get_by_role("button", name="一键上架", exact=True).click()
    page.locator(".el-message-box").get_by_role("button", name="确定", exact=True).click()
    _message(page, "操作成功")
    status = sql(f"select in_status from wms_order_in where in_no = '{NO_QC}'")[0]
    pending = sql(f"select return_pending_qty, returned_qty from wms_requisition_document_line where id = {LINE_REAL}")[0]
    if status != "LISTED" or pending != "0\t1":
        raise AssertionError(f"{status} {pending}")
    return f"{NO_QC} 已上架，已退还 1"
