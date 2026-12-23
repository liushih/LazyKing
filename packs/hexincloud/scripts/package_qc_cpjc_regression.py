"""B2C 包裹质检 -> 疵品进出确认（CPJC）回归。

走真实业务链：B2C 包裹质检 -> 分配 -> 提交疵品 -> 绑定供应商 -> 断言生成 CPJC
-> 仓库确认 -> 断言质检完成/调拨三单/争议/返架/库存/幂等。

用法：
  python package_qc_cpjc_regression.py --order-qty 2 --defect-qty 1
  python package_qc_cpjc_regression.py --qc-id 910545182720667717 --defect-qty 1  # 复用已有待执行单（两端部分疵品）
  python package_qc_cpjc_regression.py --qc-id 910544684890337331 --defect-qty 1  # 全疵品
  python package_qc_cpjc_regression.py --order-id 123 --order-qty 2 --defect-qty 1

前置：dev 已发版（WMS DDL + WMS/OMS/UI）。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain  # noqa: E402
import chain_b2c  # noqa: E402
import package_qc_factory  # noqa: E402
import qc_chain  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all  # noqa: E402

SUPPLIER_ID = 5471
SKU_ID = 333125


class RegressionError(RuntimeError):
    pass


def check(cond, msg: str, extra=None) -> None:
    if not cond:
        raise RegressionError(msg + ("" if extra is None else f" :: {extra}"))


def one(db: str, sql: str, params: tuple = ()):
    rows = fetch_all(db, sql, params)
    return rows[0] if rows else None


def snapshot(sku_id: int) -> dict:
    rows = fetch_all(
        "hexin_wms",
        """
        select warehouse_id,
               coalesce(sum(qty_pending_putaway), 0),
               coalesce(sum(qty_available), 0),
               coalesce(sum(qty_allocated), 0),
               coalesce(sum(qty_picked), 0),
               coalesce(sum(qty_shortage), 0),
               coalesce(sum(qty_dedicated), 0)
          from wms_inventory_summary
         where sku_id = %s and del_flag = '0'
         group by warehouse_id
        """,
        (sku_id,),
    )
    return {
        int(r[0]): {
            "pending": int(r[1]), "available": int(r[2]), "allocated": int(r[3]),
            "picked": int(r[4]), "shortage": int(r[5]), "dedicated": int(r[6]),
        }
        for r in rows
    }


def in_stock(snap: dict) -> int:
    return sum(v["pending"] + v["available"] + v["allocated"] + v["dedicated"] for v in snap.values())


def wh(snap: dict, warehouse_id: int) -> dict:
    return snap.get(warehouse_id) or {
        "pending": 0, "available": 0, "allocated": 0, "picked": 0, "shortage": 0, "dedicated": 0,
    }


def picked_qty(out_no: str, sku: str) -> int:
    rows = fetch_all("hexin_wms",
                     "select coalesce(sum(picked_qty), 0) from wms_picking_detail "
                     "where outbound_order_no = %s and picking_sku = %s and del_flag = '0'",
                     (out_no, sku))
    return int(rows[0][0]) if rows else 0


def create_b2c_qc(order_qty: int, order_id: int | None = None) -> dict:
    """造 B2C 订单 -> 包裹 -> 质检要求 -> 拣货 -> 通知质检；order_id 传入时复用已有待审核订单。"""
    package_qc_factory._apply_globals()
    chain_b2c.STORE_ID = 19373
    chain_b2c.STORE_CODE = "PL-TTS-US-001"
    chain_b2c.PLATFORM_ID = 30
    client = HexinClient()
    external_no = "CPJC" + datetime.now().strftime("%m%d%H%M%S")
    if order_id is not None:
        from probe_step import execute
        execute("hexin_oms",
                "update oms_order_item set order_qty = %s, pending_ship_qty = %s where order_id = %s",
                (order_qty, order_qty, order_id))
        out = package_qc_factory.make_from_order(
            order_id, "full_inspection", None, "CPJC 回归造数",
            transfer=True, pick=True, do_notify=True,
        )
        pkg = out["packages"][0]
        goods = one("hexin_oms",
                    "select sys_sku_id, sku from oms_qc_inspection_goods where inspection_id = %s and del_flag = '0'",
                    (pkg["qc_id"],))
        qc = one("hexin_oms", "select qc_order_no from oms_qc_inspection where id = %s", (pkg["qc_id"],))
        return {
            "client": client, "qc_id": pkg["qc_id"], "qc_no": qc[0] if qc else pkg.get("qc_no"),
            "package_no": pkg["package_no"], "out_no": pkg["out_no"], "outbound_id": pkg["outbound_id"],
            "sku_id": int(goods[0]) if goods else SKU_ID, "sku": goods[1] if goods else "",
        }

    ctx = {"external_no": external_no}
    ctx.update(chain_b2c.create_order(client, external_no))
    if order_qty > 1:
        from probe_step import execute
        execute("hexin_oms",
                "update oms_order_item set order_qty = %s, pending_ship_qty = %s where order_id = %s",
                (order_qty, order_qty, ctx["order_id"]))
        execute("hexin_oms",
                "update oms_order set total_amount = total_amount * %s where id = %s",
                (order_qty, ctx["order_id"]))
    chain.approve_order(client, ctx)
    ctx["packages"] = chain_b2c.wait_or_generate_packages(client, ctx)
    out = package_qc_factory._after_packages(
        client, ctx, "full_inspection", None, "CPJC 回归造数",
        transfer=True, pick=True, do_notify=True,
    )
    pkg = out["packages"][0]
    qc = one("hexin_oms", "select qc_order_no from oms_qc_inspection where id = %s", (pkg["qc_id"],))
    goods = one("hexin_oms",
                "select sys_sku_id, sku from oms_qc_inspection_goods where inspection_id = %s and del_flag = '0'",
                (pkg["qc_id"],))
    return {
        "client": client, "qc_id": pkg["qc_id"], "qc_no": qc[0] if qc else pkg.get("qc_no"),
        "package_no": pkg["package_no"], "out_no": pkg["out_no"], "outbound_id": pkg["outbound_id"],
        "sku_id": int(goods[0]) if goods else SKU_ID, "sku": goods[1] if goods else "",
    }


def load_existing_qc(qc_id: int) -> dict:
    """复用已在待执行/待分配的 B2C 包裹质检单（造数通道不可用时兜底）。"""
    client = HexinClient()
    qc = one("hexin_oms", "select qc_order_no, status from oms_qc_inspection where id = %s", (qc_id,))
    if not qc:
        raise RegressionError(f"质检单不存在: {qc_id}")
    mapping = one("hexin_oms",
                  "select package_no, outbound_no, outbound_type, outbound_order_id "
                  "from oms_package_qc_package where inspection_id = %s and del_flag = '0'", (qc_id,))
    if not mapping:
        raise RegressionError(f"质检单无包裹映射: {qc_id}")
    goods = one("hexin_oms",
                "select sys_sku_id, sku from oms_qc_inspection_goods where inspection_id = %s and del_flag = '0'",
                (qc_id,))
    return {
        "client": client, "qc_id": qc_id, "qc_no": qc[0], "status": qc[1],
        "package_no": mapping[0], "out_no": mapping[1], "outbound_type": mapping[2],
        "outbound_id": mapping[3], "sku_id": int(goods[0]) if goods else SKU_ID,
        "sku": goods[1] if goods else "",
    }


def run(order_qty: int, defect_qty: int, order_id: int | None = None,
        qc_id: int | None = None) -> dict:
    report: dict = {"scenario": {"order_qty": order_qty, "defect_qty": defect_qty}, "steps": []}

    def step(name: str, **data) -> None:
        report["steps"].append({"step": name, **data})
        print(f"[OK] {name} {json.dumps(data, ensure_ascii=False, default=str)[:300]}")

    if qc_id is not None:
        ctx = load_existing_qc(qc_id)
        check(ctx["outbound_type"] == "B2C", "复用单必须是 B2C 出库", ctx["outbound_type"])
    else:
        ctx = create_b2c_qc(order_qty, order_id)
    client = ctx["client"]
    qc_id, qc_no, out_no, outbound_id = ctx["qc_id"], ctx["qc_no"], ctx["out_no"], ctx["outbound_id"]
    sku_id = ctx.get("sku_id") or SKU_ID
    step("数据准备", qc_id=qc_id, qc_no=qc_no, out_no=out_no, package_no=ctx["package_no"])

    if ctx.get("status") == "pkg_to_assign":
        qc_chain.cmd_assign(client, SimpleNamespace(qc=qc_id))
        step("分配", qc_id=qc_id)
    row = one("hexin_oms", "select status from oms_qc_inspection where id = %s", (qc_id,))
    check(row and row[0] in ("pkg_to_execute", "pkg_pending_bind", "pkg_wait_wh_confirm"),
          "质检单状态不支持该回归步骤", row)

    status = one("hexin_oms", "select status from oms_qc_inspection where id = %s", (qc_id,))[0]
    if status == "pkg_to_execute":
        qc_chain.cmd_fail(client, SimpleNamespace(qc=qc_id, defect_qty=defect_qty, category="other"))
        row = one("hexin_oms",
                  "select status, defective_qty, defective_review_qty from oms_qc_inspection where id = %s",
                  (qc_id,))
        check(row and row[0] == "pkg_pending_bind", "提交疵品后状态应为待绑定", row)
        check(int(row[1] or 0) == defect_qty, "主表疵品数应等于提交数", row)
        step("提交疵品", status=row[0], defective_qty=row[1], review_qty=row[2])
        status = "pkg_pending_bind"
    else:
        step("跳过提交", status=status)

    if status == "pkg_pending_bind":
        qc_chain.cmd_bind(client, SimpleNamespace(qc=qc_id, supplier=SUPPLIER_ID))
        status = "pkg_wait_wh_confirm"
    else:
        step("跳过绑定", status=status)

    row = one("hexin_oms",
              "select status, related_defect_confirm_id, related_defect_confirm_no "
              "from oms_qc_inspection where id = %s", (qc_id,))
    check(row and row[0] == "pkg_wait_wh_confirm", "绑定后状态应为待仓储确认", row)
    check(row[1] is not None and row[2], "绑定后应回写关联疵品进出确认", row)
    confirm_id = int(row[1])
    step("绑定供应商", status=row[0], related_confirm_id=row[1], related_confirm_no=row[2])

    cpjc = one("hexin_wms",
               "select id, confirm_no, execute_status, dispute_order_source, relation_no, qc_no, "
               "package_no, warehouse_pending_qty, transfer_out_warehouse_id "
               "from wms_defect_in_out_confirm where id = %s", (confirm_id,))
    check(cpjc is not None, "WMS 应存在疵品进出确认单")
    check(cpjc[2] == "pending_execute", "CPJC 应待执行", cpjc)
    check(cpjc[3] == "package_qc", "CPJC 来源应为包裹质检", cpjc)
    check(cpjc[4] == out_no, "CPJC 关联单号应为出库单号", cpjc)
    check(int(cpjc[7] or 0) == defect_qty, "CPJC 待执行数应等于疵品数", cpjc)
    outbound_wh = int(cpjc[8])
    step("生成 CPJC", confirm_no=cpjc[1], status=cpjc[2], relation_no=cpjc[4], qty=cpjc[7])

    picked = picked_qty(out_no, ctx.get("sku") or "")
    check(picked >= defect_qty, "已拣数应不小于疵品数", {"picked": picked, "defect": defect_qty})
    before = snapshot(sku_id)
    before_stock = in_stock(before)
    before_wh = wh(before, outbound_wh)
    before_plans = one("hexin_wms",
                       "select count(*) from wms_picking_plan where outbound_order_no = %s and del_flag = '0'",
                       (out_no,))[0]

    res = client.post(f"/wms/defectInOutConfirm/{confirm_id}/confirm", {})
    check(res.ok, "确认接口应成功", res.msg or res.raw)
    step("确认 CPJC", resp=res.msg or "ok")

    cpjc2 = one("hexin_wms",
                "select execute_status, transfer_demand_no, purchase_dispute_no, transfer_in_warehouse_id, "
                "confirm_time from wms_defect_in_out_confirm where id = %s", (confirm_id,))
    check(cpjc2[0] == "executed", "CPJC 应已执行", cpjc2)
    check(cpjc2[1], "CPJC 应带调拨需求号", cpjc2)
    check(cpjc2[2], "CPJC 应带采购争议号", cpjc2)
    check(cpjc2[3], "CPJC 应带调入疵品仓", cpjc2)
    step("CPJC 执行结果", status=cpjc2[0], demand_no=cpjc2[1], dispute_no=cpjc2[2], in_wh=cpjc2[3])

    qc2 = one("hexin_oms", "select status, biz_confirm from oms_qc_inspection where id = %s", (qc_id,))
    check(qc2[0] == "pkg_completed", "质检单应已完成", qc2)
    step("质检完成", status=qc2[0], biz_confirm=qc2[1])

    demand = one("hexin_wms", "select status from wms_transfer_demand where demand_no = %s and del_flag = '0'",
                 (cpjc2[1],))
    check(demand is not None, "应生成调拨需求", cpjc2[1])
    # 调拨三单以 CPJC 单号为关联单号（relation_no=confirmNo），需求单号落在 relation_main_no
    out2 = fetch_all("hexin_wms",
                     "select out_no, out_status from wms_order_out "
                     "where (relation_no = %s or relation_main_no = %s) and del_flag = '0'",
                     (cpjc[1], cpjc2[1]))
    in2 = fetch_all("hexin_wms",
                    "select in_no, in_status from wms_order_in "
                    "where (relation_no = %s or relation_main_no = %s) and del_flag = '0'",
                    (cpjc[1], cpjc2[1]))
    check(len(out2) == 1, "应生成一张调拨出库单", out2)
    check(len(in2) == 1, "应生成一张调拨入库单", in2)
    step("调拨三单", demand_status=demand[0], out=out2, inbound=in2)

    dispute = one("hexin_oms",
                  "select id, dispute_no, dispute_source from oms_purchase_dispute "
                  "where dispute_no = %s and del_flag = '0'", (cpjc2[2],))
    check(dispute is not None, "应生成一条采购争议单", cpjc2[2])
    rel = one("hexin_oms",
              "select count(*) from oms_purchase_dispute_defect_rel where dispute_id = %s and del_flag = '0'",
              (dispute[0],))
    check(int(rel[0]) >= 1, "争议单应写出生存量关系", rel)
    step("采购争议", dispute_no=dispute[1], source=dispute[2])

    after = snapshot(sku_id)
    after_wh = wh(after, outbound_wh)
    after_stock = in_stock(after)
    defect_wh = int(cpjc2[3])
    after_defect = wh(after, defect_wh)
    before_defect = wh(before, defect_wh)

    check(before_wh["picked"] - after_wh["picked"] == defect_qty,
          "出库仓已拣应减少疵品数", {"before": before_wh["picked"], "after": after_wh["picked"]})
    check(before_wh["allocated"] - after_wh["allocated"] == defect_qty,
          "出库仓已占应减少疵品数", {"before": before_wh["allocated"], "after": after_wh["allocated"]})
    check(after_wh["shortage"] - before_wh["shortage"] == defect_qty,
          "出库仓缺货应增加疵品数", {"before": before_wh["shortage"], "after": after_wh["shortage"]})
    check(after_defect["available"] - before_defect["available"] == defect_qty,
          "疵品仓可用应增加疵品数", {"before": before_defect["available"], "after": after_defect["available"]})
    check(after_stock == before_stock, "两仓在库合计应不变", {"before": before_stock, "after": after_stock})
    step("库存闭环", outbound_before=before_wh, outbound_after=after_wh,
         defect_before=before_defect, defect_after=after_defect, in_stock=[before_stock, after_stock])

    outrow = one("hexin_wms", "select out_status, return_flag from wms_order_out where id = %s", (outbound_id,))
    if defect_qty >= picked:
        check(outrow[0] == "CANCELLED", "全疵品应作废出库", outrow)
        racks = fetch_all("hexin_wms",
                          "select id from wms_return_rack_task where source_doc_no = %s and del_flag = '0'", (out_no,))
        check(not racks, "全疵品不应生成返架任务", racks)
        # 剩余预占按这张包裹的有效预占判断；仓内同 SKU 还有别的单占用，不能用全仓已占总量比 0
        leftover = one("hexin_wms",
                       "select count(*) from wms_preoccupy_detail "
                       "where package_no = %s and preoccupy_status in ('OCCUPYING', 'PARTIAL') and del_flag = '0'",
                       (ctx["package_no"],))
        check(int(leftover[0]) == 0, "全疵品应释放剩余预占", leftover)
        check(before_wh["allocated"] - after_wh["allocated"] == defect_qty,
              "全疵品只扣疵品自身已占", {"before": before_wh["allocated"], "after": after_wh["allocated"]})
        step("全疵品作废", out_status=outrow[0], return_flag=outrow[1], allocated=after_wh["allocated"])
    else:
        check(outrow[0] == "WAIT_RETURN_RACK", "有合格品应转返架中", outrow)
        check(outrow[1] == "Y", "有合格品应置返架标记", outrow)
        # 返架任务以质检单号为来源标识（source_doc_no=qc_no），出库号落在 out_nos_snapshot
        rack = one("hexin_wms",
                   "select t.id, t.task_no, t.status, t.need_return_qty "
                   "from wms_return_rack_task t "
                   "where t.source_doc_no = %s and t.source_doc_type = 'PACKAGE_QC' and t.del_flag = '0' "
                   "order by t.id desc", (qc_no,))
        check(rack is not None, "有合格品应生成返架任务", out_no)
        check(int(rack[3]) == picked - defect_qty, "返架数应为已拣-疵品", rack)
        step("返架", out_status=outrow[0], task_no=rack[1], need_return_qty=rack[3])

    after_plans = one("hexin_wms",
                      "select count(*) from wms_picking_plan where outbound_order_no = %s and del_flag = '0'",
                      (out_no,))[0]
    check(after_plans == before_plans, "B2C 不应新增补拣计划", {"before": before_plans, "after": after_plans})
    step("无补拣", plans=[before_plans, after_plans])

    res2 = client.post(f"/wms/defectInOutConfirm/{confirm_id}/confirm", {})
    demand2 = one("hexin_wms", "select count(*) from wms_transfer_demand where demand_no = %s", (cpjc2[1],))[0]
    dispute2 = one("hexin_oms",
                   "select count(*) from oms_purchase_dispute where dispute_no = %s and del_flag = '0'",
                   (cpjc2[2],))[0]
    check(int(demand2) == 1 and int(dispute2) == 1, "重复确认不应重复生成单据",
          {"demand": demand2, "dispute": dispute2})
    step("重复确认", ok=res2.ok, msg=(res2.msg or "")[:120], demand_count=demand2, dispute_count=dispute2)

    report["result"] = "PASS"
    report["ids"] = {
        "qc_id": qc_id, "qc_no": qc_no, "out_no": out_no, "outbound_id": outbound_id,
        "confirm_id": confirm_id, "confirm_no": cpjc[1], "demand_no": cpjc2[1], "dispute_no": cpjc2[2],
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--order-qty", type=int, default=2)
    parser.add_argument("--defect-qty", type=int, default=1)
    parser.add_argument("--order-id", type=int, default=None)
    parser.add_argument("--qc-id", type=int, default=None)
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    report = run(args.order_qty, args.defect_qty, args.order_id, args.qc_id)
    text = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
