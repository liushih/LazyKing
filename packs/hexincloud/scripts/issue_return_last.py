"""补整批审核、缺质检单和不是当前质检员。"""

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
WRONG = ("906392673324265535", "LYR906392673248768049G", "QA261106001006")
READY = ("906392504763576417", "LYR906392504671301661G")


def sql(statement, db=None, commit=False):
    cmd = [str(PY), str(QUERY), "--env", "dev", "--sql", statement]
    if db:
        cmd.extend(["--db", db])
    if commit:
        cmd.append("--commit")
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    return [line for line in out.splitlines() if line and "行，影响" not in line]


def last(ctx):
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    results = []

    def step(name, fn):
        try:
            results.append(f"PASS {name}：{fn() or '通过'}")
        except Exception as ex:
            results.append(f"FAIL {name}：{ex}")
        print(results[-1], flush=True)

    step("批量里有质检中则整批不审", lambda: _batch(page))
    step("没有质检单不能审核", lambda: _missing(page, base))
    step("非当前质检员不能提交", lambda: _wrong(page, base))
    report = "\n".join(results)
    if any(item.startswith("FAIL") for item in results):
        raise AssertionError(report)
    return {"last_report": report.replace("\n", " | ")}


def _api(page, body):
    return page.evaluate(
        """async (body) => {
          const res = await fetch('/dev-api/wms/orderIn/batchApprovePurchaseOrderIn', {
            method: 'PUT',
            headers: {
              Authorization: 'Bearer ' + localStorage.getItem('Admin-Token'),
              clientid: 'e5cd7e4891bf95d1d19206ce24a7b32e',
              'Content-Type': 'application/json'
            },
            body: JSON.stringify(body)
          });
          return await res.text();
        }""",
        body,
    )


def _message(page, text):
    page.get_by_text(text, exact=False).last.wait_for(timeout=12000)


def _void(page, base, in_id, in_no):
    page.goto(f"{base}/wms/orderInChild/create?id={in_id}", wait_until="domcontentloaded")
    page.locator("form").get_by_text(in_no, exact=True).first.wait_for()
    page.get_by_role("button", name="作废", exact=True).click()
    box = page.locator(".el-message-box")
    box.wait_for()
    box.get_by_role("button", name="确定", exact=True).click()
    _message(page, "作废成功")


def _batch(page):
    ready_id, _ = READY
    wrong_id = WRONG[0]
    sql(f"update wms_order_in set is_qc = '0' where id = {ready_id}", commit=True)
    try:
        text = _api(page, {"ids": [wrong_id, ready_id], "message": ""})
        if "质检未完成，无法审核" not in text:
            raise AssertionError(text[:300])
        for in_id in (wrong_id, ready_id):
            status = sql(f"select in_status from wms_order_in where id = {in_id}")[0]
            if status != "WAIT_REVIEW":
                raise AssertionError(f"{in_id} 变成 {status}")
    finally:
        sql(f"update wms_order_in set is_qc = '1' where id = {ready_id}", commit=True)
    return "可审的那张也停在待审核"


def _missing(page, base):
    in_id, in_no = READY
    sql(f"update oms_qc_inspection set del_flag = '1' where source_doc_no = '{in_no}'", db="hexin_oms", commit=True)
    try:
        text = _api(page, {"ids": [in_id], "message": ""})
        if "质检未完成，无法审核" not in text:
            raise AssertionError(text[:300])
        if sql(f"select in_status from wms_order_in where id = {in_id}")[0] != "WAIT_REVIEW":
            raise AssertionError("被审核了")
    finally:
        sql(f"update oms_qc_inspection set del_flag = '0' where source_doc_no = '{in_no}'", db="hexin_oms", commit=True)
    _void(page, base, in_id, in_no)
    return in_no


def submit_only(ctx):
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    _wrong_submit(page, base)
    return {"inspector": "blocked"}


def _wrong_submit(page, base):
    in_id, in_no, qc_no = WRONG
    again = page.evaluate(
        """async () => {
          const res = await fetch('/dev-api/oms/otherInboundQc/assign', {
            method: 'PUT',
            headers: {
              Authorization: 'Bearer ' + localStorage.getItem('Admin-Token'),
              clientid: 'e5cd7e4891bf95d1d19206ce24a7b32e',
              'Content-Type': 'application/json'
            },
            body: JSON.stringify({id: '906392673496240204', inspectorId: '618856182'})
          });
          return await res.text();
        }"""
    )
    if "仅「待分配」状态可分配质检员" not in again:
        raise AssertionError(again[:300])
    page.goto(f"{base}/purchase/qc/otherInboundQc", wait_until="domcontentloaded")
    page.get_by_placeholder("支持模糊搜索").fill(qc_no)
    page.keyboard.press("Enter")
    page.locator("table tbody tr").filter(has_text=qc_no).first.get_by_role("button", name="编辑", exact=True).click()
    page.get_by_text("其他入库质检编辑", exact=True).wait_for()
    page.locator("table.order-table tbody tr td:nth-child(6) input").fill("1")
    page.locator("table.order-table tbody tr td:nth-child(7) input").fill("0")
    page.get_by_role("button", name="提交结果", exact=True).click()
    _message(page, "你不是当前质检单的质检员")
    _void(page, base, in_id, in_no)
    return qc_no
