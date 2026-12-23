"""T-18101 test 环境复测：包裹预填箱唛、实箱箱唛双向保存、冲突与打印、封箱继承。"""

from __future__ import annotations

import sys
import time
import traceback
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _project_paths import workspace_scripts_dir  # noqa: E402
import t18064_prepare as prep  # noqa: E402
import chain_b2d  # noqa: E402
import chain as chain_mod  # noqa: E402
import probe_step  # noqa: E402
from probe_step import fetch_all  # noqa: E402

TS = time.strftime("%H%M%S")
P_A = 921384052290924546
PKG_A_NO = "BO20261217001069"
PLAN_A = 921384071853178977
OUT_A = "WOS26121701740"
BOX_1 = 921384277743173704
BOX_2 = 921384282465959939
BOX_1_NO = "BOX261217001"
BOX_2_NO = "BOX261217002"
PLAN_C = 921384187217510494
BOX_3_NO = "BOX261217004"
DEVICE_ID = "PC-a2c8a0574d6af9dafb85781ad1112d68"
PRINTER_ID = 918023280026386453

results: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    status = "PASS" if cond else "FAIL"
    results.append((name, bool(cond), str(detail)))
    print(f"[{status}] {name} {detail}", flush=True)
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def need(res, stage: str):
    if not res.ok:
        raise AssertionError(f"{stage} 失败: code={res.code} msg={res.msg} data={str(res.data)[:400]}")
    return res.data


def expect_fail(res, stage: str, contains: str = "") -> None:
    if res.ok:
        raise AssertionError(f"{stage} 预期失败但成功: data={str(res.data)[:300]}")
    if contains and contains not in (res.msg or ""):
        raise AssertionError(f"{stage} 失败文案不符: {res.msg}")
    print(f"[PASS] {stage} 预期失败: {res.msg}", flush=True)


def db_exec(db: str, sql: str, params: tuple = ()) -> None:
    with probe_step.db_connect(db, read_only=False) as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        conn.commit()


def box_state(box_id: int):
    return fetch_all(
        "hexin_wms",
        "select box_no, box_status, box_mark, box_mark_conflict from wms_packing where id=%s and del_flag='0'",
        (box_id,),
    )[0]


def oms_preview(client, pkg_id: int) -> dict:
    return need(client.post("/oms/package/boxMark/preview", {"packageIds": [pkg_id]}), "oms-preview")


def post_device(client, path: str, body):
    client.session.headers["X-Device-Id"] = DEVICE_ID
    try:
        return client.post(path, body)
    finally:
        client.session.headers.pop("X-Device-Id", None)


def part_a(client) -> None:
    print("\n===== Part A 现有已封箱单：双向箱唛 / 冲突 / 打印 =====", flush=True)
    mark1 = f"T18101-OMS-{TS}"
    mark2 = f"T18101-WMS-{TS}"
    fixed = f"T18101-FIX-{TS}"

    preview = oms_preview(client, P_A)
    check("OMS预览返回快照", bool(preview.get("snapshot")), preview.get("snapshot", "")[:12])
    rows = {r["boxNo"]: r for r in preview.get("rows", [])}
    check("OMS预览展开两箱", {BOX_1_NO, BOX_2_NO} <= set(rows), sorted(rows))
    check("OMS预览箱行有实箱主键与key",
          all(rows[n].get("packingId") and str(rows[n].get("key", "")).startswith("B") for n in (BOX_1_NO, BOX_2_NO)),
          {n: (rows[n].get("key"), rows[n].get("packingId")) for n in (BOX_1_NO, BOX_2_NO)})

    # OMS 按箱保存 -> WMS 实箱表
    need(client.post("/oms/package/boxMark/save", {
        "packageIds": [P_A], "snapshot": preview["snapshot"],
        "changes": [{"key": rows[BOX_1_NO]["key"], "boxMark": mark1}],
    }), "oms-save-box1")
    state1 = box_state(BOX_1)
    check("OMS保存写入WMS实箱箱唛", state1[2] == mark1, state1)
    pkg_row = fetch_all("hexin_oms", "select box_mark from oms_package where id=%s", (P_A,))[0]
    check("已装箱包裹不改包裹预填", pkg_row[0] in (None, ""), pkg_row)

    # WMS B2D 预览/保存 -> OMS 预览
    wms_prev = need(client.post("/wms/b2dPacking/boxMark/preview", {"planIds": [PLAN_A], "mode": "BOX"}), "wms-preview")
    wrows = {r["boxNo"]: r for r in wms_prev.get("rows", [])}
    check("WMS预览两箱并显示OMS所写值",
          {BOX_1_NO, BOX_2_NO} <= set(wrows) and wrows[BOX_1_NO].get("boxMark") == mark1,
          {n: wrows.get(n, {}).get("boxMark") for n in (BOX_1_NO, BOX_2_NO)})
    snap_w = wms_prev["snapshot"]
    need(client.post("/wms/b2dPacking/boxMark/save", {
        "planIds": [PLAN_A], "mode": "BOX", "snapshot": snap_w,
        "changes": [{"key": wrows[BOX_2_NO]["key"], "boxMark": mark2}], "confirmOverwrite": False,
    }), "wms-save-box2")
    state2 = box_state(BOX_2)
    check("WMS保存写入实箱箱唛", state2[2] == mark2, state2)
    # 旧快照再次保存应被拒绝
    expect_fail(client.post("/wms/b2dPacking/boxMark/save", {
        "planIds": [PLAN_A], "mode": "BOX", "snapshot": snap_w,
        "changes": [{"key": wrows[BOX_2_NO]["key"], "boxMark": mark2 + "X"}], "confirmOverwrite": False,
    }), "WMS旧快照保存", "已变化")

    preview2 = oms_preview(client, P_A)
    rows2 = {r["boxNo"]: r for r in preview2.get("rows", [])}
    check("WMS保存后OMS预览同步新值", rows2[BOX_2_NO].get("boxMark") == mark2, rows2[BOX_2_NO])

    # 创建并启用箱唛模板
    tmpl_name = f"T18101复测模板-{TS}"
    config = {
        "barcodeType": "QRCODE", "barcodeSource": "BOX_MARK", "showBarcodeSourceText": True,
        "printTextSlotEnabled": False, "customText": "", "mappings": [], "customTexts": [],
        "b2dTextFields": [],
        "extraFields": ["BOX_MARK", "BOX_NO", "PACKAGE_NO", "BATCH_NO"],
        "positions": [
            {"element": "BARCODE", "xMm": 10, "yMm": 6, "barcodeWidthMm": 80, "barcodeHeightMm": 40,
             "fontSizePt": 10, "bold": True},
            {"element": "BOX_MARK", "xMm": 10, "yMm": 48, "fontSizePt": 12},
            {"element": "BOX_NO", "xMm": 10, "yMm": 57, "fontSizePt": 10},
            {"element": "BATCH_NO", "xMm": 10, "yMm": 65, "fontSizePt": 9},
            {"element": "PACKAGE_NO", "xMm": 10, "yMm": 74, "fontSizePt": 10},
        ],
    }
    need(client.post("/wms/printTemplate", {
        "templateName": tmpl_name, "templateType": "LABEL", "businessModule": "OUTBOUND_BOX_MARK",
        "paperWidthMm": 100, "paperHeightMm": 100, "defaultPrinterId": PRINTER_ID, "labelConfig": config,
    }), "create-boxmark-template")
    tid_rows = fetch_all(
        "hexin_wms",
        "select id from wms_print_template where template_name=%s and del_flag='0' order by create_time desc limit 1",
        (tmpl_name,),
    )
    check("箱唛模板创建成功", bool(tid_rows), tid_rows)
    template_id = int(tid_rows[0][0])
    try:
        need(client.put("/wms/printTemplate/enable", [template_id]), "enable-boxmark-template")

        # 空箱唛场景：计划C唯一箱无箱唛 -> 拦截
        expect_fail(client.post("/wms/printTask/b2dBoxMarks/templates", {"planIds": [PLAN_C]}),
                    "无有效箱唛打印模板", "没有可打印的箱唛")

        # 冲突：直接构造 test 数据中已有实箱的冲突标记
        db_exec("hexin_wms", "update wms_packing set box_mark=null, box_mark_conflict=true, version=version+1 "
                             "where id=%s", (BOX_2,))
        conflict_w = need(client.post("/wms/b2dPacking/boxMark/preview",
                                      {"planIds": [PLAN_A], "mode": "BOX"}), "wms-preview-conflict")
        crows = {r["boxNo"]: r for r in conflict_w.get("rows", [])}
        check("冲突箱进入WMS冲突清单", BOX_2_NO in (crows[BOX_2_NO].get("conflictBoxNos") or []),
              crows[BOX_2_NO])
        oms_conflict = oms_preview(client, P_A)
        orows = {r["boxNo"]: r for r in oms_conflict.get("rows", [])}
        check("OMS预览标记冲突箱", orows[BOX_2_NO].get("conflict") is True
              and not orows[BOX_2_NO].get("boxMark"), orows[BOX_2_NO])
        check("OMS预览正常箱无冲突", orows[BOX_1_NO].get("conflict") is False
              and orows[BOX_1_NO].get("boxMark") == mark1, orows[BOX_1_NO])

        # 打印跳过冲突箱：只出箱1
        tpl_list = need(client.post("/wms/printTask/b2dBoxMarks/templates", {"planIds": [PLAN_A]}),
                        "templates-planA")
        check("命中箱唛模板", any(str(t.get("id")) == str(template_id) for t in tpl_list), tpl_list)
        conflict_prev = need(client.post("/wms/printTask/b2dBoxMarks/preview",
                                         {"planIds": [PLAN_A], "templateId": template_id}), "preview-conflict")
        labels_c = conflict_prev.get("labels", [])
        check("打印预览跳过冲突箱", len(labels_c) == 1 and labels_c[0].get("boxNo") == BOX_1_NO,
              [l.get("boxNo") for l in labels_c])

        # OMS 补填冲突箱非空值 -> 解除冲突
        clean_prev = oms_preview(client, P_A)
        crow = {r["boxNo"]: r for r in clean_prev.get("rows", [])}[BOX_2_NO]
        need(client.post("/oms/package/boxMark/save", {
            "packageIds": [P_A], "snapshot": clean_prev["snapshot"],
            "changes": [{"key": crow["key"], "boxMark": fixed}],
        }), "oms-save-conflict")
        state2b = box_state(BOX_2)
        check("OMS补填解除冲突并写入值", state2b[2] == fixed and state2b[3] is False, state2b)
        oms_after = oms_preview(client, P_A)
        orows_a = {r["boxNo"]: r for r in oms_after.get("rows", [])}
        check("冲突解除后OMS预览显示新值", orows_a[BOX_2_NO].get("conflict") is False
              and orows_a[BOX_2_NO].get("boxMark") == fixed, orows_a[BOX_2_NO])

        # 正常预览与提交打印任务
        prev = need(client.post("/wms/printTask/b2dBoxMarks/preview",
                                {"planIds": [PLAN_A], "templateId": template_id}), "preview-planA")
        labels = {l["boxNo"]: l for l in prev.get("labels", [])}
        check("打印预览两箱各一页", {BOX_1_NO, BOX_2_NO} <= set(labels), sorted(labels))
        check("条码取值实箱箱唛",
              labels[BOX_1_NO].get("barcodeValue") == mark1 and labels[BOX_2_NO].get("barcodeValue") == fixed,
              {n: labels[n].get("barcodeValue") for n in labels})
        l1 = labels[BOX_1_NO]
        texts = l1.get("packageLabelTexts") or {}
        check("加打信息包含中文字段前缀",
              texts.get("BOX_MARK") == f"实箱箱唛：{mark1}"
              and texts.get("BOX_NO") == f"箱号：{BOX_1_NO}"
              and texts.get("PACKAGE_NO") == f"包裹号：{PKG_A_NO}"
              and (texts.get("BATCH_NO") or "").startswith("批次号："),
              texts)
        expect_fail(post_device(client, "/wms/printTask/b2dBoxMarks/submit", {
            "planIds": [PLAN_A], "templateId": template_id,
            "previewRevision": prev["revision"], "copies": 100,
        }), "提交非法打印张数", "1 至 99")
        task = need(post_device(client, "/wms/printTask/b2dBoxMarks/submit", {
            "planIds": [PLAN_A], "templateId": template_id,
            "previewRevision": prev["revision"], "copies": 1,
        }), "submit-boxmark-print")
        task_id = task.get("id")
        check("提交打印箱唛任务成功", task_id is not None and task.get("businessModule") == "OUTBOUND_BOX_MARK",
              {k: task.get(k) for k in ("id", "taskNo", "businessModule", "totalCount")})
        detail = need(client.get(f"/wms/printTask/{task_id}"), "print-task-detail")
        items = detail.get("items") or []
        check("打印任务明细两箱", len(items) == 2 and {i.get("boxNo") for i in items} == {BOX_1_NO, BOX_2_NO},
              [(i.get("boxNo"), i.get("copies")) for i in items])
        check("历史任务详情保留箱号并隐藏敏感快照",
              all(i.get("boxNo") and i.get("layoutSnapshotJson") is None
                  and i.get("packageLabelTexts") is None and i.get("barcodeValue") is None
                  and i.get("packageNo") is None and i.get("outboundOrderNo") is None for i in items),
              [(i.get("boxNo"), i.get("barcodeValue")) for i in items])
    finally:
        # 停用并清理测试模板，避免影响 test 环境模板列表
        try:
            client.put("/wms/printTemplate/disable", [template_id])
            resp = client.session.delete(
                f"{chain_b2d._hexin_client.BASE_URL}/wms/printTemplate/{template_id}",
                headers=client._headers(), timeout=60,
            )
            print(f"[CLEAN] 模板 {template_id} 停用/删除 HTTP {resp.status_code}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] 清理模板失败: {exc}", flush=True)


def part_b(client) -> None:
    print("\n===== Part B 新单：包裹预填箱唛 -> 封箱继承 =====", flush=True)
    key = "T18101"
    prefill = f"T18101-PREFILL-{TS}"
    prep.STATE_FILE = workspace_scripts_dir() / f"t18101_state_{TS}.json"
    prep.BOX_PLAN[key] = {
        "label": "T18101新单(1箱)",
        "items": [(prep.SKU_MAIN, 1, 0.2)],
        "boxes": [{"suffix": "01", "spec": "small", "weight": 1.0,
                   "items": [(prep.SKU_MAIN["sysSku"], 1)]}],
    }
    state = prep.load_state()
    state.setdefault("orders", {})
    entry = state["orders"].setdefault(key, {})
    if not (entry.get("ctx") or {}).get("order_id"):
        entry["external_no"] = f"T18064{key}{TS}"
        ctx = {"external_no": entry["external_no"]}
        ctx.update(prep.create_order(client, entry["external_no"], prep.BOX_PLAN[key]["items"]))
        entry["ctx"] = ctx
        prep.save_state(state)
    ctx = entry["ctx"]
    order_status = fetch_all("hexin_oms", "select order_status from oms_order where id=%s",
                             (ctx["order_id"],))[0][0]
    if order_status == "pending_submit_approval":
        print(f"[{key}] 提交审批 {ctx['order_no']} ...", flush=True)
        chain_mod.approve_order(client, ctx)
    if not entry.get("wait_pick_done"):
        print(f"[{key}] 包裹/物流/跟踪号/转仓 ...", flush=True)
        ctx["packages"] = prep.wait_or_generate_single_package(client, ctx)
        chain_b2d.select_logistics(client, ctx)
        chain_mod.fill_tracking(client, ctx)
        chain_mod.transfer(client, ctx)
        chain_b2d.assert_wait_pick(ctx)
        entry["ctx"] = ctx
        entry["out_nos"] = [p["out_no"] for p in ctx["packages"]]
        entry["wait_pick_done"] = True
        prep.save_state(state)
    ctx = entry["ctx"]
    pkg = ctx["packages"][0]
    pkg_id = pkg["id"]
    check("新单包裹生成", bool(pkg_id), pkg)

    if entry.get("prefill_done"):
        prefill = entry["prefill"]
    else:
        prev = oms_preview(client, pkg_id)
        check("未装箱包裹预览按包裹行", len(prev.get("rows", [])) == 1
              and prev["rows"][0].get("packingId") is None
              and str(prev["rows"][0].get("key", "")).startswith("P"), prev.get("rows"))
        need(client.post("/oms/package/boxMark/save", {
            "packageIds": [pkg_id], "snapshot": prev["snapshot"],
            "changes": [{"key": prev["rows"][0]["key"], "boxMark": prefill}],
        }), "oms-save-prefill")
        saved = fetch_all("hexin_oms", "select box_mark from oms_package where id=%s", (pkg_id,))[0][0]
        check("包裹预填箱唛落库", saved == prefill, saved)
        entry["prefill"] = prefill
        entry["prefill_done"] = True
        prep.save_state(state)

    prep.pick_to_wait_check(client, key, state)
    prep.pack_batch(client, [key], state, "batch18101")
    out_no = entry["out_nos"][0]
    boxes = fetch_all(
        "hexin_wms",
        "select k.id, k.box_no, k.box_status, k.box_mark, k.box_mark_conflict from wms_packing k "
        "join wms_packing_item i on i.packing_id=k.id and i.del_flag='0' "
        "where i.outbound_order_no=%s and k.del_flag='0'",
        (out_no,),
    )
    check("封箱产生实箱", len(boxes) == 1, boxes)
    box = boxes[0]
    check("封箱继承包裹预填箱唛且无冲突", box[3] == prefill and box[4] is False,
          {"boxNo": box[1], "boxStatus": box[2], "boxMark": box[3], "conflict": box[4]})
    oms_after = oms_preview(client, pkg_id)
    check("封箱后包裹侧按箱显示继承箱唛",
          len(oms_after.get("rows", [])) == 1
          and oms_after["rows"][0].get("packingId") is not None
          and oms_after["rows"][0].get("boxMark") == prefill
          and oms_after["rows"][0].get("conflict") is False, oms_after.get("rows"))


def main() -> int:
    client = prep.new_client()
    print(f"环境: {chain_b2d._hexin_client.BASE_URL}  时间戳: {TS}", flush=True)
    failures = 0
    for name, fn in (("Part A", part_a), ("Part B", part_b)):
        try:
            fn(client)
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"[FAIL] {name}: {exc}", flush=True)
            traceback.print_exc()
    print("\n===== T-18101 test 环境复测结果 =====", flush=True)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  {detail[:160]}" if detail else ""), flush=True)
    print(f"\n通过 {sum(1 for _, ok, _ in results if ok)} / {len(results)}，失败段 {failures}", flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
