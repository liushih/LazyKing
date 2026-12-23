"""包裹质检单据执行（API 驱动）：分配 → 提交 → 绑定 → 仓储确认 → 业务确认。

用法：
  python qc_chain.py show --qc 910207935353888852
  python qc_chain.py assign --qc <id>
  python qc_chain.py pass --qc <id>
  python qc_chain.py fail --qc <id> --defect-qty 1
  python qc_chain.py bind --qc <id> --supplier 5471
  python qc_chain.py warehouse --qc <id>
  python qc_chain.py biz --qc <id> --type ship_qualified [--repick]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all  # noqa: E402

DOCUMENT_TEMPLATE = "衣服"
INSPECTOR_ID = 1
SUPPLIER_ID = 5471


class QcError(RuntimeError):
    pass


def _ok(res, stage):
    if not res.ok:
        raise QcError(f"[{stage}] {res.msg or ('HTTP %s' % res.code)}")
    return res.data


def detail(client: HexinClient, qc_id: int) -> dict:
    return _ok(client.get(f"/oms/packageQc/{qc_id}"), "查详情")


def goods_lines(detail_data: dict) -> list[dict]:
    goods = detail_data.get("goodsList") or detail_data.get("lines") or detail_data.get("goods") or []
    return goods


def state(qc_id: int):
    rows = fetch_all(
        "hexin_oms",
        "select id, qc_order_no, status, qc_type, source_doc_type, biz_confirm "
        "from oms_qc_inspection where id=%s",
        (qc_id,),
    )
    return rows[0] if rows else None


def cmd_show(client, args) -> None:
    d = detail(client, args.qc)
    print("单据:", state(args.qc))
    print("详情键:", list(d)[:20] if isinstance(d, dict) else type(d))
    for line in goods_lines(d)[:5]:
        print("  商品行:", json.dumps(line, ensure_ascii=False)[:300])


def cmd_assign(client, args) -> None:
    d = detail(client, args.qc)
    lines = [{"id": g.get("id"), "inspectQty": g.get("inspectQty")} for g in goods_lines(d)]
    body = {
        "id": args.qc,
        "documentTemplate": DOCUMENT_TEMPLATE,
        "inspectorId": INSPECTOR_ID,
        "qcExecution": d.get("qcExecution") or "full_inspection",
        "sampleRate": d.get("sampleRate"),
        "lines": lines,
    }
    print("assign ->", _ok(client.post("/oms/packageQc/assign", body), "分配"))
    print("单据:", state(args.qc))


def cmd_pass(client, args) -> None:
    d = detail(client, args.qc)
    lines = [{"id": g.get("id"), "inspectQty": g.get("inspectQty")} for g in goods_lines(d)]
    body = {"id": args.qc, "documentTemplate": DOCUMENT_TEMPLATE, "lines": lines, "defectLines": []}
    print("submit ->", _ok(client.post("/oms/packageQc/submit", body), "提交合格"))
    print("单据:", state(args.qc))


def cmd_fail(client, args) -> None:
    d = detail(client, args.qc)
    goods = goods_lines(d)
    first = goods[0]
    lines = [{"id": g.get("id"), "inspectQty": g.get("inspectQty")} for g in goods]
    body = {
        "id": args.qc,
        "documentTemplate": DOCUMENT_TEMPLATE,
        "lines": lines,
        "defectLines": [
            {
                "inspectionGoodsId": first.get("id"),
                "defectQty": args.defect_qty,
                "defectCategory": args.category,
                "craftTitle": "加工前质检-API",
            }
        ],
    }
    print("submit ->", _ok(client.post("/oms/packageQc/submit", body), "提交不合格"))
    print("单据:", state(args.qc))


def cmd_bind(client, args) -> None:
    d = detail(client, args.qc)
    defect_lines = d.get("defectList") or d.get("defectLines") or []
    if not defect_lines:
        raise QcError("没有疵品行可绑定")
    lines = [
        {
            "inspectionGoodsId": x.get("inspectionGoodsId") or x.get("goodsId") or x.get("id"),
            "supplierId": args.supplier,
            "qty": x.get("defectQty") if x.get("defectQty") is not None else x.get("qty"),
        }
        for x in defect_lines
    ]
    print("bind ->", _ok(client.post("/oms/packageQc/bindSupplier", {"id": args.qc, "lines": lines}), "绑定供应商"))
    print("单据:", state(args.qc))


def cmd_warehouse(client, args) -> None:
    _ok(client.post("/oms/packageQc/warehouseConfirm", params={"id": args.qc}), "仓储确认")
    print("单据:", state(args.qc))


def cmd_biz(client, args) -> None:
    ctx = _ok(client.get(f"/oms/packageQc/confirmContext/{args.qc}"), "确认上下文")
    print("上下文:", json.dumps(ctx, ensure_ascii=False)[:300])
    body = {"id": args.qc, "confirmType": args.type, "repick": bool(args.repick)}
    print("biz ->", _ok(client.post("/oms/packageQc/bizConfirm", body), "业务确认"))
    print("单据:", state(args.qc))


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("show")
    p.add_argument("--qc", type=int, required=True)
    for name in ("assign", "pass", "warehouse"):
        q = sub.add_parser(name)
        q.add_argument("--qc", type=int, required=True)
    f = sub.add_parser("fail")
    f.add_argument("--qc", type=int, required=True)
    f.add_argument("--defect-qty", type=int, default=1)
    f.add_argument("--category", default="other")
    b = sub.add_parser("bind")
    b.add_argument("--qc", type=int, required=True)
    b.add_argument("--supplier", type=int, default=SUPPLIER_ID)
    z = sub.add_parser("biz")
    z.add_argument("--qc", type=int, required=True)
    z.add_argument("--type", default="ship_qualified")
    z.add_argument("--repick", action="store_true")

    args = parser.parse_args()
    client = HexinClient()
    client.login()
    {
        "show": cmd_show,
        "assign": cmd_assign,
        "pass": cmd_pass,
        "fail": cmd_fail,
        "bind": cmd_bind,
        "warehouse": cmd_warehouse,
        "biz": cmd_biz,
    }[args.cmd](client, args)


if __name__ == "__main__":
    main()
