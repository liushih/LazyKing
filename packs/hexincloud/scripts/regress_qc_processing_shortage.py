"""回归：加工前质检确认登记缺货异常（QC_PROCESSING，只记录不冻结）。

用法：python regress_qc_processing_shortage.py show|pending|confirm|verify|repeat|list
固定目标为 test 环境计划 JG202612021012 / 质检单 QA261202001005。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hexin_client as hc  # noqa: E402

# hexin_client 在 import 时已加载 .env，切环境必须在 import 之后改模块级常量
_base = os.getenv("HEXIN_BASE_URL_TEST")
if not _base:
    raise SystemExit("缺少 HEXIN_BASE_URL_TEST，无法切到 test 环境")
hc.BASE_URL = _base.rstrip("/")
hc.TOKEN_FILE = hc.TOKEN_DIR / ".token-test.json"
os.environ["HEXIN_DB_PREFIX"] = "TEST"

from probe_step import fetch_all  # noqa: E402

PLAN_ID = 915786151665795146
PLAN_NO = "JG202612021012"
QC_ID = 915786182384873543
QC_NO = "QA261202001005"
OUT_ID = 915786153888776211
OUT_NO = "JGCK202612021005"
SKU = "MT220122-BK1-S"
EXPECT_QTY = 4

SHORTAGE_SQL = (
    "select id, feature, lack_type, qty, status, count_id, outbound_order_no, request_id "
    "from wms_pick_shortage where outbound_order_no=%s and del_flag='0' order by id"
)
FROZEN_SQL = (
    "select count(*) from wms_pick_shortage where outbound_order_no=%s and del_flag='0' "
    "and status='OPEN' and count_id is null "
    "and (feature in ('01','02','04','06') or (feature='03' and lack_type='QC'))"
)


def client() -> hc.HexinClient:
    c = hc.HexinClient()
    c.login(force=True)
    return c


def show(label: str, result: hc.ApiResult) -> None:
    body = json.dumps(result.data, ensure_ascii=False) if result.data is not None else ""
    if len(body) > 800:
        body = body[:800] + "..."
    print(f"[{label}] code={result.code} msg={result.msg} data={body}")


def snapshot() -> None:
    print("计划:", fetch_all("hexin_wms",
                            "select plan_no, status, qc_shortage_qty from wms_processing_plan where id=%s",
                            (PLAN_ID,)))
    print("出库:", fetch_all("hexin_wms", "select out_no, out_status from wms_order_out where id=%s",
                            (OUT_ID,)))
    print("出库行扩展:", fetch_all("hexin_wms",
                               "select picked_qty, defect_qty, repick_pending from wms_processing_outbound_line_ext "
                               "where out_id=%s", (OUT_ID,)))
    print("缺货行:", fetch_all("hexin_wms", SHORTAGE_SQL, (OUT_NO,)))


def action_pending() -> None:
    c = client()
    show("pendingQc", c.get(f"/wms/processingPlan/pendingQc/{PLAN_ID}"))


def action_confirm() -> None:
    c = client()
    r = c.post("/wms/processingPlan/qcBeforeConfirm",
               {"planId": PLAN_ID, "qcIds": [QC_ID], "way": "ship_qualified", "repick": False,
                "remark": "回归-加工前质检只发合格品不补拣"})
    show("qcBeforeConfirm", r)
    if r.code != 200:
        raise SystemExit(1)


def action_verify() -> None:
    rows = fetch_all("hexin_wms", SHORTAGE_SQL, (OUT_NO,))
    print("缺货行:", rows)
    qc_rows = [row for row in rows if row[2] == "QC_PROCESSING"]
    total = sum(int(row[3] or 0) for row in qc_rows)
    frozen = fetch_all("hexin_wms", FROZEN_SQL, (OUT_NO,))[0][0]
    ok = True
    if not qc_rows:
        print("FAIL 未登记 QC_PROCESSING 缺货行")
        ok = False
    else:
        if total != EXPECT_QTY:
            print(f"FAIL 缺货数量 {total} != {EXPECT_QTY}")
            ok = False
        statuses = {row[4] for row in qc_rows}
        if statuses != {"OPEN"}:
            print(f"FAIL 缺货行状态 {statuses} != OPEN")
            ok = False
    if int(frozen) != 0:
        print(f"FAIL 命中冻结口径 {frozen} 行，QC_PROCESSING 不应冻结")
        ok = False
    snapshot()
    print("PASS" if ok else "FAIL")
    if not ok:
        raise SystemExit(1)


def action_repeat() -> None:
    before = fetch_all("hexin_wms", "select count(*) from wms_pick_shortage where outbound_order_no=%s and del_flag='0'",
                       (OUT_NO,))[0][0]
    c = client()
    r = c.post("/wms/processingPlan/qcBeforeConfirm",
               {"planId": PLAN_ID, "qcIds": [QC_ID], "way": "ship_qualified", "repick": False,
                "remark": "回归-重复确认"})
    show("qcBeforeConfirm(repeat)", r)
    after = fetch_all("hexin_wms", "select count(*) from wms_pick_shortage where outbound_order_no=%s and del_flag='0'",
                      (OUT_NO,))[0][0]
    print(f"缺货行数 before={before} after={after}")
    if r.code == 200 or after != before:
        print("FAIL 重复确认未被拒绝或产生重复缺货行")
        raise SystemExit(1)
    print("PASS 重复确认被拒绝且未新增缺货行")


def action_list() -> None:
    c = client()
    for lack_type in ("QC", "QC_PROCESSING"):
        r = c.get("/wms/lackAbnormal/list", {"pageNum": 1, "pageSize": 20, "lackType": lack_type, "sku": SKU})
        rows = (r.raw or {}).get("rows") or []
        hit = [row for row in rows if row.get("outboundOrderNo") == OUT_NO]
        print(f"[list lackType={lack_type}] code={r.code} total={r.raw.get('total')} hit={len(hit)}")
        for row in hit:
            print("   ", {k: row.get(k) for k in ("sku", "lackType", "lackTypeName", "qty", "status")})
        if not hit:
            print(f"FAIL 按 {lack_type} 筛选未查到 {OUT_NO}")
            raise SystemExit(1)
        names = {row.get("lackTypeName") for row in hit}
        if names != {"质检异常处理"}:
            print(f"FAIL lackTypeName={names}")
            raise SystemExit(1)
    print("PASS")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["show", "pending", "confirm", "verify", "repeat", "list"])
    args = parser.parse_args()
    {
        "show": snapshot,
        "pending": action_pending,
        "confirm": action_confirm,
        "verify": action_verify,
        "repeat": action_repeat,
        "list": action_list,
    }[args.action]()


if __name__ == "__main__":
    main()
