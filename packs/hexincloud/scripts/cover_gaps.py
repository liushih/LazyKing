"""补测：混合质检上架、库存、物流、作废后再退、旧单。"""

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
APP = "906436156491759691"
SKU = "MT240027-WH1-L"
TRACKING = "MIX-16651-01"
REAPPLY_APP = "906176515417563221"
OLD_APP = "906190096422920233"
OLD_LINE = "906190472253530184"


def sql(statement, db=None):
    cmd = [str(PY), str(QUERY), "--env", "dev", "--sql", statement]
    if db:
        cmd.extend(["--db", db])
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    return [line for line in out.splitlines() if line and "行，影响" not in line]


def cover(ctx):
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    results = []

    def step(name, fn):
        try:
            results.append(f"PASS {name}：{fn() or '通过'}")
        except Exception as ex:
            results.append(f"FAIL {name}：{ex}")
        print(results[-1], flush=True)

    mixed = {}
    step("物流只出启用项并开出混合质检退还", lambda: mixed.update(open_mixed(page, base)) or mixed["in_no"])
    if mixed.get("in_no"):
        step("入库详情物流只读", lambda: detail_tracking(page, base, mixed["in_no"]))
        step("质检完成前库存不变", lambda: qc_then_stock(page, base, mixed))
        step("只上架正品不回写，再上架疵品才回写", lambda: putaway_kit(page, base, mixed))
    step("作废后再申请退还", lambda: void_then_again(page, base))
    step("旧单不带是否质检仍可审核上架回写", lambda: old_path(page, base))
    report = "\n".join(results)
    if any(item.startswith("FAIL") for item in results):
        raise AssertionError(report)
    return {"cover": report.replace("\n", " | ")}


def _message(page, text):
    page.get_by_text(text, exact=False).last.wait_for(timeout=15000)


def _api(page, method, path, body):
    return page.evaluate(
        """async ({method, path, body}) => {
          const res = await fetch('/dev-api' + path, {
            method,
            headers: {
              Authorization: 'Bearer ' + localStorage.getItem('Admin-Token'),
              clientid: 'e5cd7e4891bf95d1d19206ce24a7b32e',
              'Content-Type': 'application/json'
            },
            body: body == null ? undefined : JSON.stringify(body)
          });
          return await res.text();
        }""",
        {"method": method, "path": path, "body": body},
    )


def stock():
    rows = sql(
        "select warehouse_id, coalesce(sum(qty_pending_putaway),0), coalesce(sum(qty_available),0) "
        "from wms_inventory_summary where sku = 'MT240027-WH1-L' and warehouse_id in (565, 971) "
        "and del_flag = '0' group by warehouse_id order by warehouse_id"
    )
    return {line.split("\t")[0]: line for line in rows}


def open_mixed(page, base):
    page.goto(f"{base}/requisitionChild/detail?id={APP}", wait_until="domcontentloaded")
    page.get_by_role("button", name="申请退还", exact=True).click()
    dialog = page.locator("section.standard-modal").last
    dialog.wait_for()
    dialog.locator(".filter-field").filter(has_text="物流方式").locator(".el-select__wrapper").click()
    page.locator(".el-select-dropdown__item:visible").first.wait_for()
    names = page.locator(".el-select-dropdown__item:visible").all_inner_texts()
    for blocked in ("客户指定货代-快递", "测试2"):
        if any(blocked in name for name in names):
            raise AssertionError(f"下拉出现未启用物流：{blocked}")
    page.locator(".el-select-dropdown__item:visible").first.click()
    dialog.locator(".filter-field").filter(has_text="物流单号").locator("input").fill(TRACKING)
    dialog.locator("table.detail-table tbody input").last.fill("2")
    page.get_by_role("button", name="确认申请退还", exact=True).click()
    _message(page, "操作成功")
    row = sql(
        "select o.id, o.in_no from wms_order_in o join wms_requisition_document d on d.wms_id = o.id "
        f"where d.application_id = {APP} and d.kind = 'RETURN' and d.status = 'RETURNING'"
    )
    if not row:
        raise AssertionError("没有开出退还入库单")
    in_id, in_no = row[0].split("\t")
    qc = sql(
        f"select id, qc_order_no from oms_qc_inspection where source_doc_no = '{in_no}'",
        db="hexin_oms",
    )
    if not qc:
        raise AssertionError("没有开出质检单")
    qc_id, qc_no = qc[0].split("\t")
    prices = sql(f"select coalesce(product_price::text,'') from wms_order_in_detail where in_id = {in_id}")
    if any(item.strip() for item in prices):
        raise AssertionError(f"入库明细写了单价：{prices}")
    return {"in_id": in_id, "in_no": in_no, "qc_id": qc_id, "qc_no": qc_no, "before": stock()}


def detail_tracking(page, base, in_no):
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    page.get_by_placeholder("请输入入库单号").fill(in_no)
    page.keyboard.press("Enter")
    page.get_by_role("button", name=in_no, exact=True).click()
    dialog = page.locator("section.order-in-detail-modal")
    dialog.get_by_text("物流单号", exact=True).wait_for()
    body = dialog.inner_text()
    if TRACKING not in body:
        raise AssertionError("详情没有物流单号")
    if dialog.locator("input").count():
        raise AssertionError("详情里出现了可编辑输入框")
    return TRACKING


def qc_then_stock(page, base, mixed):
    before = mixed["before"]
    assigned = _api(page, "PUT", "/oms/otherInboundQc/assign", {"id": mixed["qc_id"], "inspectorId": "1"})
    if '"code":200' not in assigned:
        raise AssertionError(assigned[:240])
    page.goto(f"{base}/purchase/otherInboundQcDetail?id={mixed['qc_id']}&mode=edit", wait_until="domcontentloaded")
    page.get_by_text("其他入库质检编辑", exact=True).wait_for()
    page.locator("table.order-table tbody tr td:nth-child(6) input").fill("1")
    page.locator("table.order-table tbody tr td:nth-child(7) input").fill("1")
    img = Path(ctx_project(page)) 
    page.locator(".qc-inspection-image-upload input[type=file]").first.set_input_files(
        str(ASSETS_DIR / "browser" / "fixtures" / "defect.png")
    )
    page.wait_for_selector(".qc-inspection-image-upload img, .qc-inspection-image-upload .el-upload-list__item", timeout=15000)
    page.get_by_role("button", name="提交结果", exact=True).click()
    _message(page, "已提交结果")
    after = stock()
    if after != before:
        raise AssertionError(f"质检完成改了库存 before={before} after={after}")
    mixed["after_qc"] = after
    return "库存未变"


def ctx_project(page):
    return page


def putaway_kit(page, base, mixed):
    _audit(page, base, mixed["in_no"])
    received = stock()
    good = sql(f"select in_status from wms_order_in where id = {mixed['in_id']}")[0]
    defect = sql(
        "select id, in_no, in_status from wms_order_in where relation_main_no = "
        f"'{mixed['in_no']}' and in_type2 = 'ISSUE_RETURN_DEFECTIVE_INBOUND'"
    )
    if good != "WAIT_LISTING" or not defect:
        raise AssertionError(f"正品 {good}，疵品 {defect}")
    defect_id, defect_no, defect_status = defect[0].split("\t")
    if defect_status != "WAIT_LISTING":
        raise AssertionError(defect_status)
    pending = sql(
        "select return_pending_qty, returned_qty from wms_requisition_document_line "
        "where id = 906436406602301485"
    )[0]
    if pending != "2\t0":
        raise AssertionError(f"审核后不应回写，实际 {pending}")
    _putaway(page, base, mixed["in_no"])
    after_good = stock()
    pending = sql(
        "select return_pending_qty, returned_qty from wms_requisition_document_line "
        "where id = 906436406602301485"
    )[0]
    if pending != "2\t0":
        raise AssertionError(f"只上架正品就回写了：{pending}")
    if after_good.get("565") == received.get("565"):
        raise AssertionError(f"正品仓库存没有变化 {received} -> {after_good}")
    _putaway(page, base, defect_no)
    final_pending = sql(
        "select return_pending_qty, returned_qty from wms_requisition_document_line "
        "where id = 906436406602301485"
    )[0]
    final_status = sql(
        f"select in_status from wms_order_in where in_no = '{defect_no}'"
    )[0]
    if final_status != "LISTED" or final_pending != "0\t2":
        raise AssertionError(f"疵品 {final_status}，退还行 {final_pending}，库存 {stock()}")
    return f"正品上架后仍退还中 2；两张都上架后已退还 2。库存 {stock()}"


def _audit(page, base, in_no):
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    page.get_by_placeholder("请输入入库单号").fill(in_no)
    page.keyboard.press("Enter")
    page.locator("table tbody tr").filter(has_text=in_no).first.locator("input.standard-checkbox").click()
    page.get_by_role("button", name="批量审核", exact=True).click()
    page.locator(".el-message-box").get_by_role("button", name="确定", exact=True).click()
    _message(page, "操作成功")


def _putaway(page, base, in_no):
    page.goto(f"{base}/wms/inbound/orderIn", wait_until="domcontentloaded")
    page.get_by_placeholder("请输入入库单号").fill(in_no)
    page.keyboard.press("Enter")
    page.locator("table tbody tr").filter(has_text=in_no).first.locator("input.standard-checkbox").click()
    page.get_by_role("button", name="一键上架", exact=True).click()
    page.locator(".el-message-box").get_by_role("button", name="确定", exact=True).click()
    _message(page, "操作成功")


def _return_one(page, base, app_id):
    page.goto(f"{base}/requisitionChild/detail?id={app_id}", wait_until="domcontentloaded")
    page.get_by_role("button", name="申请退还", exact=True).click()
    dialog = page.locator("section.standard-modal").last
    dialog.wait_for()
    dialog.get_by_text("需要", exact=True).click()
    dialog.locator("table.detail-table tbody input").last.fill("1")
    page.get_by_role("button", name="确认申请退还", exact=True).click()
    _message(page, "操作成功")


def _void(page, base, in_id, in_no):
    page.goto(f"{base}/wms/orderInChild/create?id={in_id}", wait_until="domcontentloaded")
    page.locator("form").get_by_text(in_no, exact=True).first.wait_for()
    page.get_by_role("button", name="作废", exact=True).click()
    box = page.locator(".el-message-box")
    box.wait_for()
    box.get_by_role("button", name="确定", exact=True).click()
    _message(page, "作废成功")


def void_then_again(page, base):
    _return_one(page, base, REAPPLY_APP)
    row = sql(
        "select o.id, o.in_no from wms_order_in o join wms_requisition_document d on d.wms_id = o.id "
        f"where d.application_id = {REAPPLY_APP} and d.status = 'RETURNING' order by o.id desc limit 1"
    )[0]
    in_id, in_no = row.split("\t")
    _void(page, base, in_id, in_no)
    pending = sql(
        "select return_pending_qty from wms_requisition_document_line where id = 906176526448582667"
    )[0]
    if pending != "0":
        raise AssertionError(f"作废未释放退还中：{pending}")
    _return_one(page, base, REAPPLY_APP)
    again = sql(
        "select count(*) from wms_requisition_document where application_id = "
        f"{REAPPLY_APP} and kind = 'RETURN' and status = 'RETURNING'"
    )[0]
    if again != "1":
        raise AssertionError(f"作废后没有重新开出退还单：{again}")
    return "释放后可以再申请"


def old_path(page, base):
    text = _api(
        page,
        "POST",
        f"/wms/requisition/{OLD_APP}/returns",
        {
            "requestKey": "old-16651",
            "details": [{"outboundLineId": OLD_LINE, "goodQty": 1, "defectQty": 0}],
        },
    )
    if '"code":200' not in text:
        raise AssertionError(text[:300])
    row = sql(
        "select o.in_no, coalesce(o.is_qc,''), o.in_status from wms_order_in o "
        "join wms_requisition_document d on d.wms_id = o.id "
        f"where d.application_id = {OLD_APP} and d.kind = 'RETURN' and d.status = 'RETURNING' "
        "order by o.id desc limit 1"
    )
    if not row:
        raise AssertionError("旧口径没有开出入库单")
    in_no, is_qc, status = row[0].split("\t")
    if is_qc or status != "WAIT_REVIEW":
        raise AssertionError(row[0])
    _audit(page, base, in_no)
    listed = sql(f"select in_status from wms_order_in where in_no = '{in_no}'")[0]
    if listed != "WAIT_LISTING":
        raise AssertionError(f"旧单审核后是 {listed}")
    _putaway(page, base, in_no)
    pending = sql(
        f"select return_pending_qty, returned_qty from wms_requisition_document_line where id = {OLD_LINE}"
    )[0]
    final = sql(f"select in_status from wms_order_in where in_no = '{in_no}'")[0]
    if final != "LISTED" or pending != "0\t2":
        raise AssertionError(f"{in_no} {final} 退还行 {pending}")
    return f"{in_no} is_qc 为空，上架后已退还累计为 2"
