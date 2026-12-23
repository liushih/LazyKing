"""浏览器流程 b2c-plan-budget-demo 的造数与断言步骤。

每个函数签名 `func(ctx) -> dict`，返回值合并进后续变量。
页面动作统一走 `ctx.watch`，观看模式下才会高亮和按档速停顿。
"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import chain as chain_mod  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import execute, fetch_all  # noqa: E402


def _plan_ctx(ctx):
    plan_id = int(ctx.vars["plan_id"])
    row = fetch_all(
        "hexin_wms",
        "select l.plan_qty, x.out_no, x.relation_no "
        "from wms_processing_plan p "
        "join wms_processing_plan_line l on l.plan_id=p.id and l.del_flag='0' "
        "join wms_processing_order o on o.plan_id=p.id and o.del_flag='0' and o.action_type='NEW' "
        "join wms_order_out x on x.id=o.out_id and x.del_flag='0' "
        "where p.id=%s order by l.line_sort, l.id limit 1", (plan_id,))[0]
    plan_qty, out_no, package_no = row
    plan_ids = [r[0] for r in fetch_all(
        "hexin_wms", "select id from wms_picking_plan where outbound_order_no=%s and del_flag='0'",
        (out_no,))]
    return plan_id, plan_qty, out_no, package_no, plan_ids


def _checked(ctx):
    plan_id = int(ctx.vars["plan_id"])
    return fetch_all(
        "hexin_wms",
        "select coalesce(sum(checked_qty),0) from wms_processing_plan_line "
        "where plan_id=%s and del_flag='0'", (plan_id,))[0][0]


def prep_reset(ctx):
    """返架后重新拣货，把完工数与消耗数清零、出库单置回待核单。"""
    plan_id, plan_qty, out_no, package_no, plan_ids = _plan_ctx(ctx)
    ctx.watch.pace("重置数据：返架后重新拣货，完工 0")
    execute("hexin_wms",
            "update wms_processing_plan_line set finished_qty=0, checked_qty=0 "
            "where plan_id=%s and del_flag='0'", (plan_id,))
    execute("hexin_wms", "update wms_picking_detail set ck_qty=0 where outbound_order_no=%s", (out_no,))
    execute("hexin_wms", "update wms_order_out set out_status='WAIT_PICK' where out_no=%s", (out_no,))
    c = HexinClient()
    c.login(force=True)
    head = {"plan_ids": plan_ids, "packages": [{"package_no": package_no, "out_no": out_no}]}
    try:
        chain_mod.bind_and_print(c, head)
        chain_mod.complete_pick(c, head)
    except Exception as ex:  # noqa: BLE001 - 已绑定并打印过拣货单时沿用现有拣货结果
        print(f"重新拣货跳过：{ex}")
    execute("hexin_wms", "update wms_order_out set out_status='WAIT_CHECK' where out_no=%s", (out_no,))
    print(f"已重置：计划 {plan_id} 完工 0 / 已核 0，出库单 {out_no} 待核单")
    return {}


def prep_finish(ctx):
    """把计划完工数补到计划数，核单应当放行。"""
    plan_id, plan_qty, *_ = _plan_ctx(ctx)
    ctx.watch.pace("补完工数：%s → %s" % (0, plan_qty))
    execute("hexin_wms",
            "update wms_processing_plan_line set finished_qty=%s where plan_id=%s and del_flag='0'",
            (plan_qty, plan_id))
    print(f"计划 {plan_id} 完工数补到 {plan_qty}")
    return {}


def prep_reject(ctx):
    """模拟头程驳回：出库单退回待核单，ck_qty 与消耗数保留。"""
    _, _, out_no, *_ = _plan_ctx(ctx)
    ctx.watch.pace("模拟驳回：出库单退回待核单，已核数与 ck_qty 保留")
    execute("hexin_wms", "update wms_order_out set out_status='WAIT_CHECK' where out_no=%s", (out_no,))
    print(f"出库单 {out_no} 退回待核单，当前已核数 {_checked(ctx)}")
    return {}


def set_expect_plan(ctx):
    """把期望值设为计划数（核单完成后应为计划数）。"""
    _, plan_qty, *_ = _plan_ctx(ctx)
    return {"expect_checked": int(plan_qty)}


def set_expect_zero(ctx):
    """把期望值设为 0（返架回冲后应为 0）。"""
    return {"expect_checked": 0}


def assert_checked(ctx):
    """断言计划已核数等于期望值。"""
    expected = int(ctx.vars.get("expect_checked", 0))
    actual = int(_checked(ctx))
    ctx.watch.pace(f"核对计划已核单数：期望 {expected}，实际 {actual}")
    if actual != expected:
        raise AssertionError(f"计划已核单数不符：期望 {expected}，实际 {actual}")
    return {"actual_checked": actual}


def prep_return(ctx):
    """建返架任务，返回任务号给后续一键返架。"""
    plan_id, plan_qty, out_no, package_no, plan_ids = _plan_ctx(ctx)
    ctx.watch.pace("建返架任务（出库回退）")
    execute("hexin_wms", "update wms_order_out set out_status='WAIT_CHECK' where out_no=%s", (out_no,))
    c = HexinClient()
    c.login(force=True)
    rb = c.post("/wms/pickingPlan/returnRollback",
                {"planIds": plan_ids, "outboundCategory": "B2C"})
    data = rb.data or {}
    if not data.get("successTaskNos"):
        raise RuntimeError(f"建返架任务失败：{rb.msg} {data}")
    task_no = data["successTaskNos"][0]
    tid = fetch_all("hexin_wms",
                    "select id from wms_return_rack_task where task_no=%s", (task_no,))[0][0]
    need = fetch_all("hexin_wms",
                     "select need_handover from wms_return_rack_task where id=%s", (tid,))[0][0]
    if str(need).strip() in ("Y", "1", "true"):
        h = c.post(f"/wms/returnRack/{tid}/oneClickHandover")
        if h.code not in (0, 200):
            raise RuntimeError(f"一键交接失败：{h.msg}")
    print(f"返架任务 {task_no} 已建")
    return {"task_no": task_no}
