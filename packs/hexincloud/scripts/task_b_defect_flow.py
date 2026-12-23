"""T2：加工入库质检有疵品时直接生成疵品进出确认（任务 B）。

页面动作全部走真实 UI；本模块只负责「等落库、读单号、断言数据库、打开详情」。
"""

from __future__ import annotations

import json
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hexin_client import HexinClient  # noqa: E402
from probe_step import PROBE_PNG, fetch_all  # noqa: E402

POLL_SECONDS = 60
WAREHOUSE_ID = 565
FACTORY_ID = 20
TYPE_ID = 908297096560525375
USER_ID = 1
PREP_SKU = "MT200277-BE1-5XL"


def _check(res, stage):
    if not res.ok:
        raise AssertionError(f"[{stage}] {res.msg or res.code}")
    return res.data


def prepare_sent_outbound(ctx) -> dict:
    """没有可用已出库单时，按加工链路造一张：计划 → 审核 → 转出库 → 拣货 → 包货 → 发货 → 回货。

    仅造前置数据；加工入库之后全部走 UI。
    """
    if ctx.vars.get("out_no"):
        return {}

    sku = str(ctx.vars.get("prep_sku") or PREP_SKU)
    qty = int(ctx.vars.get("prep_qty") or 3)
    c = HexinClient()
    c.login()

    fixture = Path(__file__).with_name("processing_fixture.json")
    oss_id = int(json.loads(fixture.read_text(encoding="utf-8"))["ossId"])
    plan_id = int(_check(c.post("/wms/processingPlan/submit", {
        "mode": "OUTSOURCE", "warehouseId": WAREHOUSE_ID, "factoryId": FACTORY_ID,
        "typeIds": [TYPE_ID], "salesmanId": USER_ID, "customizerId": USER_ID,
        "qcBeforeRequired": "N", "qcAfterRequired": "Y",
        "qcAfterMethod": "full_inspection", "qcAfterRemark": "T2 任务 B 后检疵品",
        "lines": [{"sku": sku, "planQty": qty}],
        "files": [{"ossId": oss_id}],
    }), "提交计划"))
    approved = _check(c.post("/wms/processingPlan/approve", {"ids": [plan_id]}), "审核计划")
    failures = approved.get("failures") if isinstance(approved, dict) else None
    if failures:
        raise AssertionError(f"[审核计划] {failures[0].get('reason')}")
    transfer = _check(c.post("/wms/processingPlan/transfer", {
        "planId": plan_id, "requestNo": str(uuid.uuid4()), "factoryId": FACTORY_ID,
        "customizerId": USER_ID, "lines": [{"sku": sku, "qty": qty}],
    }), "转出库")
    out_id, out_no = int(transfer["outboundId"]), transfer["outboundNo"]

    rows = (c.get("/wms/pickList/list", {"pageNum": 1, "pageSize": 5,
                                         "outboundOrderNo": out_no}).raw or {}).get("rows") or []
    if not rows:
        raise AssertionError(f"[拣货] 出库单 {out_no} 没有拣货单")
    pick_no = rows[0]["pickingOrderNo"]
    _check(c.post("/wms/pickList/assignPicker",
                  {"pickingOrderNos": [pick_no], "pickerUserId": USER_ID}), "分配拣货")
    _check(c.post("/wms/pickList/confirmQcA4",
                  {"pickingOrderNos": [pick_no], "printMethod": "piece_picking"}), "A4 确认")
    tasks = _check(c.get("/wms/pickList/listPickTasks", {"pickingOrderNo": pick_no}), "拣货任务")
    _check(c.post("/wms/pickList/savePick", {
        "pickingOrderNo": pick_no, "requestId": str(uuid.uuid4()),
        "lines": [{"detailId": int(t["detailId"]), "thisPickQty": t["remainQty"]} for t in tasks],
    }), "实拣")

    for path, payload in (
        ("/wms/processingOutbound/openPacking",
         {"ids": [out_id], "packerId": USER_ID, "packingMode": "ORDER"}),
        ("/wms/processingOutbound/completePacking", [out_id]),
        ("/wms/processingOutbound/toWaitSend", [out_id]),
    ):
        _check(c.post(path, payload), path.rsplit("/", 1)[-1])

    delivery = fetch_all(
        "hexin_wms",
        "select d.id from wms_delivery_order d "
        "join wms_processing_outbound_ext e on e.delivery_no=d.delivery_no and e.del_flag='0' "
        "where e.out_id=%s and d.del_flag='0' order by d.id desc limit 1",
        (out_id,),
    )
    if not delivery:
        raise AssertionError(f"[提货单] 出库单 {out_no} 没有提货单")
    delivery_id = int(delivery[0][0])
    _check(c.post_multipart(
        "/wms/deliveryOrder/uploadAttachment",
        files={"file": ("t2-demo.png", PROBE_PNG, "image/png")},
        params={"deliveryOrderId": delivery_id},
    ), "上传提货单")
    _check(c.post(f"/wms/deliveryOrder/processShip?id={delivery_id}", {}), "提货单发货")

    orders = fetch_all("hexin_wms", "select id, order_no from wms_processing_order where out_no=%s",
                       (out_no,))
    if not orders:
        raise AssertionError(f"[加工单] 出库单 {out_no} 没有加工单")
    order_id = int(orders[0][0])
    _check(c.post("/wms/processingOrder/submit",
                  [{"orderId": order_id, "handlerId": USER_ID, "lines": []}]), "提交加工")
    ship_qty = int(fetch_all("hexin_wms",
                             "select ship_qty from wms_processing_order_line where order_id=%s",
                             (order_id,))[0][0])
    _check(c.post("/wms/processingOrder/return",
                  [{"orderId": order_id, "handlerId": USER_ID,
                    "lines": [{"sku": sku, "qty": ship_qty}]}]), "回货登记")

    good_qty = max(1, ship_qty - 1)
    print(f"准备出库单：{out_no} sku={sku} ship_qty={ship_qty} 本次入库良品={good_qty}")
    return {"out_no": out_no, "sku": sku, "good_qty": str(good_qty), "order_id": str(order_id)}


def _wait_db(loader, what: str):
    """轮询只处理「尚未落库」，SQL/断言错误立即抛出，避免把脚本 bug 等成超时。"""
    deadline = time.monotonic() + POLL_SECONDS
    while time.monotonic() < deadline:
        value = loader()
        if value:
            return value
        time.sleep(1)
    raise AssertionError(f"等待{what}超时（{POLL_SECONDS}s）")


def create_inbound_and_submit(ctx) -> None:
    """加工入库：选已出库单、录入完工良品、保存并提交。等待真实落库，不依赖 toast。"""
    page = ctx.page
    out_no = str(ctx.vars["out_no"])
    sku = str(ctx.vars["sku"])
    good_qty = str(ctx.vars.get("good_qty", "0"))

    page.get_by_role("button", name="新增入库", exact=True).click()
    modal = page.locator(".standard-modal:visible").first
    modal.wait_for(state="visible", timeout=20000)

    ctx.watch.click(modal.get_by_placeholder("请选择已出库且还有剩余未入数的出库单"))
    picker = page.locator(".el-dialog:visible, .standard-modal:visible").filter(has_text="选择加工出库单").last
    picker.wait_for(state="visible", timeout=20000)
    ctx.watch.fill(picker.get_by_placeholder("模糊搜索"), out_no)
    ctx.watch.click(picker.get_by_role("button", name="查询", exact=True))
    row = picker.locator("table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=20000)
    ctx.watch.click(row.locator("input[type=radio]"))
    ctx.watch.click(picker.get_by_role("button", name="确定", exact=True))
    picker.wait_for(state="hidden", timeout=20000)

    row = modal.locator("table tbody tr").filter(has_text=sku).first
    row.wait_for(state="visible", timeout=20000)
    ctx.watch.fill(row.locator("input").nth(0), good_qty)

    # 先记下现有入库 id：同一出库单可能分多次入库，必须只认本次新增。
    existing = fetch_all(
        "hexin_wms",
        "select coalesce(max(id),0) from wms_order_in where relation_no=%s and del_flag='0'",
        (out_no,),
    )
    baseline = int(existing[0][0]) if existing else 0

    ctx.watch.click(page.get_by_role("button", name="保存并提交", exact=True))
    confirm = page.locator(".el-message-box")
    try:
        confirm.wait_for(state="visible", timeout=4000)
        confirm.locator(".el-message-box__btns .el-button--primary").click()
    except Exception:
        pass

    def loaded():
        rows = fetch_all(
            "hexin_wms",
            "select id, in_no, in_status from wms_order_in "
            "where relation_no=%s and id>%s and del_flag='0' order by id desc limit 1",
            (out_no, baseline),
        )
        return rows[0] if rows else None

    in_id, in_no, in_status = _wait_db(loaded, f"本次加工入库落库（{out_no}）")
    print(f"加工入库：{in_no} status={in_status} id={in_id}")
    return {"in_id": str(in_id), "in_no": str(in_no)}


def read_inbound_qc(ctx) -> dict:
    """按本次入库单找加工后质检单；入库 id 优先取上一步返回值，避免并发/延迟认错单。"""
    out_no = str(ctx.vars["out_no"])
    if ctx.vars.get("in_id") and ctx.vars.get("in_no"):
        in_id, in_no = int(ctx.vars["in_id"]), str(ctx.vars["in_no"])
    else:
        inbound = fetch_all(
            "hexin_wms",
            "select id, in_no from wms_order_in where relation_no=%s and del_flag='0' "
            "order by id desc limit 1",
            (out_no,),
        )
        if not inbound:
            raise AssertionError(f"出库单 {out_no} 没有加工入库单")
        in_id, in_no = int(inbound[0][0]), inbound[0][1]

    def qc_ready():
        rows = fetch_all(
            "hexin_oms",
            "select id, qc_order_no, status, defective_qty from oms_qc_inspection "
            "where source_doc_type='process_in' and source_doc_id=%s "
            "and status <> 'pkg_cancelled' order by id desc limit 1",
            (in_id,),
        )
        return rows[0] if rows else None

    qc_id, qc_no, qc_status, defective = _wait_db(qc_ready, f"加工后质检单（{in_no}）")
    if qc_status != "pkg_to_assign":
        raise AssertionError(f"质检单 {qc_no} 初始状态应为 pkg_to_assign，实际 {qc_status}")
    print(f"加工后质检：{qc_no} status={qc_status} defective={defective} id={qc_id}")
    return {"in_id": str(in_id), "in_no": str(in_no), "qc_id": str(qc_id), "qc_no": str(qc_no)}


def assert_after_submit(ctx) -> dict:
    """提交疵品后的数据库断言：质检单、疵品进出确认、入库单、加工计划。"""
    qc_no = str(ctx.vars["qc_no"])
    in_no = str(ctx.vars["in_no"])

    def qc_ready():
        rows = fetch_all(
            "hexin_oms",
            "select status, defective_qty, defective_review_qty, "
            "related_defect_confirm_no from oms_qc_inspection where qc_order_no=%s "
            "and del_flag='0' order by id desc limit 1",
            (qc_no,),
        )
        row = rows[0] if rows else None
        return row if row and row[0] == "pkg_wait_wh_confirm" and row[3] else None

    status, defective_qty, review_qty, confirm_no = _wait_db(
        qc_ready, f"质检单转待仓储确认并回填确认单号（{qc_no}）"
    )
    if int(defective_qty or 0) != 1:
        raise AssertionError(f"质检单 {qc_no} defective_qty 期望 1，实际 {defective_qty}")
    if review_qty is not None and int(review_qty) != 1:
        raise AssertionError(f"质检单 {qc_no} 复核疵品数期望 1，实际 {review_qty}")

    confirms = fetch_all(
        "hexin_wms",
        "select id, confirm_no, qc_no, relation_no, execute_status, dispute_order_source "
        "from wms_defect_in_out_confirm where confirm_no=%s and coalesce(del_flag,'0')='0' "
        "order by id desc limit 1",
        (confirm_no,),
    )
    if not confirms:
        raise AssertionError(f"没有找到疵品进出确认单 {confirm_no}")
    confirm_id, c_no, c_qc, c_relation, c_status, c_source = confirms[0]
    checks = {
        "qc_no": (c_qc, qc_no),
        "relation_no": (c_relation, in_no),
        "execute_status": (c_status, "pending_execute"),
        "dispute_order_source": (c_source, "package_qc"),
    }
    bad = [f"{k}: 期望 {v[1]} 实际 {v[0]}" for k, v in checks.items() if v[0] != v[1]]
    if bad:
        raise AssertionError("；".join(bad))

    inbound = fetch_all("hexin_wms", "select in_status from wms_order_in where in_no=%s", (in_no,))
    plan = fetch_all(
        "hexin_wms",
        "select status from wms_processing_plan where plan_no="
        "(select relation_main_no from wms_order_in where in_no=%s)",
        (in_no,),
    )
    print(
        "数据库断言："
        f"qc={qc_no} status={status} defective_qty={defective_qty} review={review_qty}；"
        f"confirm={c_no} relation={c_relation} execute_status={c_status} source={c_source}；"
        f"inbound={inbound[0][0] if inbound else '-'} plan={plan[0][0] if plan else '-'}"
    )
    return {"confirm_no": str(c_no), "confirm_id": str(confirm_id)}


def open_qc_detail_and_assert(ctx) -> None:
    """打开质检单详情，断言疵品行疵品数为 1、关联疵品进出确认可见。"""
    from playwright.sync_api import expect

    page = ctx.page
    qc_no = str(ctx.vars["qc_no"])
    qc_id = str(ctx.vars["qc_id"])
    confirm_no = str(ctx.vars["confirm_no"])
    with page.expect_response(lambda r: f"/oms/packageQc/{qc_id}" in r.url, timeout=30000):
        page.goto(f"{ctx.vars['BASE_URL']}/purchase/packageQcChild/detail?id={qc_id}&qcOrderNo={qc_no}")
    page.locator(".el-form-item__label", has_text="质检部备注").first.wait_for(state="visible", timeout=30000)

    # 关联确认单在基本信息页签
    link = page.get_by_role("button", name=confirm_no, exact=True).first
    link.wait_for(state="visible", timeout=30000)

    # 疵品行在质检执行页签（默认页签下 DOM 存在但不可见）
    page.get_by_role("tab", name="质检执行").click()
    card = page.locator("section.detail-card:visible").filter(
        has=page.locator(".detail-card-title", has_text="疵品行")).first
    card.wait_for(state="visible", timeout=30000)
    headers = [h.strip() for h in card.locator("thead th").all_inner_texts()]
    if "疵品数" not in headers:
        raise AssertionError(f"疵品行缺少「疵品数」列：{headers}")
    values = [c.strip() for c in card.locator("tbody tr td").all_inner_texts()]
    if "1" not in values:
        raise AssertionError(f"疵品行未显示疵品数 1：{values}")

    print(f"质检详情：疵品行疵品数={values}，关联疵品进出确认={confirm_no}")


def open_defect_confirm_page(ctx) -> None:
    """进入疵品进出确认页，按确认单号查询并打开详情。"""
    page = ctx.page
    confirm_no = str(ctx.vars["confirm_no"])
    with page.expect_response(lambda r: "/wms/defectInOutConfirm/list" in r.url, timeout=30000):
        page.goto(f"{ctx.vars['BASE_URL']}/wms/inbound/defectInOutConfirm")
    page.wait_for_url("**/wms/inbound/defectInOutConfirm**", timeout=30000)
    scope = page.locator("label.filter-field").filter(has_text="疵品进出ID").first
    field = scope.locator("textarea").first
    expand = page.locator(".query-actions").get_by_role("button", name="展开", exact=True).first
    for _ in range(3):
        try:
            if field.is_visible():
                break
        except Exception:
            pass
        try:
            if expand.is_visible():
                expand.click()
        except Exception:
            pass
        page.wait_for_timeout(600)
    field.wait_for(state="visible", timeout=30000)
    field.fill(confirm_no)
    with page.expect_response(lambda r: "/wms/defectInOutConfirm/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).click()
    row = page.locator("table tbody tr").filter(has_text=confirm_no).first
    row.wait_for(state="visible", timeout=30000)
    link = row.get_by_test_id("defect-in-out-detail-link")
    link.wait_for(state="visible", timeout=30000)
    link.click()
    dialog = page.locator(".defect-in-out-confirm-dialog:visible").first
    dialog.wait_for(state="visible", timeout=30000)
    text = dialog.inner_text()
    if confirm_no not in text:
        raise AssertionError(f"确认详情未显示 {confirm_no}：{text[:200]}")
    print(f"疵品进出确认页可查可开：{confirm_no}")
