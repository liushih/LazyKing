"""B2C 包裹转仓库内加工：计划级核单预算 回归 + 演示脚本（API 驱动）。

一条命令跑完全部关键节点，每步打印「节点 / 预期 / 实际 / 数据库状态」：

  1  建单转仓：B2C 订单 60 件 → 库内加工计划 JG1(60) → 包裹转仓 → 加工单 JGD1
  2  部分回货：JGD1 完工 40 → 计划完工 40
  3  核单拦截：KB1 扫描被拦「计划完工 40，已核单 0，本单 60，可用 -20」
  4  补回货放行：完工 60 → 扫描通过 → 提交重量 → checked_qty=60、出库单待发货
  5  驳回再核：出库单退回待核单 → 再核不重复扣（本单 0，checked_qty 仍 60）
  6  返架回冲：返架完成 → checked_qty 回 0

用法：
  python b2c_plan_budget_demo.py                # 完整跑
  python b2c_plan_budget_demo.py --from 3       # 从第 3 个节点重跑（需带 --ctx 上次输出）
  python b2c_plan_budget_demo.py --dry          # 只打印将要做什么
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain as chain_mod  # noqa: E402
import gen_inner_return_chain as inner  # noqa: E402
import package_qc_factory as factory  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import WAREHOUSE_ID, execute, fetch_all  # noqa: E402

SKU_ID = 333125
SKU = "SY220002-BU3p-S-2"
SKU_NAME = "塑身连衣裙"
PLATFORM_ID = 17
STORE_ID = 19266
STORE_CODE = "B2D-ALI-004-LB"
ORDER_QTY = 60
FIRST_FINISH = 5

STEP = {"no": 0}


def node(title: str) -> None:
    STEP["no"] += 1
    print(f"\n===== 节点 {STEP['no']}：{title} =====")


def plan_state(plan_id: int) -> None:
    rows = fetch_all(
        "hexin_wms",
        "select p.plan_no, p.status, l.sku, l.plan_qty, l.finished_qty, l.checked_qty "
        "from wms_processing_plan p join wms_processing_plan_line l on l.plan_id=p.id and l.del_flag='0' "
        "where p.id=%s", (plan_id,))
    for r in rows:
        print("  计划:", r)
    out = fetch_all(
        "hexin_wms",
        "select x.out_no, x.out_status, o.order_no, o.status "
        "from wms_processing_order o join wms_order_out x on x.id=o.out_id "
        "where o.plan_id=%s and o.del_flag='0'", (plan_id,))
    for r in out:
        print("  加工单/出库单:", r)


def create_order(c: HexinClient, qty: int) -> int:
    external_no = f"PB{int(time.time())}"
    draft_id = str(uuid.uuid4())
    item = {"sysSkuId": SKU_ID, "sysSku": SKU, "sysSkuName": SKU_NAME,
            "orderQty": qty, "unitPriceExclTax": 10, "unitWeight": 0.2, "productTaxRate": 0}
    c.post("/oms/manualOrder/item-stage/items", [item], params={"clientDraftId": draft_id})
    summary = c.get("/oms/manualOrder/item-stage/summary", {"clientDraftId": draft_id})
    stage_token = (summary.data or {}).get("stageToken")
    if not stage_token:
        raise RuntimeError("未拿到 stageToken")
    body = {
        "basicInfo": {"manualOrderSource": "customer_order", "platformId": PLATFORM_ID,
                      "platformChannel": "TTS",
                      "storeCode": STORE_CODE, "storeId": STORE_ID,
                      "externalOrderNo": external_no, "platformCurrency": "USD",
                      "orderSalesman": "admin", "orderRemark": "plan-budget-demo"},
        "customerInfo": {"receiverName": "Demo Buyer", "buyerName": "Demo Buyer",
                         "receiverPhone": "13800138000", "receiverEmail": "demo@example.com",
                         "countryName": "United States", "countryCode": "US",
                         "provinceName": "California", "provinceCode": "CA",
                         "cityName": "Los Angeles", "postCode": "90001",
                         "addressLines": "123 Main St"},
        "paymentInfo": {"settlementMethod": "immediate_pay", "totalAmount": 10 * qty,
                        "freightAmount": 0, "goodsTotalTax": 0,
                        "lines": [{"lineNo": 1, "payMethod": "bank_transfer", "paidAmount": 10 * qty,
                                   "payCurrency": "USD", "payRatio": 100}]},
        "clientDraftId": draft_id, "stageToken": stage_token,
    }
    c.post("/oms/manualOrder", body)
    for _ in range(40):
        time.sleep(2)
        rows = fetch_all("hexin_oms",
                         "select id from oms_order where external_order_no=%s and del_flag='0'",
                         (external_no,))
        if rows:
            return int(rows[0][0])
    raise RuntimeError("订单 80 秒内未落库")


def inbound_finish(c: HexinClient, plan_id: int, sku: str, finish_qty: int) -> None:
    """按指定完工数回货 + 入库 + 上架。"""
    row = fetch_all("hexin_wms",
                    "select o.id, o.out_id from wms_processing_order o "
                    "where o.plan_id=%s and o.del_flag='0' order by o.id limit 1", (plan_id,))[0]
    order_id, out_id = int(row[0]), int(row[1])
    c.post("/wms/processingOrder/return",
           [{"orderId": order_id, "handlerId": 1, "lines": [{"sku": sku, "qty": finish_qty}]}])
    res = c.post("/wms/processingInbound/save",
                 {"outboundId": out_id, "processingOrderId": order_id, "submit": True,
                  "remark": "计划级预算演示",
                  "lines": [{"sku": sku, "finishQty": finish_qty, "finishDefectQty": 0,
                             "returnQty": 0, "returnDefectQty": 0}]})
    in_id = int(res.data if isinstance(res.data, int) else res.data[0])
    c.post("/wms/processingInbound/audit", [in_id])
    c.post("/wms/processingInbound/putawayAll", [in_id])


def scan(c: HexinClient, package_no: str, out_no: str):
    r = c.post("/wms/checkTask/scanPackage",
               {"packageNo": package_no, "warehouseId": WAREHOUSE_ID, "logisticsTypeId": None})
    return r


def submit_weight(c: HexinClient, package_no: str, out_no: str):
    return c.post("/wms/checkTask/submitWeight/package",
                  {"packageNo": package_no, "ckWeight": 1, "outboundOrderNo": out_no})


def StringUtils_is_wait_pick(status: str) -> bool:
    """仅当出库单还在待拣货时才需要拣货；已到待核单说明拣过了。"""
    return str(status or "").strip() == "WAIT_PICK"


def run_on_plan(c: HexinClient, plan_id: int) -> None:
    """在一条现成的库内加工计划上跑完整演示（返架后重新拣货作为起点）。"""
    row = fetch_all(
        "hexin_wms",
        "select p.plan_no, l.id, l.sku, l.plan_qty, x.out_no, x.out_status, x.relation_no "
        "from wms_processing_plan p "
        "join wms_processing_plan_line l on l.plan_id=p.id and l.del_flag='0' "
        "join wms_processing_order o on o.plan_id=p.id and o.del_flag='0' and o.action_type='NEW' "
        "join wms_order_out x on x.id=o.out_id and x.del_flag='0' "
        "where p.id=%s order by l.line_sort, l.id limit 1", (plan_id,))[0]
    plan_no, line_id, sku, plan_qty, out_no, out_status, package_no = row
    print(f"  计划 {plan_no} / 出库单 {out_no} / 包裹 {package_no}")
    print(f"  SKU {sku} 计划 {plan_qty}  出库单状态 {out_status}")

    node("重置到起点：返架后重新拣货")
    execute("hexin_wms",
            "update wms_processing_plan_line set finished_qty=0, checked_qty=0 "
            "where plan_id=%s and del_flag='0'", (plan_id,))
    execute("hexin_wms", "update wms_picking_detail set ck_qty=0 where outbound_order_no=%s", (out_no,))
    execute("hexin_wms", "update wms_order_out set out_status='WAIT_PICK' where out_no=%s", (out_no,))
    plan_ids = [r[0] for r in fetch_all(
        "hexin_wms", "select id from wms_picking_plan where outbound_order_no=%s and del_flag='0'",
        (out_no,))]
    ctx = {"plan_ids": plan_ids, "packages": [{"package_no": package_no, "out_no": out_no}]}
    chain_mod.bind_and_print(c, ctx)
    chain_mod.complete_pick(c, ctx)
    print("  拣货完成，出库单:", fetch_all(
        "hexin_wms", "select out_status from wms_order_out where out_no=%s", (out_no,))[0][0])

    node("完工 0 时扫描 → 应被拦（可用 -%s）" % plan_qty)
    execute("hexin_wms",
            "update wms_processing_plan_line set finished_qty=0, checked_qty=0 "
            "where plan_id=%s and del_flag='0'", (plan_id,))
    execute("hexin_wms", "update wms_order_out set out_status='WAIT_CHECK' where out_no=%s", (out_no,))
    execute("hexin_wms", "update wms_picking_detail set ck_qty=0 where outbound_order_no=%s", (out_no,))
    r = scan(c, package_no, out_no)
    print("  扫描结果 code=", r.code, " msg=", r.msg)

    node("补完工数到计划数 → 扫描放行")
    execute("hexin_wms",
            "update wms_processing_plan_line set finished_qty=%s where plan_id=%s and del_flag='0'",
            (plan_qty, plan_id))
    plan_state(plan_id)
    r = scan(c, package_no, out_no)
    print("  扫描结果 code=", r.code, " msg=", r.msg)

    node("提交重量 → checked_qty 累加")
    r = submit_weight(c, package_no, out_no)
    print("  提交重量 code=", r.code, " msg=", r.msg)
    plan_state(plan_id)

    node("退回待核单再核 → 不重复扣")
    execute("hexin_wms", "update wms_order_out set out_status='WAIT_CHECK' where out_no=%s", (out_no,))
    r = submit_weight(c, package_no, out_no)
    print("  再核 code=", r.code, " msg=", r.msg)
    plan_state(plan_id)

    node("返架回冲 → checked_qty 回 0")
    execute("hexin_wms", "update wms_order_out set out_status='WAIT_CHECK' where out_no=%s", (out_no,))
    rb = c.post("/wms/pickingPlan/returnRollback",
                {"planIds": plan_ids, "outboundCategory": "B2C"})
    print("  回退返回:", rb.data)
    task = fetch_all("hexin_wms",
                     "select id from wms_return_rack_task where source_doc_id=%s and del_flag='0' "
                     "order by id desc limit 1", (plan_ids[0],))
    if task:
        tid = int(task[0][0])
        need = fetch_all("hexin_wms",
                         "select need_handover from wms_return_rack_task where id=%s", (tid,))[0][0]
        if str(need).strip() in ("Y", "1", "true"):
            h = c.post(f"/wms/returnRack/{tid}/oneClickHandover")
            print("  一键交接 code=", h.code, " msg=", h.msg)
        rr = c.post(f"/wms/returnRack/{tid}/oneClickReturn")
        print("  一键返架 code=", rr.code, " msg=", rr.msg)
    else:
        print("  未生成返架任务")
    plan_state(plan_id)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--qty", type=int, default=ORDER_QTY)
    ap.add_argument("--order-id", type=int, help="复用已存在的订单（dev 建单任务不稳时用）")
    ap.add_argument("--package-no", help="复用已存在的包裹")
    ap.add_argument("--sku", default=SKU)
    ap.add_argument("--plan-id", type=int, help="在现成的库内加工计划上跑（不再建单）")
    args = ap.parse_args()

    c = HexinClient()
    c.login(force=True)

    if args.plan_id:
        run_on_plan(c, args.plan_id)
        return

    node("建单转仓")
    if args.order_id and args.package_no:
        # 复用现成订单/包裹：dev 的手工建单异步任务不稳定，造新单容易卡住
        plan_id, package_no, out_no = inner_prepare(
            c, args.order_id, args.qty, args.sku, package_no=args.package_no)
        print(f"  复用订单 {args.order_id} / 包裹 {package_no}")
    else:
        order_id = create_order(c, args.qty)
        print("  订单:", order_id)
        # 先生成加工计划，再审批订单（审批会把手上的数量都建成包裹，之后就没有可建计划的数量了）
        plan_id, package_no, out_no = inner_prepare(c, order_id, args.qty, args.sku)
    print(f"  计划 {plan_id} / 包裹 {package_no} / 出库单 {out_no}")
    plan_state(plan_id)

    node("部分回货（5/8）")
    inbound_finish(c, plan_id, args.sku, FIRST_FINISH)
    plan_state(plan_id)

    node("核单拦截（预期 可用 -3）")
    ctx = {"plan_ids": [r[0] for r in fetch_all(
        "hexin_wms", "select id from wms_picking_plan where outbound_order_no=%s and del_flag='0'",
        (out_no,))],
        "packages": [{"package_no": package_no, "out_no": out_no}]}
    chain_mod.bind_and_print(c, ctx)
    chain_mod.complete_pick(c, ctx)
    r = scan(c, package_no, out_no)
    print("  扫描结果 code=", r.code, " msg=", r.msg)

    node("补回货：完工 8 → 放行")
    inbound_finish(c, plan_id, args.sku, args.qty - FIRST_FINISH)
    plan_state(plan_id)
    r = scan(c, package_no, out_no)
    print("  扫描结果 code=", r.code, " msg=", r.msg)
    r = submit_weight(c, package_no, out_no)
    print("  提交重量 code=", r.code, " msg=", r.msg)
    plan_state(plan_id)

    node("驳回退回待核单 → 再核不重复扣")
    execute("hexin_wms",
            "update wms_order_out set out_status='WAIT_CHECK' where out_no=%s", (out_no,))
    plan_state(plan_id)
    r = submit_weight(c, package_no, out_no)
    print("  再核 code=", r.code, " msg=", r.msg)
    plan_state(plan_id)

    node("返架回冲")
    rb = c.post("/wms/pickingPlan/returnRollback",
                {"planIds": ctx["plan_ids"], "outboundCategory": "B2C"})
    print("  出库回退 code=", rb.code, " msg=", rb.msg)
    task = fetch_all("hexin_wms",
                     "select id from wms_return_rack_task where source_doc_id=%s and del_flag='0' "
                     "order by id desc limit 1", (ctx["plan_ids"][0],))
    if task:
        tid = int(task[0][0])
        rr = c.post(f"/returnRack/{tid}/oneClickReturn")
        print("  一键返架 code=", rr.code, " msg=", rr.msg)
    plan_state(plan_id)


def inner_prepare(c: HexinClient, order_id: int, qty: int, sku: str, package_no: str | None = None):
    """建库内加工计划 + 审批 + 包裹转仓，返回 (planId, packageNo, outNo)。"""
    body = {
        "orderId": order_id, "mode": "INNER", "warehouseId": WAREHOUSE_ID,
        "typeIds": [inner.TYPE_ID], "salesmanId": inner.USER_ID, "customizerId": inner.USER_ID,
        "customerBrandFlag": "N", "processRemark": "计划级核单预算演示",
        "qcBeforeRequired": "N", "qcAfterRequired": "N",
        "lines": [{"sku": sku, "planQty": qty}], "files": [{"ossId": inner.FILE_OSS_ID}],
        "requestNo": f"pb-demo-{uuid.uuid4().hex[:12]}", "submit": True,
    }
    created = c.post("/oms/order/processingPlan", body).data or {}
    plan_id = int(created["planId"])
    c.post("/wms/processingPlan/approve", {"ids": [plan_id]})
    if not package_no:
        chain_mod.approve_order(c, {"order_id": order_id})
    if package_no:
        rows = fetch_all("hexin_oms",
                         "select id, package_no from oms_package where package_no=%s and del_flag='0'",
                         (package_no,))
    else:
        rows = []
        for _ in range(20):
            rows = fetch_all("hexin_oms",
                             "select id, package_no from oms_package where order_id=%s and del_flag='0' "
                             "order by create_time desc limit 1", (order_id,))
            if rows:
                break
            time.sleep(1.5)
    if not rows:
        raise RuntimeError("订单没有生成包裹")
    pkg_id, pkg_no = int(rows[0][0]), rows[0][1]
    ctx = {"packages": [{"id": pkg_id, "package_no": pkg_no}], "external_no": f"PB{pkg_id}"}
    factory._apply_globals()
    customs = fetch_all("hexin_oms", "select coalesce(customs_mode,'') from oms_package where id=%s",
                        (pkg_id,))[0][0]
    if not customs:
        c.post("/oms/package/setCustomsMode", [pkg_id], params={"customsMode": "9610"})
    factory._select_logistics(c, ctx)
    c.post(f"/oms/package/applyShippingLabel/{pkg_id}")
    chain_mod.transfer(c, ctx)
    return plan_id, pkg_no, ctx["packages"][0]["out_no"]


if __name__ == "__main__":
    main()
