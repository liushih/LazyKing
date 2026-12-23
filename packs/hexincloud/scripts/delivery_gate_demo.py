"""#76 提货单门禁演示：只演示提货单与出库/加工计划/库存的衔接，每步落数据快照。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

import delivery_upload
from probe_step import fetch_all


def _query(db: str, sql: str, params=()) -> list:
    try:
        return fetch_all(db, sql, params)
    except Exception as exc:  # 快照失败不阻断演示
        return [["ERR", str(exc)]]


def _snap(ctx, tag: str) -> dict:
    out_no = ctx.vars["out_no"]
    ids = _query("hexin_wms", "select id from wms_order_out where out_no=%s", (out_no,))
    out_id = ids[0][0] if ids and isinstance(ids[0][0], int) else None
    data = {
        "tag": tag,
        "out_no": out_no,
        "出库单": _query(
            "hexin_wms",
            "select out_status, out_type, relation_no from wms_order_out where out_no=%s",
            (out_no,),
        ),
        "提货单扩展": _query(
            "hexin_wms",
            "select plan_no, packing_status, delivery_no, delivery_upload_time "
            "from wms_processing_outbound_ext where out_id=%s",
            (out_id,),
        ) if out_id else [],
        "提货单附件": _query(
            "hexin_resource",
            "select original_name, file_suffix, biz_type, create_time from sys_oss "
            "where biz_type='processing_outbound_delivery' and biz_id=%s",
            (out_id,),
        ) if out_id else [],
        "加工单": _query(
            "hexin_wms",
            "select order_no, status, plan_no, out_no from wms_processing_order where out_id=%s",
            (out_id,),
        ) if out_id else [],
        "加工计划": _query(
            "hexin_wms",
            "select p.plan_no, p.status, pl.sku, pl.plan_qty, pl.outbound_qty, pl.occupied_qty, pl.lack_qty "
            "from wms_processing_outbound_ext e "
            "join wms_processing_plan p on p.id=e.plan_id "
            "left join wms_processing_plan_line pl on pl.plan_id=p.id and pl.del_flag='0' "
            "where e.out_id=%s",
            (out_id,),
        ) if out_id else [],
        "库存流水": _query(
            "hexin_wms",
            "select order_type, operate_type, order_no, qty_field, change_qty, qty_before, qty_after, request_id "
            "from wms_inventory_transaction where order_relation_no=%s order by id desc limit 5",
            (out_no,),
        ),
    }
    base = Path(ctx.workspace_dir) / "browser" / "probes" / "delivery-demo"
    base.mkdir(parents=True, exist_ok=True)
    (base / f"{tag}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return {"snapshot": tag}


def _row(ctx):
    page = ctx.page
    row = page.locator("table tbody tr").filter(has_text=ctx.vars["out_no"]).first
    row.wait_for(state="visible", timeout=30000)
    return row


def _open_more(ctx, item: str):
    page = ctx.page
    row = _row(ctx)
    last_err = None
    for _ in range(3):
        row.get_by_role("button", name="更多", exact=True).click()
        target = page.get_by_text(item, exact=True).last
        try:
            target.wait_for(state="visible", timeout=8000)
            return target
        except Exception as exc:  # 菜单未展开时重点一次
            last_err = exc
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)
    raise RuntimeError(f"行菜单未出现：{item}（{last_err}）")


def _close_result(ctx):
    page = ctx.page
    page.locator(".standard-modal-close").first.click()
    page.locator(".batch-result-reason").first.wait_for(state="hidden", timeout=15000)
    page.keyboard.press("Escape")


def _ship(ctx):
    """更多 → 转至已出库 → 确认，返回 /ship 响应 JSON。"""
    page = ctx.page
    _open_more(ctx, "转至已出库").click()
    page.locator(".el-message-box:visible").wait_for(state="visible", timeout=15000)
    with page.expect_response(lambda r: "/processingOutbound/ship" in r.url, timeout=60000) as info:
        page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary").click()
    return info.value.json()


def _result_text(ctx) -> str:
    page = ctx.page
    box = page.locator(".batch-result-reason").first
    box.wait_for(state="visible", timeout=30000)
    text = box.inner_text(timeout=5000)
    _close_result(ctx)
    return text


def snap_d0(ctx):
    return _snap(ctx, "D0-待出库(无提货单)")


def ship_without_delivery(ctx):
    payload = _ship(ctx)
    reason = _result_text(ctx)
    if "未生成提货单" not in reason:
        raise RuntimeError(f"预期被提货单门禁拦截，实际：{reason}")
    ctx.vars["D1_response"] = payload.get("msg") or ""
    return {"blocked": reason}


def snap_d1(ctx):
    return _snap(ctx, "D1-被拦(未生成提货单)")


def generate_delivery(ctx):
    page = ctx.page
    target = _open_more(ctx, "生成提货单")
    with page.expect_response(lambda r: "/processingOutbound/delivery" in r.url, timeout=60000) as info:
        target.click()
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"生成提货单失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    toast = page.locator(".el-message").filter(has_text="提货单已生成").first
    toast.wait_for(state="visible", timeout=20000)
    page.keyboard.press("Escape")
    return {"delivery_no": payload.get("data") or payload.get("msg")}


def snap_d2(ctx):
    return _snap(ctx, "D2-已生成提货单")


def ship_without_attachment(ctx):
    payload = _ship(ctx)
    reason = _result_text(ctx)
    if "未上传附件" not in reason:
        raise RuntimeError(f"预期被附件门禁拦截，实际：{reason}")
    ctx.vars["D3_response"] = payload.get("msg") or ""
    return {"blocked": reason}


def snap_d3(ctx):
    return _snap(ctx, "D3-被拦(未上传附件)")


def upload_attachment(ctx):
    page = ctx.page
    _open_more(ctx, "上传提货单附件")
    with page.expect_response(lambda r: "/processingOutbound/deliveryAttachment" in r.url, timeout=60000) as info:
        delivery_upload.upload_delivery_file(ctx)
    payload = info.value.json()
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"上传附件失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    page.locator(".el-message").filter(has_text="提货单附件已上传").first.wait_for(state="visible", timeout=20000)
    page.keyboard.press("Escape")
    return {}


def snap_d4(ctx):
    return _snap(ctx, "D4-已上传附件")


def ship_ok(ctx):
    payload = _ship(ctx)
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"转至已出库失败：{json.dumps(payload, ensure_ascii=False)[:300]}")
    page = ctx.page
    # 单行出库不弹结果框，能拿到 /ship 成功响应即视为通过
    if page.locator(".batch-result-all-ok").count():
        page.locator(".batch-result-all-ok").first.wait_for(state="visible", timeout=30000)
        _close_result(ctx)
    return {}


def snap_d5(ctx):
    return _snap(ctx, "D5-已转已出库")
