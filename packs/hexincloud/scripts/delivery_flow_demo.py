"""#76 提货单门禁全流程演示：每个动作后记录数据快照。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from probe_step import fetch_all


def _query(db: str, sql: str, params=()) -> list:
    try:
        return fetch_all(db, sql, params)
    except Exception as exc:  # 快照失败不阻断演示
        return [["ERR", str(exc)]]


def _snap(ctx, out_no: str, tag: str) -> dict:
    out_id_rows = _query("hexin_wms", "select id from wms_order_out where out_no=%s", (out_no,))
    out_id = out_id_rows[0][0] if out_id_rows and isinstance(out_id_rows[0][0], int) else None
    data = {
        "tag": tag,
        "out_no": out_no,
        "outbound": _query(
            "hexin_wms",
            "select out_status, out_type, out_type2 from wms_order_out where out_no=%s",
            (out_no,),
        ),
        "ext": _query(
            "hexin_wms",
            "select e.plan_no, e.packing_status, e.pick_no, e.delivery_no, e.delivery_upload_time "
            "from wms_processing_outbound_ext e join wms_order_out o on o.id=e.out_id where o.out_no=%s",
            (out_no,),
        ),
        "oss": _query(
            "hexin_resource",
            "select original_name, create_time from sys_oss "
            "where biz_type='processing_outbound_delivery' and biz_id=%s",
            (out_id,),
        ) if out_id else [],
        "processing_order": _query(
            "hexin_wms",
            "select order_no, out_no from wms_processing_order where out_id=%s",
            (out_id,),
        ) if out_id else [],
        "plan": _query(
            "hexin_wms",
            "select p.plan_no, p.status, pl.sku, pl.plan_qty, pl.outbound_qty, pl.occupied_qty, pl.lack_qty "
            "from wms_processing_outbound_ext e "
            "join wms_order_out o on o.id=e.out_id "
            "join wms_processing_plan p on p.id=e.plan_id "
            "left join wms_processing_plan_line pl on pl.plan_id=p.id and pl.del_flag='0' "
            "where o.out_no=%s",
            (out_no,),
        ),
        "inventory_txn": _query(
            "hexin_wms",
            "select order_type, operate_type, order_no, order_relation_no, sku, request_id "
            "from wms_inventory_transaction where order_relation_no=%s order by id desc limit 5",
            (out_no,),
        ),
    }
    base = Path(ctx.workspace_dir) / "browser" / "probes" / "delivery-demo"
    base.mkdir(parents=True, exist_ok=True)
    (base / f"{tag}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"snapshot": tag}


def snap_a0(ctx):
    return _snap(ctx, ctx.vars["out_no_a"], "A0-转待出库前")


def snap_a1(ctx):
    return _snap(ctx, ctx.vars["out_no_a"], "A1-已转待出库")


def snap_a2(ctx):
    return _snap(ctx, ctx.vars["out_no_a"], "A2-转已出库被拦(无提货单)")


def snap_a3(ctx):
    return _snap(ctx, ctx.vars["out_no_a"], "A3-已生成提货单")


def snap_a4(ctx):
    return _snap(ctx, ctx.vars["out_no_a"], "A4-转已出库被拦(无附件)")


def snap_a5(ctx):
    return _snap(ctx, ctx.vars["out_no_a"], "A5-已上传附件")


def snap_b0(ctx):
    return _snap(ctx, ctx.vars["out_no_b"], "B0-转已出库前")


def snap_b1(ctx):
    return _snap(ctx, ctx.vars["out_no_b"], "B1-已转已出库")
