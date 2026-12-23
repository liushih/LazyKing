"""把上一轮已经开出的退还单测完，并补同一 SKU、数量 0、不质检上架。"""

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
OUT_REAL = "LYC906176526435999809"
CLONE_DOC = "906390611330652011"
CLONE_LINE = "906390611330652012"
TRACKING = "AUTOTEST-LY-002"
GOOD_IN = "LYR906383875368972381G"
GOOD_ID = "906383875490607119"
DEFECT_IN = "LYR906383875368972381D"
DEFECT_ID = "906386596029427734"
QC_MARK = ("LYR906392587169067096G", "906392587231981575")
QC_DONE = ("LYR906392603099033610G", "906392603187114029", "QA261106001005")
WRONG = ("LYR906392673248768049G", "906392673324265535", "QA261106001006")
MISSING = ("LYR906392504671301661G", "906392504763576417")
LEFTOVERS = (
    ("LYR906392545565765714G", "906392545649651794"),
    ("LYR906392751539646524G", "906392751610949641"),
)


def sql(statement, db=None, commit=False):
    cmd = [str(PY), str(QUERY), "--env", "dev", "--sql", statement]
    if db:
        cmd.extend(["--db", db])
    if commit:
        cmd.append("--commit")
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    return [line for line in out.splitlines() if line and "行，影响" not in line]


def finish(ctx):
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    results = []

    def step(name, fn):
        try:
            results.append(f"PASS {name}：{fn() or '通过'}")
        except Exception as ex:
            results.append(f"FAIL {name}：{ex}")
        print(results[-1], flush=True)

    step("已上架不能作废", lambda: _reject_void(page, base, GOOD_ID, GOOD_IN, "LISTED"))
    step("待上架不能作废", lambda: _reject_void(page, base, DEFECT_ID, DEFECT_IN, "WAIT_LISTING"))
    step("关联疵品仓未启用", lambda: _disabled_warehouse(page, base))
    step("原仓未配置关联疵品仓", lambda: _missing_warehouse(page, base))
    step("同一SKU和数量0", lambda: _dup_and_zero(page, base))
    step("质检中整批不审后作废", lambda: _batch_then_void_mark(page, base))
    step("已完成质检不随入库作废改变", lambda: _void_keep_completed_qc(page, base))
    step("非当前质检员", lambda: _wrong_inspector(page, base))
    step("没有质检单不能审核", lambda: _missing_qc(page, base))
    step("清理多余待审核退还", lambda: _void_leftovers(page, base))
    step("不质检审核并上架回写", lambda: _audit_putaway(page, base))
    report = "\n".join(results)
    failed = [item for item in results if item.startswith("FAIL")]
    if failed:
        raise AssertionError(report)
    return {"finish_report": report.replace("\n", " | ")}


def _api(page, method, path, body=None):
    return page.evaluate(
        """async ({method, path, body}) => {
          const token = localStorage.getItem('Admin-Token');
          const res = await fetch('/dev-api' + path, {
            method,
            headers: {
              Authorization: 'Bearer ' + token,
              clientid: 'e5cd7e4891bf95d1d19206ce24a7b32e',
              'Content-Type': 'application/json'
            },
            body: body == null ? undefined : JSON.stringify(body)
          });
          const text = await res.text();
          return {status: res.status, text: text.slice(0, 500)};
        }""",
        {"method": method, "path": path, "body": body},
    )


def _message(page, text, timeout=10000):
    page.get_by_text(text, exact=False).last.wait_for(timeout=timeout)


def _open_return(page, base):
    page.goto(f"{base}/requisitionChild/detail?id={APP_DUP}", wait_until="domcontentloaded")
    page.get_by_role("button", name="申请退还", exact=True).click()
    dialog = page.locator("section.standard-modal").last
    dialog.wait_for()
    return dialog


def _reject_void(page, base, in_id, in_no, keep):
    page.goto(f"{base}/wms/orderInChild/create?id={in_id}", wait_until="domcontentloaded")
    page.get_by_text(in_no, exact=True).wait_for()
    page.get_by_role("button", name="作废", exact=True).click()
    box = page.locator(".el-message-box")
    box.get_by_text("确认作废当前入库单吗").wait_for()
    box.get_by_role("button", name="确定", exact=True).click()
    _message(page, "状态不等于待审核")
    status = sql(f"select in_status from wms_order_in where id = {in_id}")[0]
    if status != keep:
        raise AssertionError(f"状态变成 {status}")
    return status


def _void(page, base, in_id, in_no):
    page.goto(f"{base}/wms/orderInChild/create?id={in_id}", wait_until="domcontentloaded")
    page.get_by_text(in_no, exact=True).wait_for()
    page.get_by_role("button", name="作废", exact=True).click()
    box = page.locator(".el-message-box")
    box.get_by_text("确认作废当前入库单吗").wait_for()
    box.get_by_role("button", name="确定", exact=True).click()
    _message(page, "作废成功")


def _disabled_warehouse(page, base):
    disabled = _api(page, "PUT", "/masterdata/warehouse/disable", [971])
    if disabled["status"] != 200 or '"code":200' not in disabled["text"]:
        raise AssertionError(f"停用疵品仓失败 {disabled}")
    try:
        dialog = _open_return(page, base)
        dialog.locator("table.detail-table tbody tr input").last.fill("1")
        page.get_by_role("button", name="确认申请退还", exact=True).click()
        _message(page, "关联疵品仓未启用")
    finally:
        restored = _api(page, "PUT", "/masterdata/warehouse/enable", [971])
        if restored["status"] != 200 or '"code":200' not in restored["text"]:
            raise AssertionError(f"恢复疵品仓失败 {restored}")
    return "停用后不能确认，仓库已重新启用"


def _missing_warehouse(page, base):
    current = _api(page, "GET", "/masterdata/warehouse/565")
    if '"code":200' not in current["text"]:
        raise AssertionError(f"读取仓库失败 {current}")
    import json
    payload = json.loads(current["text"])["data"]
    original = json.loads(json.dumps(payload))
    payload["associatedDefectInsideStorageId"] = None
    saved = _api(page, "PUT", "/masterdata/warehouse", payload)
    if '"code":200' not in saved["text"]:
        raise AssertionError(f"清空关联疵品仓失败 {saved}")
    try:
        dialog = _open_return(page, base)
        dialog.locator("table.detail-table tbody tr input").last.fill("1")
        page.get_by_role("button", name="确认申请退还", exact=True).click()
        _message(page, "原仓未配置关联疵品仓")
    finally:
        restored = _api(page, "PUT", "/masterdata/warehouse", original)
        if '"code":200' not in restored["text"]:
            raise AssertionError(f"恢复关联疵品仓失败 {restored}")
    linked = sql(
        "select associated_defect_inside_storage_id from md_warehouse where warehouse_id = 565 and warehouse_category = 'Logic'",
        db="hexin_masterdata",
    )[0]
    if linked != "971":
        raise AssertionError(f"关联疵品仓没有恢复成 971，实际 {linked}")
    return "未配置时不能确认，关联已恢复为 971"


def _dup_and_zero(page, base):
    sql(
        "insert into wms_requisition_document (id, application_id, kind, document_no, status, applicant_id) "
        f"select {CLONE_DOC}, application_id, kind, 'LYC-AUTOTEST-DUP', status, applicant_id "
        f"from wms_requisition_document where document_no = '{OUT_REAL}'",
        commit=True,
    )
    sql(
        "insert into wms_requisition_document_line (id, document_id, application_line_id, sku_id, quantity, issued_qty, returned_qty, return_pending_qty, consumed_qty) "
        f"select {CLONE_LINE}, {CLONE_DOC}, application_line_id, sku_id, 1, 1, 0, 0, 0 "
        f"from wms_requisition_document_line where id = {LINE_REAL}",
        commit=True,
    )
    try:
        dialog = _open_return(page, base)
        inputs = dialog.locator("table.detail-table tbody tr input")
        if inputs.count() < 2:
            raise AssertionError("弹窗没有两行")
        inputs.nth(0).fill("1")
        inputs.nth(1).fill("1")
        page.get_by_role("button", name="确认申请退还", exact=True).click()
        if "同一SKU请分开退还" not in dialog.inner_text():
            raise AssertionError(dialog.inner_text()[:240])
        dialog.get_by_text("不需要", exact=True).click()
        field = dialog.locator(".filter-field").filter(has_text="物流方式").first
        field.locator(".el-select__wrapper").click()
        page.locator(".el-select-dropdown__item:visible").first.click()
        dialog.locator(".filter-field").filter(has_text="物流单号").locator("input").fill(TRACKING)
        inputs.nth(0).fill("1")
        inputs.nth(1).fill("0")
        page.get_by_role("button", name="确认申请退还", exact=True).click()
        _message(page, "操作成功")
        clone_pending = sql(f"select coalesce(return_pending_qty,0) from wms_requisition_document_line where id = {CLONE_LINE}")[0]
        if clone_pending != "0":
            raise AssertionError(f"数量 0 占用退还中 {clone_pending}")
        row = sql(
            "select l.quantity, l.outbound_line_id, o.tracking_no, o.is_qc from wms_requisition_document_line l "
            "join wms_requisition_document d on d.id = l.document_id and d.kind = 'RETURN' "
            "join wms_order_in o on o.id = d.wms_id "
            f"where d.application_id = {APP_DUP} and d.status = 'RETURNING'"
        )
        if len(row) != 1:
            raise AssertionError(f"明细行数 {row}")
        qty, outbound, tracking, is_qc = row[0].split("\t")
        if qty != "1" or outbound != LINE_REAL or tracking != TRACKING or is_qc != "0":
            raise AssertionError(row[0])
        return row[0]
    finally:
        sql(f"delete from wms_requisition_document_line where id = {CLONE_LINE}", commit=True)
        sql(f"delete from wms_requisition_document where id = {CLONE_DOC}", commit=True)


def _search(page, placeholder, value):
    page.get_by_placeholder(placeholder).fill(value)
    page.keyboard.press("Enter")
    page.locator("table tbody tr").filter(has_text=value).first.wait_for()


def _batch_then_void_mark(page, base):
    in_no, in_id = QC_MARK
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    _search(page, "请输入入库单号", in_no)
    mark = page.locator("table tbody tr").filter(has_text=in_no).first
    if "(质检中)" not in mark.inner_text():
        raise AssertionError(mark.inner_text()[:160])
    mark.locator("input.standard-checkbox").click()
    no_qc = sql(
        "select o.in_no from wms_order_in o join wms_requisition_document d on d.wms_id = o.id "
        f"where d.application_id = {APP_DUP} and o.is_qc = '0' and o.in_status = 'WAIT_REVIEW' limit 1"
    )[0]
    _search(page, "请输入入库单号", no_qc)
    other = page.locator("table tbody tr").filter(has_text=no_qc).first
    if "(质检中)" in other.inner_text():
        raise AssertionError("不质检单显示了质检中")
    other.locator("input.standard-checkbox").click()
    page.get_by_role("button", name="批量审核", exact=True).click()
    page.locator(".el-message-box").get_by_role("button", name="确定", exact=True).click()
    _message(page, "质检未完成，无法审核")
    for current in (in_id,):
        if sql(f"select in_status from wms_order_in where id = {current}")[0] != "WAIT_REVIEW":
            raise AssertionError("质检中的单被审掉了")
    if sql(f"select in_status from wms_order_in where in_no = '{no_qc}'")[0] != "WAIT_REVIEW":
        raise AssertionError("整批里不质检的单也被审了")
    _void(page, base, in_id, in_no)
    qc = sql(f"select status from oms_qc_inspection where source_doc_no = '{in_no}'", db="hexin_oms")[0]
    if qc != "cancelled":
        raise AssertionError(f"待分配质检单状态 {qc}")
    shown = _row_text(page, base, in_no)
    if "已取消" not in shown:
        raise AssertionError(shown[:160])
    return f"{in_no} 已取消，质检 {qc}，不质检单 {no_qc} 仍待审核"


def _void_keep_completed_qc(page, base):
    in_no, in_id, qc_no = QC_DONE
    _void(page, base, in_id, in_no)
    qc = sql(f"select status from oms_qc_inspection where qc_order_no = '{qc_no}'", db="hexin_oms")[0]
    if qc != "completed":
        raise AssertionError(qc)
    shown = _row_text(page, base, in_no)
    if "已取消" not in shown:
        raise AssertionError(shown[:160])
    return f"{qc_no} 仍是 completed，入库显示已取消"


def _wrong_inspector(page, base):
    in_no, in_id, qc_no = WRONG
    page.goto(f"{base}/purchase/qc/otherInboundQc", wait_until="domcontentloaded")
    _search(page, "支持模糊搜索", qc_no)
    page.locator("table tbody tr").filter(has_text=qc_no).first.get_by_role("button", name="更多").click()
    page.get_by_role("button", name="分配", exact=True).click()
    page.get_by_text("分配质检员", exact=True).wait_for()
    page.locator(".el-dialog .el-select__wrapper").click()
    page.locator(".el-dialog .el-select__input").fill("测试")
    page.locator(".el-select-dropdown__item").filter(has_text="测试").first.click()
    page.locator(".el-dialog").get_by_role("button", name="确定", exact=True).click()
    _message(page, "分配成功")
    page.goto(f"{base}/purchase/qc/otherInboundQc", wait_until="domcontentloaded")
    _search(page, "支持模糊搜索", qc_no)
    page.locator("table tbody tr").filter(has_text=qc_no).first.get_by_role("button", name="编辑", exact=True).click()
    page.get_by_text("其他入库质检编辑", exact=True).wait_for()
    page.locator("table.order-table tbody tr td:nth-child(6) input").fill("1")
    page.locator("table.order-table tbody tr td:nth-child(7) input").fill("0")
    page.get_by_role("button", name="提交结果", exact=True).click()
    _message(page, "你不是当前质检单的质检员")
    _void(page, base, in_id, in_no)
    return f"{qc_no} 分配给其他人后不能提交，入库已作废"


def _missing_qc(page, base):
    in_no, in_id = MISSING
    sql(f"update oms_qc_inspection set del_flag = '1' where source_doc_no = '{in_no}'", db="hexin_oms", commit=True)
    try:
        page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
        _search(page, "请输入入库单号", in_no)
        page.locator("table tbody tr").filter(has_text=in_no).first.locator("input.standard-checkbox").click()
        page.get_by_role("button", name="批量审核", exact=True).click()
        page.locator(".el-message-box").get_by_role("button", name="确定", exact=True).click()
        _message(page, "质检未完成，无法审核")
        if sql(f"select in_status from wms_order_in where id = {in_id}")[0] != "WAIT_REVIEW":
            raise AssertionError("缺质检单仍被审核")
    finally:
        sql(f"update oms_qc_inspection set del_flag = '0' where source_doc_no = '{in_no}'", db="hexin_oms", commit=True)
    _void(page, base, in_id, in_no)
    return f"{in_no} 没有质检单时不能审核"


def _void_leftovers(page, base):
    for in_no, in_id in LEFTOVERS:
        status = sql(f"select in_status from wms_order_in where id = {in_id}")[0]
        if status == "WAIT_REVIEW":
            _void(page, base, in_id, in_no)
    return "多余待审核单已作废"


def _audit_putaway(page, base):
    row = sql(
        "select o.in_no, o.id from wms_order_in o join wms_requisition_document d on d.wms_id = o.id "
        f"where d.application_id = {APP_DUP} and o.is_qc = '0' and o.in_status = 'WAIT_REVIEW' limit 1"
    )
    if not row:
        raise AssertionError("没有待审核的不质检单")
    in_no, in_id = row[0].split("\t")
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    _search(page, "请输入入库单号", in_no)
    page.locator("table tbody tr").filter(has_text=in_no).first.locator("input.standard-checkbox").click()
    page.get_by_role("button", name="批量审核", exact=True).click()
    page.locator(".el-message-box").get_by_role("button", name="确定", exact=True).click()
    _message(page, "操作成功")
    if sql(f"select in_status from wms_order_in where id = {in_id}")[0] != "WAIT_LISTING":
        raise AssertionError("审核后不是待上架")
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    _search(page, "请输入入库单号", in_no)
    page.locator("table tbody tr").filter(has_text=in_no).first.locator("input.standard-checkbox").click()
    page.get_by_role("button", name="一键上架", exact=True).click()
    page.locator(".el-message-box").get_by_role("button", name="确定", exact=True).click()
    _message(page, "操作成功", 20000)
    status = sql(f"select in_status from wms_order_in where id = {in_id}")[0]
    pending = sql(f"select return_pending_qty, returned_qty from wms_requisition_document_line where id = {LINE_REAL}")[0]
    if status != "LISTED" or pending != "0\t1":
        raise AssertionError(f"状态 {status}，退还行 {pending}")
    return f"{in_no} 已上架，已退还 1，退还中 0"


def _row_text(page, base, in_no):
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    _search(page, "请输入入库单号", in_no)
    return page.locator("table tbody tr").filter(has_text=in_no).first.inner_text()
