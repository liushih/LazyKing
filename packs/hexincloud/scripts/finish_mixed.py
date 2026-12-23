"""把已经开出的混合质检单做完，并核对详情物流。"""

import subprocess
from pathlib import Path

import sys as _sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))

from _project_paths import ASSETS_DIR, query_script, repo_root, toolkit_python

ROOT = repo_root()
PY = toolkit_python()
QUERY = query_script()
IN_NO = "LYR906437052239904776G"
IN_ID = "906437052239904776"  # filled after query if needed
QC_ID = "906437052508360744"
LINE = "906436406602301485"
TRACKING = "MIX-16651-01"


def sql(statement):
    cmd = [str(PY), str(QUERY), "--env", "dev", "--sql", statement]
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    return [line for line in out.splitlines() if line and "行，影响" not in line]


def stock():
    rows = sql(
        "select warehouse_id, coalesce(sum(qty_pending_putaway),0), coalesce(sum(qty_available),0) "
        "from wms_inventory_summary where sku = 'MT240027-WH1-L' and warehouse_id in (565, 971) "
        "and del_flag = '0' group by warehouse_id order by warehouse_id"
    )
    return {line.split("\t")[0]: line for line in rows}


def finish_mixed(ctx):
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    page.get_by_placeholder("请输入入库单号").fill(IN_NO)
    page.keyboard.press("Enter")
    page.get_by_role("button", name=IN_NO, exact=True).click()
    dialog = page.locator("section.order-in-detail-modal")
    dialog.get_by_text(TRACKING, exact=True).wait_for(timeout=15000)
    if dialog.locator("input").count():
        raise AssertionError("入库详情出现可编辑框")

    before = stock()
    page.goto(f"{base}/purchase/otherInboundQcDetail?id={QC_ID}&mode=edit", wait_until="domcontentloaded")
    page.get_by_text("其他入库质检编辑", exact=True).wait_for()
    page.locator("table.order-table tbody tr td:nth-child(6) input").fill("1")
    page.locator("table.order-table tbody tr td:nth-child(7) input").fill("1")
    page.locator(".qc-inspection-image-upload input[type=file]").first.set_input_files(
        str(ASSETS_DIR / "browser" / "fixtures" / "defect.png")
    )
    page.wait_for_selector(".qc-inspection-image-upload img, .qc-inspection-image-upload .el-upload-list__item", timeout=15000)
    page.get_by_role("button", name="提交结果", exact=True).click()
    page.get_by_text("已提交结果", exact=False).last.wait_for(timeout=15000)
    after_qc = stock()
    if after_qc != before:
        raise AssertionError(f"质检完成改了库存 {before} -> {after_qc}")

    _act(page, base, IN_NO, "批量审核", "是否确认批量审批通过")
    received = stock()
    good = sql(f"select in_status from wms_order_in where in_no = '{IN_NO}'")[0]
    defect = sql(
        "select in_no, in_status from wms_order_in where relation_main_no = "
        f"'{IN_NO}' and in_type2 = 'ISSUE_RETURN_DEFECTIVE_INBOUND'"
    )
    if good != "WAIT_LISTING" or not defect:
        raise AssertionError(f"正品 {good} 疵品 {defect} 库存 {received}")
    defect_no, defect_status = defect[0].split("\t")
    pending = sql(f"select return_pending_qty, returned_qty from wms_requisition_document_line where id = {LINE}")[0]
    if pending != "2\t0":
        raise AssertionError(f"审核后回写了 {pending}")
    if received.get("565") == before.get("565") and received.get("971") == before.get("971"):
        raise AssertionError(f"审核没有增加待上架 {before} -> {received}")

    _act(page, base, IN_NO, "一键上架", "是否确认对选中的入库单执行一键上架")
    mid = sql(f"select return_pending_qty, returned_qty from wms_requisition_document_line where id = {LINE}")[0]
    moved = stock()
    if mid != "2\t0":
        raise AssertionError(f"只上架正品就回写了 {mid}")
    if moved.get("565") == received.get("565"):
        raise AssertionError(f"正品上架没有动库存 {received} -> {moved}")

    _act(page, base, defect_no, "一键上架", "是否确认对选中的入库单执行一键上架")
    final = sql(f"select return_pending_qty, returned_qty from wms_requisition_document_line where id = {LINE}")[0]
    listed = sql(f"select in_status from wms_order_in where in_no = '{defect_no}'")[0]
    if listed != "LISTED" or final != "0\t2":
        raise AssertionError(f"疵品 {listed} 退还 {final} 库存 {stock()}")
    return {"mixed": f"正品先上架不回写；齐套后已退还 2。{stock()}"}


def _act(page, base, in_no, button, confirm):
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    page.get_by_placeholder("请输入入库单号").fill(in_no)
    page.keyboard.press("Enter")
    page.locator("table tbody tr").filter(has_text=in_no).first.locator("input.standard-checkbox").click()
    page.get_by_role("button", name=button, exact=True).click()
    page.locator(".el-message-box").get_by_text(confirm, exact=False).wait_for()
    page.locator(".el-message-box").get_by_role("button", name="确定", exact=True).click()
    page.get_by_text("操作成功", exact=False).last.wait_for(timeout=20000)
