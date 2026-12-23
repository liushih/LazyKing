"""T-16772 加工链路（API 驱动）：建计划 → 审核 → 转仓 → 出库/加工单/入库核对。

用法：
  python processing_chain.py create --mode OUTSOURCE --qc-before Y --qc-after Y --qty 5
  python processing_chain.py approve --plan 910159077420810327
  python processing_chain.py transfer --plan 910159077420810327 --qty 5
  python processing_chain.py show --plan 910159077420810327
"""

from __future__ import annotations

import argparse
import json
import uuid
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all  # noqa: E402

WAREHOUSE_ID = 565
FACTORY_ID = 20
TYPE_ID = 908297096560525375
USER_ID = 1
DEFAULT_SKU = "MT200277-BE1s-XL/XXL"
FIXTURE_FILE = Path(__file__).with_name("processing_fixture.json")


def ensure_attachment(client: HexinClient) -> int:
    """加工计划提交必须带加工附件；复用一次上传得到的 ossId。"""
    if FIXTURE_FILE.exists():
        cached = json.loads(FIXTURE_FILE.read_text(encoding="utf-8")).get("ossId")
        if cached:
            return int(cached)
    pdf = (
        b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]>>endobj\n"
        b"trailer<</Root 1 0 R>>\n%%EOF\n"
    )
    res = client.post_multipart(
        "/resource/oss/upload",
        files={"file": ("T-16772-api-test.pdf", pdf, "application/pdf")},
    )
    if not res.ok or not isinstance(res.data, dict):
        raise ChainError(f"[上传附件] {res.msg or res.code}")
    oss_id = int(res.data["ossId"])
    FIXTURE_FILE.write_text(json.dumps({"ossId": oss_id}), encoding="utf-8")
    return oss_id


class ChainError(RuntimeError):
    pass


def _call(client: HexinClient, stage: str, method: str, path: str, body=None, params=None):
    fn = {"post": client.post, "get": client.get, "put": client.put}[method]
    res = fn(path, body, **({"params": params} if params else {})) if method != "get" else fn(path, params)
    if not res.ok:
        raise ChainError(f"[{stage}] {res.msg or ('HTTP %s' % res.code)}")
    return res.data


def plan_status(plan_id: int):
    rows = fetch_all(
        "hexin_wms",
        "select id, plan_no, mode, status, qc_before_required, qc_after_required "
        "from wms_processing_plan where id=%s",
        (plan_id,),
    )
    return rows[0] if rows else None


def cmd_create(client: HexinClient, args) -> None:
    body = {
        "mode": args.mode,
        "warehouseId": WAREHOUSE_ID,
        "factoryId": None if args.mode == "INNER" else FACTORY_ID,
        "typeIds": [TYPE_ID],
        "salesmanId": USER_ID,
        "customizerId": USER_ID,
        "qcBeforeRequired": args.qc_before,
        "qcBeforeMethod": args.qc_before_method,
        "qcBeforeSampleRate": args.qc_before_rate,
        "qcBeforeRemark": "API 联调-前检" if args.qc_before == "Y" else None,
        "qcAfterRequired": args.qc_after,
        "qcAfterMethod": args.qc_after_method,
        "qcAfterSampleRate": args.qc_after_rate,
        "qcAfterRemark": "API 联调-后检" if args.qc_after == "Y" else None,
        "lines": [{"sku": args.sku, "planQty": args.qty}],
        "files": [{"ossId": ensure_attachment(client)}],
    }
    if args.qc_before == "N":
        body["qcBeforeMethod"] = None
        body["qcBeforeSampleRate"] = None
        body["qcBeforeRemark"] = None
    if args.qc_after == "N":
        body["qcAfterMethod"] = None
        body["qcAfterSampleRate"] = None
        body["qcAfterRemark"] = None
    plan_id = _call(client, "提交计划", "post", "/wms/processingPlan/submit", body)
    time.sleep(0.5)
    print(json.dumps({"planId": plan_id, "status": plan_status(plan_id)}, ensure_ascii=False, default=str))


def cmd_approve(client: HexinClient, args) -> None:
    data = _call(client, "审核", "post", "/wms/processingPlan/approve", {"ids": [args.plan]})
    print(json.dumps(data, ensure_ascii=False, default=str))
    time.sleep(0.5)
    print(json.dumps(plan_status(args.plan), ensure_ascii=False, default=str))


def cmd_transfer(client: HexinClient, args) -> None:
    info = plan_status(args.plan)
    if not info:
        raise ChainError("计划不存在")
    body = {
        "planId": args.plan,
        "requestNo": str(uuid.uuid4()),
        "factoryId": FACTORY_ID,
        "customizerId": USER_ID,
        "lines": [{"sku": args.sku, "qty": args.qty}],
    }
    data = _call(client, "转仓", "post", "/wms/processingPlan/transfer", body)
    print(json.dumps(data, ensure_ascii=False, default=str))
    time.sleep(1)
    print(json.dumps(plan_status(args.plan), ensure_ascii=False, default=str))


def cmd_show(client: HexinClient, args) -> None:
    print("计划:", plan_status(args.plan))
    outs = fetch_all(
        "hexin_wms",
        "select id, out_no, out_status, out_type, source_no from wms_order_out "
        "where source_no=(select plan_no from wms_processing_plan where id=%s) limit 5",
        (args.plan,),
    )
    print("出库单:", outs)
    print(
        "加工单:",
        fetch_all(
            "hexin_wms",
            "select id, order_no, status from wms_processing_order "
            "where plan_id=%s order by create_time desc limit 5",
            (args.plan,),
        ),
    )
    print(
        "加工入库:",
        fetch_all(
            "hexin_wms",
            "select id, in_no, in_status, relation_main_no from wms_order_in "
            "where relation_main_no=%s or relation_no=%s order by create_time desc limit 5",
            (
                fetch_all(
                    "hexin_wms",
                    "select plan_no from wms_processing_plan where id=%s",
                    (args.plan,),
                )[0][0],
                fetch_all(
                    "hexin_wms",
                    "select plan_no from wms_processing_plan where id=%s",
                    (args.plan,),
                )[0][0],
            ),
        ),
    )
    print(
        "质检单:",
        fetch_all(
            "hexin_oms",
            "select id, qc_order_no, status, source_doc_type, inspection_category, biz_confirm "
            "from oms_qc_inspection where source_doc_no in "
            "(select out_no from wms_order_out where source_no="
            "(select plan_no from wms_processing_plan where id=%s) "
            "union select order_no from wms_processing_order where plan_id=%s) "
            "order by create_time desc limit 10",
            (args.plan, args.plan),
        ),
    )


def cmd_replenish(client: HexinClient, args) -> None:
    body = {"planId": args.plan, "replenish": bool(args.replenish), "remark": args.remark}
    _call(client, "补货处理确认", "post", "/wms/processingPlan/qcReplenishConfirm", body)
    time.sleep(0.5)
    print(json.dumps(plan_status(args.plan), ensure_ascii=False, default=str))


def cmd_ship(client: HexinClient, args) -> None:
    data = _call(client, "转至已出库", "post", "/wms/processingOutbound/ship", [args.out])
    print(json.dumps(data, ensure_ascii=False, default=str))
    time.sleep(1)
    print(
        "出库:",
        fetch_all("hexin_wms", "select out_no, out_status from wms_order_out where id=%s", (args.out,)),
    )
    print(
        "加工单:",
        fetch_all(
            "hexin_wms",
            "select id, order_no, status from wms_processing_order "
            "where out_no=(select out_no from wms_order_out where id=%s) limit 3",
            (args.out,),
        ),
    )


def _order_body(order_id: int, lines: list[dict]) -> list[dict]:
    return [{"orderId": order_id, "handlerId": USER_ID, "lines": lines}]


def cmd_order_submit(client: HexinClient, args) -> None:
    data = _call(client, "提交加工", "post", "/wms/processingOrder/submit", _order_body(args.order, []))
    print(json.dumps(data, ensure_ascii=False, default=str))


def cmd_order_return(client: HexinClient, args) -> None:
    lines = [{"sku": args.sku, "qty": args.qty}]
    data = _call(client, "回货登记", "post", "/wms/processingOrder/return", _order_body(args.order, lines))
    print(json.dumps(data, ensure_ascii=False, default=str))


def cmd_order_submit_qc(client: HexinClient, args) -> None:
    data = _call(client, "提交加工质检", "post", "/wms/processingOrder/submitQc", [args.order])
    print(json.dumps(data, ensure_ascii=False, default=str))


def cmd_order_finish(client: HexinClient, args) -> None:
    data = _call(client, "加工完成", "post", "/wms/processingOrder/finish", [args.order])
    print(json.dumps(data, ensure_ascii=False, default=str))


def cmd_pick(client: HexinClient, args) -> None:
    """按出库单拣齐：分配 → A4 打印确认 → 按任务行实拣。"""
    res = client.get("/wms/pickList/list", {"pageNum": 1, "pageSize": 5, "outboundOrderNo": args.out_no})
    rows = (res.raw or {}).get("rows") or []
    if not rows:
        raise ChainError("[拣货] 找不到出库单对应的拣货单")
    no = rows[0].get("pickingOrderNo")
    _call(client, "分配拣货员", "post", "/wms/pickList/assignPicker",
          {"pickingOrderNos": [no], "pickerUserId": USER_ID})
    _call(client, "A4打印确认", "post", "/wms/pickList/confirmQcA4",
          {"pickingOrderNos": [no], "printMethod": "piece_picking"})
    tasks = _call(client, "拣货任务", "get", "/wms/pickList/listPickTasks", params={"pickingOrderNo": no})
    lines = [{"detailId": int(t["detailId"]), "thisPickQty": t["remainQty"]} for t in tasks]
    data = _call(client, "实拣", "post", "/wms/pickList/savePick",
                 {"pickingOrderNo": no, "requestId": str(uuid.uuid4()), "lines": lines})
    print("pick ->", json.dumps(data, ensure_ascii=False, default=str))


def cmd_inbound(client: HexinClient, args) -> None:
    """建加工入库；--submit 同时提交审核，触发后检通知。"""
    line = {
        "sku": args.sku,
        "finishQty": args.finish,
        "finishDefectQty": args.finish_defect,
        "returnQty": args.return_qty,
        "returnDefectQty": args.return_defect,
    }
    body = {
        "outboundId": args.out,
        "processingOrderId": args.order,
        "submit": bool(args.submit),
        "remark": "API 联调-加工入库",
        "lines": [line],
    }
    data = _call(client, "建加工入库", "post", "/wms/processingInbound/save", body)
    print("inbound ->", json.dumps(data, ensure_ascii=False, default=str))
    print(
        "入库单:",
        fetch_all(
            "hexin_wms",
            "select id, in_no, in_status from wms_order_in "
            "where relation_main_no=(select out_no from wms_order_out where id=%s) "
            "order by create_time desc limit 3",
            (args.out,),
        ),
    )


def cmd_inbound_submit(client: HexinClient, args) -> None:
    data = _call(client, "提交入库", "post", "/wms/processingInbound/submit", [args.inbound])
    print(json.dumps(data, ensure_ascii=False, default=str))


def cmd_inbound_putaway(client: HexinClient, args) -> None:
    data = _call(client, "上架", "post", "/wms/processingInbound/putawayAll", [args.inbound])
    print(json.dumps(data, ensure_ascii=False, default=str))


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("create")
    p.add_argument("--mode", default="OUTSOURCE")
    p.add_argument("--qc-before", default="Y")
    p.add_argument("--qc-before-method", default="full_inspection")
    p.add_argument("--qc-before-rate", type=int, default=None)
    p.add_argument("--qc-after", default="Y")
    p.add_argument("--qc-after-method", default="full_inspection")
    p.add_argument("--qc-after-rate", type=int, default=None)
    p.add_argument("--qty", type=int, default=5)
    p.add_argument("--sku", default=DEFAULT_SKU)

    for name in ("approve", "transfer", "show", "replenish"):
        q = sub.add_parser(name)
        q.add_argument("--plan", type=int, required=True)
        if name == "transfer":
            q.add_argument("--qty", type=int, default=5)
            q.add_argument("--sku", default=DEFAULT_SKU)
        if name == "replenish":
            q.add_argument("--replenish", action="store_true")
            q.add_argument("--remark", default="API 联调-不补货")

    ship = sub.add_parser("ship")
    ship.add_argument("--out", type=int, required=True)

    pk = sub.add_parser("pick")
    pk.add_argument("--out-no", required=True)

    for name in ("order-submit", "order-submit-qc", "order-finish"):
        q = sub.add_parser(name)
        q.add_argument("--order", type=int, required=True)
        if name == "order-submit-qc":
            q.add_argument("--sku", default=DEFAULT_SKU)

    r = sub.add_parser("order-return")
    r.add_argument("--order", type=int, required=True)
    r.add_argument("--qty", type=int, default=5)
    r.add_argument("--sku", default=DEFAULT_SKU)

    i = sub.add_parser("inbound")
    i.add_argument("--out", type=int, required=True)
    i.add_argument("--order", type=int, required=True)
    i.add_argument("--finish", type=int, default=3)
    i.add_argument("--finish-defect", type=int, default=0)
    i.add_argument("--return-qty", type=int, default=0)
    i.add_argument("--return-defect", type=int, default=0)
    i.add_argument("--submit", action="store_true")
    i.add_argument("--sku", default=DEFAULT_SKU)

    for name in ("inbound-submit", "inbound-putaway"):
        q = sub.add_parser(name)
        q.add_argument("--inbound", type=int, required=True)

    args = parser.parse_args()
    client = HexinClient()
    client.login()
    {
        "create": cmd_create,
        "approve": cmd_approve,
        "transfer": cmd_transfer,
        "show": cmd_show,
        "replenish": cmd_replenish,
        "ship": cmd_ship,
        "pick": cmd_pick,
        "order-submit": cmd_order_submit,
        "order-return": cmd_order_return,
        "order-submit-qc": cmd_order_submit_qc,
        "order-finish": cmd_order_finish,
        "inbound": cmd_inbound,
        "inbound-submit": cmd_inbound_submit,
        "inbound-putaway": cmd_inbound_putaway,
    }[args.cmd](client, args)


if __name__ == "__main__":
    main()
