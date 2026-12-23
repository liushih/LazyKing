"""test 环境回归：B2C 计划级核单预算（全程走接口，不写库）。

流程：
  1 拣货 → 出库单到待核单
  2 扫描：计划完工 0 → 应被拦（可用 -计划数）
  3 回货 + 加工入库 + 审核 + 上架 → 计划完工 = 计划数
  4 扫描：放行
  5 提交重量 → 计划已核单数 = 计划数

用法（必须指定 test 环境变量）：
  set HEXIN_DB_PREFIX=TEST & set HEXIN_BASE_URL=http://192.168.66.12/dev-api
  python b2c_plan_budget_testenv.py --plan-id 915426827546267658
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain as chain_mod  # noqa: E402
import hexin_client as hc  # noqa: E402
from probe_step import WAREHOUSE_ID, fetch_all  # noqa: E402

STEP = {"n": 0}


def node(title: str) -> None:
    STEP["n"] += 1
    print(f"\n===== 节点 {STEP['n']}：{title} =====")


def state(plan_id: int) -> None:
    rows = fetch_all(
        "hexin_wms",
        "select l.sku, l.plan_qty, l.finished_qty, l.checked_qty from wms_processing_plan_line l "
        "where l.plan_id=%s and l.del_flag='0'", (plan_id,))
    for r in rows:
        print("  计划行:", r)
    outs = fetch_all(
        "hexin_wms",
        "select x.out_no, x.out_status from wms_processing_order o "
        "join wms_order_out x on x.id=o.out_id "
        "where o.plan_id=%s and o.del_flag='0'", (plan_id,))
    for r in outs:
        print("  出库单:", r)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan-id", type=int, required=True)
    ap.add_argument("--picker", type=int, default=19911220, help="拣货员用户 id（test 环境有效的）")
    ap.add_argument("--base-url", default="", help="目标环境 API 地址；不传用 .env 的 HEXIN_BASE_URL")
    args = ap.parse_args()

    row = fetch_all(
        "hexin_wms",
        "select l.sku, l.plan_qty, l.finished_qty, l.checked_qty, o.id, o.out_id, "
        "       x.out_no, x.out_status, x.relation_no "
        "from wms_processing_plan_line l "
        "join wms_processing_order o on o.plan_id=l.plan_id and o.del_flag='0' and o.action_type='NEW' "
        "join wms_order_out x on x.id=o.out_id and x.del_flag='0' "
        "where l.plan_id=%s and l.del_flag='0' order by l.line_sort, l.id limit 1", (args.plan_id,))[0]
    sku, plan_qty, finished, checked, order_id, out_id, out_no, out_status, package_no = row
    print(f"计划 {args.plan_id} / SKU {sku} 计划 {plan_qty} 完工 {finished} 已核 {checked}")
    print(f"加工单 {order_id} / 出库单 {out_no}({out_status}) / 包裹 {package_no}")

    # hexin_client 导入时会用 .env 覆盖 BASE_URL，必须在导入之后再改
    if args.base_url:
        hc.BASE_URL = args.base_url.rstrip("/")
    print("目标 API:", hc.BASE_URL)
    c = hc.HexinClient()
    c.login(force=True)

    node("拣货")
    ctx = {"plan_ids": [r[0] for r in fetch_all(
        "hexin_wms", "select id from wms_picking_plan where outbound_order_no=%s and del_flag='0'",
        (out_no,))],
        "packages": [{"package_no": package_no, "out_no": out_no}]}
    if str(out_status).strip() == "WAIT_PICK":
        # test 环境里 chain 默认的拣货员 id 不存在，先绑一个真实存在的拣货员
        c.post("/wms/pickingPlan/bindPicker",
               {"planIds": ctx["plan_ids"], "bindTargetPicker": args.picker, "bindWaitPickOnly": True})
        chain_mod.bind_and_print(c, ctx)
        chain_mod.complete_pick(c, ctx)
    else:
        print(f"  出库单已是 {out_status}，拣货已完成，跳过")
    state(args.plan_id)

    node("扫描：完工 0 → 应被拦")
    r = c.post("/wms/checkTask/scanPackage",
               {"packageNo": package_no, "warehouseId": WAREHOUSE_ID, "logisticsTypeId": None})
    print("  code=", r.code, " msg=", r.msg)

    node("回货 + 入库 + 审核 + 上架 → 完工 = 计划数")
    rr = c.post("/wms/processingOrder/return",
                [{"orderId": order_id, "handlerId": 1, "lines": [{"sku": sku, "qty": plan_qty}]}])
    print("  回货 code=", rr.code, " msg=", rr.msg)
    rb = c.post("/wms/processingInbound/save",
                {"outboundId": out_id, "processingOrderId": order_id, "submit": True,
                 "remark": "计划级预算 test 回归",
                 "lines": [{"sku": sku, "finishQty": plan_qty, "finishDefectQty": 0,
                            "returnQty": 0, "returnDefectQty": 0}]})
    print("  入库 code=", rb.code, " msg=", rb.msg)
    in_id = rb.data if isinstance(rb.data, int) else (rb.data or [None])[0]
    if in_id is None:
        raise RuntimeError("入库单未生成：" + json.dumps(rb.data, ensure_ascii=False)[:200])
    print("  审核 code=", c.post("/wms/processingInbound/audit", [in_id]).code,
          " 上架 code=", c.post("/wms/processingInbound/putawayAll", [in_id]).code)
    state(args.plan_id)

    node("扫描：放行")
    r = c.post("/wms/checkTask/scanPackage",
               {"packageNo": package_no, "warehouseId": WAREHOUSE_ID, "logisticsTypeId": None})
    print("  code=", r.code, " msg=", r.msg)

    node("提交重量 → 已核单数 = 计划数")
    r = c.post("/wms/checkTask/submitWeight/package",
               {"packageNo": package_no, "ckWeight": 1, "outboundOrderNo": out_no})
    print("  code=", r.code, " msg=", r.msg)
    state(args.plan_id)


if __name__ == "__main__":
    main()
