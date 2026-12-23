"""T-16651 剩余回归：缺疵品仓、同一 SKU、数量 0、质检中、作废、不质检、质检校验。"""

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
APP_QC_MARK = "906187024053297215"
APP_QC_RULE = "906188752647610382"
APP_INSPECTOR = "906176713141248008"
APP_MISSING_QC = "906176713128665145"
GOOD_IN = "LYR906383875368972381G"
GOOD_ID = "906383875490607119"
DEFECT_IN = "LYR906383875368972381D"
DEFECT_ID = "906386596029427734"
CLONE_DOC = "906390611330652011"
CLONE_LINE = "906390611330652012"
TRACKING = "AUTOTEST-LY-001"


def sql(statement, db=None, commit=False):
    cmd = [str(PY), str(QUERY), "--env", "dev", "--sql", statement]
    if db:
        cmd.extend(["--db", db])
    if commit:
        cmd.append("--commit")
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    lines = [line for line in out.splitlines() if line and not line.startswith("0 行") and "行，影响" not in line]
    return lines


def run_all(ctx):
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    results = []

    def step(name, fn):
        try:
            detail = fn() or "通过"
            results.append(f"PASS {name}：{detail}")
            print(results[-1], flush=True)
        except Exception as ex:
            results.append(f"FAIL {name}：{ex}")
            print(results[-1], flush=True)

    step("自动上架日志", lambda: _oper_log(page, base))
    step("已上架不能作废", lambda: _reject_void(page, base, GOOD_ID, GOOD_IN))
    step("待上架不能作废", lambda: _reject_void(page, base, DEFECT_ID, DEFECT_IN))
    step("原仓未配置关联疵品仓", lambda: _missing_defect_warehouse(page, base))
    step("关联疵品仓未启用", lambda: _disabled_defect_warehouse(page, base))
    step("同一SKU分开退还且数量0不落库", lambda: _dup_and_zero(page, base))
    step("质检中展示、整批不审、质检中不能上架、作废释放", lambda: _qc_mark_batch_void(page, base))
    step("质检提交校验和已完成质检不因作废改变", lambda: _qc_rules_then_void(page, base))
    step("非当前质检员不能提交", lambda: _wrong_inspector(page, base))
    step("要质检但没有质检单不能审核", lambda: _missing_qc_blocks_audit(page, base))
    step("不质检审核后上架回写", lambda: _audit_and_putaway_no_qc(page, base))
    failed = [item for item in results if item.startswith("FAIL")]
    report = "\n".join(results)
    if failed:
        raise AssertionError(report)
    return {"remaining_report": report.replace("\n", " | ")}


def _dialog(page):
    dialog = page.locator("section.standard-modal").last
    dialog.wait_for(timeout=15000)
    return dialog


def _open_return(page, base, app_id):
    page.goto(f"{base}/requisitionChild/detail?id={app_id}", wait_until="domcontentloaded")
    page.get_by_role("button", name="申请退还", exact=True).click()
    return _dialog(page)


def _message(page, text, timeout=8000):
    page.get_by_text(text, exact=False).last.wait_for(timeout=timeout)


def _confirm_box(page):
    page.get_by_role("button", name="确定", exact=True).last.click()


def _oper_log(page, base):
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    page.get_by_placeholder("请输入入库单号").fill(GOOD_IN)
    page.keyboard.press("Enter")
    row = page.locator("table tbody tr").filter(has_text=GOOD_IN)
    row.wait_for()
    row.get_by_role("button", name="日志", exact=True).click()
    _message(page, "无上架信息，系统自动完成入库", 12000)
    return "日志有「无上架信息，系统自动完成入库」"


def _reject_void(page, base, in_id, in_no):
    page.goto(f"{base}/wms/orderInChild/create?id={in_id}", wait_until="domcontentloaded")
    page.get_by_role("button", name="作废", exact=True).wait_for()
    page.get_by_role("button", name="作废", exact=True).click()
    page.get_by_text("确认作废当前入库单吗", exact=False).wait_for()
    _confirm_box(page)
    _message(page, "状态不等于待审核")
    status = sql(f"select in_status from wms_order_in where id = {in_id}")[0]
    if status != _expect_status(in_no):
        raise AssertionError(f"{in_no} 状态变成了 {status}")
    return f"{in_no} 仍是 {status}"


def _expect_status(in_no):
    return "LISTED" if in_no.endswith("G") else "WAIT_LISTING"


def _missing_defect_warehouse(page, base):
    sql("update md_warehouse set associated_defect_inside_storage_id = null where warehouse_id = 565", db="hexin_masterdata", commit=True)
    try:
        dialog = _open_return(page, base, APP_MISSING_QC)
        dialog.locator(".el-input__inner").last.fill("1")
        page.get_by_role("button", name="确认申请退还", exact=True).click()
        _message(page, "原仓未配置关联疵品仓")
    finally:
        sql("update md_warehouse set associated_defect_inside_storage_id = 971 where warehouse_id = 565", db="hexin_masterdata", commit=True)
    return "确认被拦住，疵品仓关联已恢复"


def _disabled_defect_warehouse(page, base):
    sql("update md_warehouse set status = 'Disable' where warehouse_id = 971", db="hexin_masterdata", commit=True)
    try:
        dialog = _open_return(page, base, APP_INSPECTOR)
        dialog.locator(".el-input__inner").last.fill("1")
        page.get_by_role("button", name="确认申请退还", exact=True).click()
        _message(page, "关联疵品仓未启用")
    finally:
        sql("update md_warehouse set status = 'Enable' where warehouse_id = 971", db="hexin_masterdata", commit=True)
    return "确认被拦住，疵品仓已重新启用"


def _dup_and_zero(page, base):
    _insert_clone()
    try:
        dialog = _open_return(page, base, APP_DUP)
        inputs = dialog.locator("table.detail-table tbody tr input")
        if inputs.count() < 2:
            raise AssertionError("退还弹窗没有两行出库")
        inputs.nth(0).fill("1")
        inputs.nth(1).fill("1")
        page.get_by_role("button", name="确认申请退还", exact=True).click()
        if "同一SKU请分开退还" not in dialog.inner_text():
            raise AssertionError("两行同一 SKU 未提示分开退还")
        dialog.get_by_text("不需要", exact=True).click()
        _fill_logistics(page, dialog)
        inputs.nth(0).fill("1")
        inputs.nth(1).fill("0")
        page.get_by_role("button", name="确认申请退还", exact=True).click()
        _message(page, "操作成功")
        clone_pending = sql(f"select coalesce(return_pending_qty, 0) from wms_requisition_document_line where id = {CLONE_LINE}")
        if clone_pending and clone_pending[0] != "0":
            raise AssertionError(f"数量 0 的行占用了退还中：{clone_pending}")
        rows = sql(
            "select l.quantity, l.outbound_line_id, o.tracking_no, o.is_qc "
            "from wms_requisition_document_line l "
            "join wms_requisition_document d on d.id = l.document_id and d.kind = 'RETURN' "
            "join wms_order_in o on o.id = d.wms_id "
            f"where d.application_id = {APP_DUP} and d.status = 'RETURNING'"
        )
        if len(rows) != 1:
            raise AssertionError(f"退还明细应为 1 行，实际 {rows}")
        qty, outbound, tracking, is_qc = rows[0].split("\t")
        if qty != "1" or outbound != LINE_REAL or tracking != TRACKING or is_qc != "0":
            raise AssertionError(f"数量 0 或物流未按预期落库：{rows[0]}")
        real_pending = sql(f"select return_pending_qty from wms_requisition_document_line where id = {LINE_REAL}")[0]
        if real_pending != "1":
            raise AssertionError(f"有数量的行退还中应是 1，实际 {real_pending}")
        return rows[0]
    finally:
        sql(f"delete from wms_requisition_document_line where id = {CLONE_LINE}", commit=True)
        sql(f"delete from wms_requisition_document where id = {CLONE_DOC}", commit=True)


def _insert_clone():
    sql(
        "insert into wms_requisition_document (id, application_id, kind, document_no, status, applicant_id, del_flag) "
        f"select {CLONE_DOC}, application_id, kind, 'LYC-AUTOTEST-DUP', status, applicant_id, '0' "
        f"from wms_requisition_document where document_no = '{OUT_REAL}'",
        commit=True,
    )
    sql(
        "insert into wms_requisition_document_line (id, document_id, application_line_id, sku_id, quantity, issued_qty, returned_qty, return_pending_qty, consumed_qty, del_flag) "
        f"select {CLONE_LINE}, {CLONE_DOC}, application_line_id, sku_id, 1, 1, 0, 0, 0, '0' "
        f"from wms_requisition_document_line where id = {LINE_REAL}",
        commit=True,
    )


def _fill_logistics(page, dialog):
    field = dialog.locator(".modal-field, .filter-field, .business-field").filter(has_text="物流方式").first
    field.locator(".el-select, .el-select__wrapper").first.click()
    option = page.locator(".el-select-dropdown__item:visible").first
    option.wait_for(timeout=8000)
    option.click()
    dialog.locator(".modal-field, .business-field").filter(has_text="物流单号").locator("input").fill(TRACKING)


def _create_return(page, base, app_id, need_qc):
    dialog = _open_return(page, base, app_id)
    dialog.get_by_text("需要" if need_qc else "不需要", exact=True).click()
    dialog.locator(".el-input__inner").last.fill("1")
    page.get_by_role("button", name="确认申请退还", exact=True).click()
    _message(page, "操作成功")
    rows = sql(
        "select o.in_no, o.id, o.is_qc from wms_order_in o "
        "join wms_requisition_document d on d.wms_id = o.id "
        f"where d.application_id = {app_id} and d.kind = 'RETURN' and d.status = 'RETURNING' "
        "order by o.id desc limit 1"
    )
    if not rows:
        raise AssertionError("没有生成退还入库单")
    in_no, in_id, is_qc = rows[0].split("\t")
    return in_no, in_id, is_qc


def _qc_mark_batch_void(page, base):
    in_no, in_id, is_qc = _create_return(page, base, APP_QC_MARK, True)
    if is_qc != "1":
        raise AssertionError(f"需要质检的 is_qc 不是 1：{is_qc}")
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    _search_in(page, in_no)
    row = page.locator("table tbody tr").filter(has_text=in_no)
    text = row.inner_text()
    if "(质检中)" not in text or "待审核" not in text:
        raise AssertionError(f"列表未显示待审核(质检中)：{text[:180]}")
    row.locator("input.standard-checkbox").click()
    page.locator("button", has_text="一键上架").hover()
    _message(page, "所选入库单须全部为待上架状态")
    existing = sql(
        "select o.in_no, o.id, o.is_qc from wms_order_in o "
        "join wms_requisition_document d on d.wms_id = o.id "
        f"where d.application_id = {APP_DUP} and o.is_qc = '0' and o.in_status = 'WAIT_REVIEW' "
        "order by o.id desc limit 1"
    )
    if not existing:
        raise AssertionError("没有待审核的不质检入库单可做整批审核")
    no_qc_no, no_qc_id, no_qc_flag = existing[0].split("\t")
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    _search_in(page, in_no)
    page.locator("table tbody tr").filter(has_text=in_no).locator("input.standard-checkbox").click()
    _search_in(page, no_qc_no)
    no_qc_row = page.locator("table tbody tr").filter(has_text=no_qc_no)
    if "(质检中)" in no_qc_row.inner_text():
        raise AssertionError("不质检的入库单也显示了质检中")
    no_qc_row.locator("input.standard-checkbox").click()
    page.get_by_role("button", name="批量审核", exact=True).click()
    page.get_by_text("是否确认批量审批通过", exact=False).wait_for()
    _confirm_box(page)
    _message(page, "质检未完成，无法审核")
    for current in (in_id, no_qc_id):
        status = sql(f"select in_status from wms_order_in where id = {current}")[0]
        if status != "WAIT_REVIEW":
            raise AssertionError(f"{current} 被整批改成了 {status}")
    _void_wait_review(page, base, in_id)
    qc = sql(
        f"select status from oms_qc_inspection where source_doc_no = '{in_no}'",
        db="hexin_oms",
    )[0]
    if qc != "cancelled":
        raise AssertionError(f"未完成质检单应已取消，实际 {qc}")
    shown = _status_text(page, base, in_no)
    if "已取消" not in shown or "已作废" in shown:
        raise AssertionError(f"作废后展示不是已取消：{shown}")
    pending = sql(
        "select return_pending_qty from wms_requisition_document_line l "
        "join wms_requisition_document d on d.id = l.document_id "
        f"where d.application_id = {APP_QC_MARK} and d.kind = 'OUTBOUND'"
    )[0]
    if pending != "0":
        raise AssertionError(f"作废后出库行退还中应释放，实际 {pending}")
    return f"{in_no} 已取消，质检 {qc}；不质检单 {no_qc_no} 仍待审核"


def _qc_rules_then_void(page, base):
    in_no, in_id, _ = _create_return(page, base, APP_QC_RULE, True)
    qc_no = sql(f"select qc_order_no from oms_qc_inspection where source_doc_no = '{in_no}'", db="hexin_oms")[0]
    _assign(page, base, qc_no, "程序猿")
    _assign_expect(page, base, qc_no, "仅「待分配」状态可分配质检员")
    _open_qc_edit(page, base, qc_no)
    page.locator("table.order-table tbody tr td:nth-child(6) input").fill("0")
    page.locator("table.order-table tbody tr td:nth-child(7) input").fill("0")
    page.get_by_role("button", name="提交结果", exact=True).click()
    _message(page, "合格数与疵品数之和须等于需质检数")
    page.locator("table.order-table tbody tr td:nth-child(7) input").fill("1")
    page.get_by_role("button", name="提交结果", exact=True).click()
    _message(page, "请上传疵品图片")
    page.locator("table.order-table tbody tr td:nth-child(6) input").fill("1")
    page.locator("table.order-table tbody tr td:nth-child(7) input").fill("0")
    page.get_by_role("button", name="提交结果", exact=True).click()
    _message(page, "操作成功")
    _void_wait_review(page, base, in_id)
    qc_status = sql(f"select status from oms_qc_inspection where qc_order_no = '{qc_no}'", db="hexin_oms")[0]
    if qc_status != "completed":
        raise AssertionError(f"已完成质检单被改成了 {qc_status}")
    return f"{qc_no} 完成后再作废入库，质检仍是 completed"


def _wrong_inspector(page, base):
    in_no, in_id, _ = _create_return(page, base, APP_INSPECTOR, True)
    qc_no = sql(f"select qc_order_no from oms_qc_inspection where source_doc_no = '{in_no}'", db="hexin_oms")[0]
    _assign(page, base, qc_no, "测试")
    _open_qc_edit(page, base, qc_no)
    page.locator("table.order-table tbody tr td:nth-child(6) input").fill("1")
    page.locator("table.order-table tbody tr td:nth-child(7) input").fill("0")
    page.get_by_role("button", name="提交结果", exact=True).click()
    _message(page, "你不是当前质检单的质检员")
    _void_wait_review(page, base, in_id)
    return f"{qc_no} 分配给测试后，当前账号不能提交"


def _missing_qc_blocks_audit(page, base):
    in_no, in_id, _ = _create_return(page, base, APP_MISSING_QC, True)
    sql(f"update oms_qc_inspection set del_flag = '1' where source_doc_no = '{in_no}'", db="hexin_oms", commit=True)
    try:
        _audit_one(page, base, in_no, "质检未完成，无法审核")
        status = sql(f"select in_status from wms_order_in where id = {in_id}")[0]
        if status != "WAIT_REVIEW":
            raise AssertionError(f"缺质检单仍被审成 {status}")
    finally:
        sql(f"update oms_qc_inspection set del_flag = '0' where source_doc_no = '{in_no}'", db="hexin_oms", commit=True)
    _void_wait_review(page, base, in_id)
    return f"{in_no} 去掉质检单后不能审核，随后已作废释放"


def _audit_and_putaway_no_qc(page, base):
    rows = sql(
        "select o.in_no, o.id from wms_order_in o "
        "join wms_requisition_document d on d.wms_id = o.id "
        f"where d.application_id = {APP_DUP} and o.is_qc = '0' and o.in_status = 'WAIT_REVIEW'"
    )
    if not rows:
        raise AssertionError("没有待审核的不质检入库单")
    in_no, in_id = rows[0].split("\t")
    _audit_one(page, base, in_no, "操作成功")
    status = sql(f"select in_status from wms_order_in where id = {in_id}")[0]
    if status != "WAIT_LISTING":
        raise AssertionError(f"不质检审核后应待上架，实际 {status}")
    _putaway(page, base, in_no)
    status = sql(f"select in_status from wms_order_in where id = {in_id}")[0]
    pending = sql(f"select return_pending_qty, returned_qty from wms_requisition_document_line where id = {LINE_REAL}")[0]
    if status != "LISTED":
        raise AssertionError(f"上架后状态 {status}，退还行 {pending}")
    return f"{in_no} 已上架，出库行 {pending}"


def _search_in(page, in_no):
    page.get_by_placeholder("请输入入库单号").fill(in_no)
    page.keyboard.press("Enter")
    page.locator("table tbody tr").filter(has_text=in_no).wait_for()


def _status_text(page, base, in_no):
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    _search_in(page, in_no)
    return page.locator("table tbody tr").filter(has_text=in_no).inner_text()


def _void_wait_review(page, base, in_id):
    page.goto(f"{base}/wms/orderInChild/create?id={in_id}", wait_until="domcontentloaded")
    page.get_by_role("button", name="作废", exact=True).click()
    page.get_by_text("确认作废当前入库单吗", exact=False).wait_for()
    _confirm_box(page)
    _message(page, "作废成功")


def _assign(page, base, qc_no, inspector):
    _open_qc_row(page, base, qc_no)
    page.locator("table tbody tr").filter(has_text=qc_no).get_by_role("button", name="更多").click()
    page.get_by_role("button", name="分配", exact=True).click()
    page.get_by_text("分配质检员", exact=True).wait_for()
    page.locator(".el-dialog .el-select__wrapper").click()
    page.get_by_role("option", name=inspector, exact=True).click()
    page.get_by_role("button", name="确定", exact=True).last.click()
    _message(page, "分配成功")


def _assign_expect(page, base, qc_no, text):
    _open_qc_row(page, base, qc_no)
    page.locator("table tbody tr").filter(has_text=qc_no).get_by_role("button", name="更多").click()
    page.get_by_role("button", name="分配", exact=True).click()
    _message(page, text)


def _open_qc_row(page, base, qc_no):
    page.goto(f"{base}/purchase/qc/otherInboundQc", wait_until="domcontentloaded")
    page.get_by_placeholder("支持模糊搜索").fill(qc_no)
    page.keyboard.press("Enter")
    page.locator("table tbody tr").filter(has_text=qc_no).wait_for()


def _open_qc_edit(page, base, qc_no):
    _open_qc_row(page, base, qc_no)
    page.locator("table tbody tr").filter(has_text=qc_no).get_by_role("button", name="编辑", exact=True).click()
    page.get_by_text("其他入库质检编辑", exact=True).wait_for()


def _audit_one(page, base, in_no, expect):
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    _search_in(page, in_no)
    page.locator("table tbody tr").filter(has_text=in_no).locator("input.standard-checkbox").click()
    page.get_by_role("button", name="批量审核", exact=True).click()
    page.get_by_text("是否确认批量审批通过", exact=False).wait_for()
    _confirm_box(page)
    _message(page, expect)


def _putaway(page, base, in_no):
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    _search_in(page, in_no)
    page.locator("table tbody tr").filter(has_text=in_no).locator("input.standard-checkbox").click()
    page.get_by_role("button", name="一键上架", exact=True).click()
    page.get_by_text("是否确认对选中的入库单执行一键上架", exact=False).wait_for()
    _confirm_box(page)
    _message(page, "操作成功", 15000)
