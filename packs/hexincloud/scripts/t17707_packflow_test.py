import json
import os
import subprocess
import time
import urllib.parse
import traceback

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
from _project_paths import query_script, repo_root, toolkit_python, workspace_dir

ROOT = str(repo_root())
QUERY_PY = str(query_script())
PY = str(toolkit_python())
_TMP = workspace_dir() / "browser" / "probes" / "t17707-packflow"
_TMP.mkdir(parents=True, exist_ok=True)
RESULT_FILE = str(_TMP / "t17707_packflow_results.json")
MSG = "ERP系统禁止海外仓作业"

TASKS = {
    "C": ("WOS26101501008", "898460009896230935"),
    "E": ("WOS26091401006", "887307838991527964"),
    "G": ("WOS26081001029", "874500499990103338"),
    "A": ("WOS26120210471", "915867598724509707"),
    "H": ("WOS26071001001", "863230399801929770"),
    "B": ("WOS26103101002", "904262784617963545"),
    "F": ("WOS26091401005", "887306956530937883"),
}


def sql(query, commit=False):
    args = [PY, QUERY_PY, "--env", "test", "--db", "hexin_wms", "--sql", query]
    if commit:
        args.append("--commit")
    p = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise RuntimeError("SQL failed: " + (p.stdout or "") + " " + (p.stderr or ""))
    lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip() != ""]
    if lines and "行，影响" in lines[-1]:
        lines = lines[:-1]
    return [ln.split("\t") for ln in lines]


def scalar(query):
    rows = sql(query)
    if not rows or not rows[0]:
        return None
    return rows[0][0]


def state(out_no):
    q = f"""select coalesce(o.out_status,'')||'~'||coalesce(o.source_type,'')||'~'||coalesce(o.pack_batch_no,'')||'~'||coalesce(o.pda_seal_pushed::text,'')||'~'||coalesce(o.tracking_no,'')||'~'||coalesce(o.transit_waybill_no,'')||'~'||coalesce(o.pre_allocate_ship_mode,'')||'~'||coalesce(o.return_flag,'')||'~'||coalesce(o.weighed_weight_kg::text,'')||'~'||coalesce(p.id::text,'')||'~'||coalesce(p.packing_status,'')||'~'||coalesce(p.cker_id::text,'')||'~'||coalesce(p.ck_weight::text,'')||'~'||coalesce(p.waybill_no,'')||'~'||coalesce(p.package_no,'')||'~'||coalesce(p.logistics_type_id::text,'')||'~'||coalesce((select count(distinct pk.id) from wms_packing pk join wms_packing_item pi on pi.packing_id=pk.id and pi.del_flag='0' where pk.del_flag='0' and pi.outbound_order_no=o.out_no),0)::text||'~'||coalesce((select sum(coalesce(d.ck_qty,0)) from wms_picking_detail d where d.outbound_order_no=o.out_no and d.del_flag='0'),0)::text||'~'||coalesce((select sum(coalesce(d.picked_qty,0)) from wms_picking_detail d where d.outbound_order_no=o.out_no and d.del_flag='0'),0)::text||'~'||coalesce(p.ck_end_time::text,'') from wms_order_out o join wms_picking_plan p on p.outbound_order_no=o.out_no and p.del_flag='0' where o.out_no='{out_no}' and o.del_flag='0' limit 1"""
    v = scalar(q)
    if v is None:
        raise RuntimeError("state not found " + out_no)
    parts = v.split("~")
    keys = ["out_status", "source_type", "pack_batch_no", "pda_seal_pushed", "tracking_no", "transit_waybill_no",
            "pre_allocate_ship_mode", "return_flag", "weighed_weight_kg", "plan_id", "packing_status", "cker_id",
            "ck_weight", "waybill_no", "package_no", "logistics_type_id", "box_count", "ck_qty", "picked_qty", "ck_end_time"]
    return dict(zip(keys, parts))


def boxes_for(out_no):
    q = f"""select pk.id::text||'~'||coalesce(pk.box_no,'')||'~'||coalesce(pk.box_status,'')||'~'||coalesce(pk.weight_kg::text,'')||'~'||coalesce(pi.sku_code,'')||'~'||coalesce(pi.qty::text,'')||'~'||coalesce(pk.del_flag,'') from wms_packing pk join wms_packing_item pi on pi.packing_id=pk.id and pi.del_flag='0' where pk.del_flag='0' and pi.outbound_order_no='{out_no}' order by pk.id"""
    return [dict(zip(["id", "box_no", "box_status", "weight_kg", "sku_code", "qty", "del_flag"], r)) for r in sql(q)]


def set_source(out_no, value):
    sql(f"update wms_order_out set source_type='{value}' where out_no='{out_no}' and del_flag='0'", commit=True)


def reset_from_backup(out_no):
    sql(f"""update wms_order_out o set pack_batch_no=b.pack_batch_no, packing_start_time=b.packing_start_time,
              pda_seal_pushed=b.pda_seal_pushed, pda_seal_packing_mode=b.pda_seal_packing_mode,
              pda_seal_packing_rule=b.pda_seal_packing_rule, pda_seal_pushed_by=b.pda_seal_pushed_by,
              pda_seal_pushed_at=b.pda_seal_pushed_at
              from bak_t17707_packflow_out_20261214 b where o.id=b.id and o.out_no='{out_no}';
            update wms_picking_plan p set packing_status=b.packing_status, cker_id=b.cker_id,
              ck_start_time=b.ck_start_time, ck_end_time=b.ck_end_time
              from bak_t17707_packflow_plan_20261214 b where p.id=b.id and p.outbound_order_no='{out_no}'""", commit=True)


class Api:
    def __init__(self, ctx):
        self.ctx = ctx
        self.page = ctx.page
        self.base = str(ctx.vars["BASE_URL"]).rstrip("/")
        tok = self.page.evaluate("localStorage.getItem('Admin-Token')")
        if not tok:
            raise RuntimeError("浏览器登录态不存在")
        self.token = tok
        self.client_id = None
        seen = {}

        def on_req(req):
            c = req.headers.get("clientid")
            if c:
                seen["clientid"] = c

        self.page.on("request", on_req)
        try:
            self.page.reload(wait_until="domcontentloaded")
            deadline = time.monotonic() + 15
            while "clientid" not in seen and time.monotonic() < deadline:
                self.page.wait_for_timeout(100)
        finally:
            self.page.remove_listener("request", on_req)
        self.client_id = seen.get("clientid")
        if not self.client_id:
            raise RuntimeError("未能获取 clientid")

    def call(self, method, path, body=None, params=None, multipart=None, extra_headers=None):
        if path.startswith("http"):
            url = path
        elif path.startswith("/dev-api"):
            url = self.base + path
        else:
            url = self.base + "/dev-api" + path
        if params:
            qs = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}, doseq=True)
            if qs:
                url += ("&" if "?" in url else "?") + qs
        headers = {
            "Authorization": "Bearer " + self.token,
            "Content-Language": "zh_CN",
            "clientid": self.client_id,
        }
        if extra_headers:
            headers.update(extra_headers)
        kwargs = {"method": method, "headers": headers}
        if multipart is not None:
            kwargs["multipart"] = multipart
            if body is not None:
                pass
        else:
            headers["Content-Type"] = "application/json;charset=utf-8"
            if body is not None and method not in ("GET", "HEAD"):
                kwargs["data"] = json.dumps(body, ensure_ascii=False)
        try:
            resp = self.page.request.fetch(url, **kwargs)
            status = resp.status
            try:
                payload = resp.json()
            except Exception:
                payload = {"_raw": resp.text()[:1000]}
        except Exception as ex:
            return {"status": 0, "payload": {"_error": str(ex)}, "ok": False, "msg": str(ex), "data": None}
        code = payload.get("code") if isinstance(payload, dict) else None
        ok = status == 200 and str(code) in ("0", "200", "None")
        if isinstance(payload, dict) and str(code) in ("0", "200"):
            ok = True
        msg = ""
        if isinstance(payload, dict):
            msg = str(payload.get("msg") or payload.get("message") or "")
        data = None
        if isinstance(payload, dict):
            if "data" in payload:
                data = payload.get("data")
            elif any(k in payload for k in ("rows", "total", "records")):
                data = payload
        return {"status": status, "payload": payload, "ok": ok, "msg": msg,
                "data": data}


def rows_of(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for k in ("rows", "records", "list", "items", "orders", "boxes"):
            v = data.get(k)
            if isinstance(v, list):
                return v
    return []


def result_msg(r):
    if not isinstance(r, dict):
        return ""
    msg = r.get("msg") or ""
    if not msg:
        try:
            msg = json.dumps(r.get("payload"), ensure_ascii=False)
        except Exception:
            msg = str(r.get("payload"))
    return msg


def expect_ok(r):
    if not r.get("ok"):
        raise AssertionError(f"接口失败 status={r.get('status')} msg={result_msg(r)[:600]}")
    return r


def expect_msg(r, expected=MSG):
    if r.get("ok"):
        raise AssertionError(f"接口未被拦截，返回成功: {result_msg(r)[:600]}")
    if expected not in result_msg(r):
        raise AssertionError(f"拦截原因不含[{expected}]: {result_msg(r)[:600]}")
    return r


def task_row(api, task_id):
    r = api.call("GET", "/resource/userMessage/list", params={"view": "TASK", "id": str(task_id), "pageNum": 1, "pageSize": 20})
    data = r.get("data")
    rows = rows_of(data)
    if not rows and isinstance(data, dict):
        rows = [data]
    found = None
    for row in rows:
        if isinstance(row, dict) and str(row.get("id")) == str(task_id):
            found = row
            break
    if found is None and rows:
        found = rows[0]
    return found or {}


def task_units(api, task_id):
    r = api.call("GET", f"/resource/userMessage/{task_id}/units", params={"resultFilter": "ALL", "pageNum": 1, "pageSize": 100})
    data = r.get("data")
    rows = rows_of(data)
    if not rows and isinstance(data, dict) and any(k in data for k in ("unitKey", "result", "reason")):
        rows = [data]
    return rows


def wait_task(api, task_id, timeout=45):
    deadline = time.time() + timeout
    row = {}
    while time.time() < deadline:
        row = task_row(api, task_id)
        status = str(row.get("bizStatus") or "")
        if status in ("SUCCESS", "FAILED"):
            break
        api.page.wait_for_timeout(300)
    units = task_units(api, task_id)
    return row, units


def task_id_from(r):
    data = r.get("data")
    if isinstance(data, (str, int)):
        return str(data)
    if isinstance(data, dict):
        for k in ("taskId", "id", "data"):
            if data.get(k) is not None:
                return str(data[k])
    raise AssertionError("响应中没有任务ID: " + json.dumps(r.get("payload"), ensure_ascii=False)[:500])


def err_detail(ex):
    return str(ex)[:1200]


class Runner:
    def __init__(self, ctx):
        self.ctx = ctx
        self.api = Api(ctx)
        self.results = []
        if os.path.exists(RESULT_FILE):
            try:
                with open(RESULT_FILE, "r", encoding="utf-8") as f:
                    self.results = json.load(f)
            except Exception:
                self.results = []

    def save(self):
        os.makedirs(os.path.dirname(RESULT_FILE), exist_ok=True)
        with open(RESULT_FILE, "w", encoding="utf-8") as f:
            json.dump(self.results, f, ensure_ascii=False, indent=2)

    def record(self, key, passed, detail):
        found = False
        for item in self.results:
            if item.get("key") == key:
                item["passed"] = bool(passed)
                item["detail"] = detail
                found = True
                break
        if not found:
            self.results.append({"key": key, "passed": bool(passed), "detail": detail})
        self.save()

    def check(self, key, fn):
        try:
            detail = fn()
            self.record(key, True, detail if detail is not None else "ok")
            return True
        except Exception as ex:
            self.record(key, False, err_detail(ex) + "\n" + traceback.format_exc()[-600:])
            return False

    def box_spec_id(self):
        r = self.api.call("GET", "/wms/b2dPacking/boxSpecs", params={"mineOnly": "false", "pageNum": 1, "pageSize": 50})
        rows = rows_of(r.get("data"))
        if not rows and isinstance(r.get("data"), list):
            rows = r.get("data")
        for row in rows:
            if isinstance(row, dict) and row.get("id") is not None:
                return str(row["id"])
        r2 = self.api.call("POST", "/wms/b2dPacking/boxSpec", body={"specName": "T17707测试箱规", "lengthCm": 10, "widthCm": 10, "heightCm": 10})
        data = r2.get("data")
        if isinstance(data, dict):
            for k in ("id", "boxSpecId"):
                if data.get(k) is not None:
                    return str(data[k])
        if isinstance(data, (str, int)):
            return str(data)
        raise AssertionError("没有可用箱规: " + json.dumps(r2.get("payload"), ensure_ascii=False)[:500])

    def find_task(self, task, out_no):
        if not isinstance(task, dict):
            return False
        orders = rows_of(task.get("orders")) if isinstance(task.get("orders"), list) else []
        for o in orders:
            if isinstance(o, dict) and o.get("outboundOrderNo") == out_no:
                return True
        nos = task.get("outboundOrderNos")
        if isinstance(nos, list) and out_no in [str(x) for x in nos]:
            return True
        return out_no in json.dumps(task, ensure_ascii=False)

    def phase_add(self):
        C_no, C_plan = TASKS["C"]
        E_no, E_plan = TASKS["E"]
        G_no, G_plan = TASKS["G"]
        A_no, A_plan = TASKS["A"]
        H_no, H_plan = TASKS["H"]

        def start_session():
            s = state(C_no)
            if s["packing_status"] != "BOXING":
                r = expect_ok(self.api.call("POST", "/wms/b2dPacking/start", body={"planIds": [C_plan]}))
                return {"start": r.get("msg")}
            return {"already_boxing": s["packing_status"]}
        self.check("2-domestic-start-session", start_session)

        def addable():
            r = expect_ok(self.api.call("POST", "/wms/b2dPacking/addablePlans", body={"sessionPlanIds": [C_plan]}, params={"pageNum": 1, "pageSize": 100}))
            rows = rows_of(r.get("data"))
            ids = [str(x.get("id")) for x in rows if isinstance(x, dict)]
            nos = [str(x.get("outboundOrderNo")) for x in rows if isinstance(x, dict)]
            assert E_plan in ids, f"国内候选单 {E_no} 不在加单列表，ids={ids[:10]}"
            return {"candidate_count": len(rows), "E_visible": True, "overseas_029_in_candidates": ("WOS26080501029" in nos)}
        self.check("2-domestic-addable-candidates", addable)

        session = [C_plan]

        def add_domestic():
            r = expect_ok(self.api.call("POST", "/wms/b2dPacking/addPlans", body={"sessionPlanIds": session, "addPlanIds": [E_plan]}))
            s = state(E_no)
            assert s["packing_status"] == "BOXING" and s["cker_id"] == "1" and s["pack_batch_no"] != "", f"加单后状态异常 {s}"
            session.append(E_plan)
            return {"batchNo": s["pack_batch_no"], "taskMsg": r.get("msg")}
        self.check("2-domestic-add-dialog", add_domestic)

        def scan_pick():
            r = expect_ok(self.api.call("POST", "/wms/b2dPacking/scanPickNo",
                                        body={"sessionPlanIds": session, "pickNo": "PK261031001003", "allowPackageNo": True}))
            d = r.get("data") or {}
            assert int(d.get("addedCount") or 0) >= 1, f"扫拣货单未加入 {d}"
            s = state(G_no)
            assert s["packing_status"] == "BOXING" and s["cker_id"] == "1", f"扫拣货单后状态异常 {s}"
            session.append(G_plan)
            return {"addedCount": d.get("addedCount"), "rejectedCount": d.get("rejectedCount")}
        self.check("2-domestic-scan-pick", scan_pick)

        def scan_pkg():
            r = expect_ok(self.api.call("POST", "/wms/b2dPacking/scanPickNo",
                                        body={"sessionPlanIds": session, "pickNo": "BO20261202001122", "allowPackageNo": True}))
            d = r.get("data") or {}
            assert int(d.get("addedCount") or 0) >= 1, f"扫包裹未加入 {d}"
            s = state(A_no)
            assert s["packing_status"] == "BOXING" and s["cker_id"] == "1", f"扫包裹后状态异常 {s}"
            session.append(A_plan)
            return {"addedCount": d.get("addedCount"), "rejectedCount": d.get("rejectedCount")}
        self.check("2-domestic-scan-package", scan_pkg)

        def scan_history():
            r = expect_ok(self.api.call("POST", "/wms/b2dPacking/scanPickNo",
                                        body={"sessionPlanIds": session, "pickNo": "BO20260710001011", "allowPackageNo": True}))
            d = r.get("data") or {}
            assert int(d.get("addedCount") or 0) >= 1, f"历史包裹未加入 {d}"
            s = state(H_no)
            assert s["packing_status"] == "BOXING" and s["cker_id"] == "1", f"历史包裹加入后状态异常 {s}"
            session.append(H_plan)
            return {"addedCount": d.get("addedCount"), "rejectedCount": d.get("rejectedCount")}
        self.check("2-domestic-scan-history-package", scan_history)

        overseas_no, overseas_plan = "WOS26080501029", "872742434348703779"
        before_ov = state(overseas_no)

        def ov_add():
            r = self.api.call("POST", "/wms/b2dPacking/addPlans", body={"sessionPlanIds": session, "addPlanIds": [overseas_plan]})
            expect_msg(r)
            after = state(overseas_no)
            assert after["pack_batch_no"] == before_ov["pack_batch_no"] and after["packing_status"] == before_ov["packing_status"], f"海外单被改动 {before_ov} -> {after}"
            return {"msg": result_msg(r)[:200]}
        self.check("2-overseas-add-dialog-blocked", ov_add)

        def ov_scan_pick():
            r = expect_ok(self.api.call("POST", "/wms/b2dPacking/scanPickNo",
                                        body={"sessionPlanIds": session, "pickNo": "PK260805001015", "allowPackageNo": True}))
            d = r.get("data") or {}
            assert int(d.get("addedCount") or 0) == 0, f"海外拣货单被加入 {d}"
            rejected = d.get("rejectedItems") or []
            assert any(MSG in json.dumps(x, ensure_ascii=False) for x in rejected), f"失败行无拦截原因 {d}"
            return {"rejectedItems": rejected}
        self.check("2-overseas-scan-pick-blocked", ov_scan_pick)

        def ov_scan_pkg():
            r = expect_ok(self.api.call("POST", "/wms/b2dPacking/scanPickNo",
                                        body={"sessionPlanIds": session, "pickNo": "BO20260805001039", "allowPackageNo": True}))
            d = r.get("data") or {}
            assert int(d.get("addedCount") or 0) == 0, f"海外包裹被加入 {d}"
            rejected = d.get("rejectedItems") or []
            assert any(MSG in json.dumps(x, ensure_ascii=False) for x in rejected), f"失败行无拦截原因 {d}"
            return {"rejectedItems": rejected}
        self.check("2-overseas-scan-package-blocked", ov_scan_pkg)

        def reset_h():
            reset_from_backup(H_no)
            s = state(H_no)
            assert s["pack_batch_no"] == "" and s["packing_status"] in ("", "PENDING_BOX", "None"), f"H 复位失败 {s}"
            return s
        self.check("2-cleanup-reset-H-for-next-phase", reset_h)

    def phase_old(self):
        old_no, old_plan = "WOS26080501031", "872782181867692085"
        old_box_id = "921900000000000301"

        def mine():
            r = expect_ok(self.api.call("GET", "/wms/b2dPacking/batch/mine"))
            data = r.get("data")
            rows = rows_of(data) if not isinstance(data, list) else data
            found = any(str(x.get("packBatchNo")) == "ZX2612149001" for x in rows if isinstance(x, dict))
            assert found, f"我的批次中未找到 ZX2612149001: {data}"
            return {"count": len(rows)}
        self.check("3-old-task-in-mine", mine)

        def restore():
            r = expect_ok(self.api.call("POST", "/wms/b2dPacking/batch/restore", params={"batchNo": "ZX2612149001"}))
            task = r.get("data")
            assert self.find_task(task, old_no), f"恢复任务不含旧单: {json.dumps(task, ensure_ascii=False)[:500]}"
            bx = [b for b in rows_of(task.get("boxes")) if isinstance(b, dict) and b.get("boxNo") == "T17707-FLOW-BOX3"]
            assert bx, f"恢复任务不含旧箱: {json.dumps(task, ensure_ascii=False)[:800]}"
            return {"boxNo": bx[0].get("boxNo"), "boxStatus": bx[0].get("boxStatus")}
        self.check("3-old-task-restore-view", restore)

        before_boxes = boxes_for(old_no)

        def append_selected():
            r = self.api.call("POST", "/wms/b2dPacking/addPlans",
                              body={"sessionPlanIds": [old_plan], "addPlanIds": ["911144686750756906"]})
            expect_msg(r)
            after = boxes_for(old_no)
            assert after == before_boxes, f"旧任务箱明细变化 {before_boxes} -> {after}"
            assert state("WOS26111901248")["pack_batch_no"] == "", "国内单被加入旧任务"
            return {"msg": result_msg(r)[:200]}
        self.check("3-old-task-add-blocked", append_selected)

        def scan_add():
            r = self.api.call("POST", "/wms/b2dPacking/scanPickNo",
                              body={"sessionPlanIds": [old_plan], "pickNo": "PK261119001240", "allowPackageNo": False})
            expect_msg(r)
            assert boxes_for(old_no) == before_boxes, "旧任务箱明细变化"
            return {"msg": result_msg(r)[:200]}
        self.check("3-old-task-scan-blocked", scan_add)

        spec_id = None

        def get_spec():
            nonlocal spec_id
            spec_id = self.box_spec_id()
            return {"spec_id": spec_id}
        self.check("3-get-box-spec", get_spec)

        def write_blocked():
            payload = {"planIds": [old_plan], "boxNoSuffix": "09", "boxSpecId": spec_id, "weightKg": 1,
                       "items": [{"outboundOrderNo": old_no, "skuCode": "MT220075-WH1-3XL", "qty": 1}]}
            checks = {}
            r1 = self.api.call("POST", "/wms/b2dPacking/createBox", body=payload)
            expect_msg(r1)
            checks["createBox"] = result_msg(r1)[:160]
            r2 = self.api.call("POST", "/wms/b2dPacking/saveDraft", body=payload)
            expect_msg(r2)
            checks["saveDraft"] = result_msg(r2)[:160]
            r3 = self.api.call("POST", "/wms/b2dPacking/seal", body={"planIds": [old_plan]})
            expect_msg(r3)
            checks["seal"] = result_msg(r3)[:160]
            r4 = self.api.call("POST", f"/wms/b2dPacking/unbox/{old_box_id}", body={"planIds": [old_plan]})
            expect_msg(r4)
            checks["unbox"] = result_msg(r4)[:160]
            assert boxes_for(old_no) == before_boxes, "旧任务箱明细被改动"
            return checks
        self.check("4-overseas-old-task-write-unbox-blocked", write_blocked)

        F_no, F_plan = TASKS["F"]

        def domestic_maint():
            r = expect_ok(self.api.call("POST", "/wms/b2dPacking/start", body={"planIds": [F_plan]}))
            wb = expect_ok(self.api.call("POST", "/wms/b2dPacking/workbench", body={"planIds": [F_plan]}))
            task = wb.get("data") or {}
            return {"start": r.get("msg"), "boxNoPrefix": task.get("boxNoPrefix"), "suffixLen": task.get("boxNoSuffixLength"),
                    "pdaStockingSource": task.get("pdaStockingSource")}
        self.check("4-domestic-start", domestic_maint)

        box_id = None

        def create_dom():
            nonlocal box_id
            payload = {"planIds": [F_plan], "boxNoSuffix": "01", "boxSpecId": spec_id, "weightKg": 0.5,
                       "items": [{"outboundOrderNo": F_no, "skuCode": "MT190112-BK1-L2", "qty": 1}]}
            r = expect_ok(self.api.call("POST", "/wms/b2dPacking/createBox", body=payload))
            bx = boxes_for(F_no)
            assert len(bx) == 1 and bx[0]["qty"] == "1" and bx[0]["box_status"] in ("BOXING", "CREATED"), f"新建箱结果异常 {bx}"
            box_id = bx[0]["id"]
            return bx[0]
        self.check("4-domestic-create-box", create_dom)

        def save_dom():
            bx = boxes_for(F_no)
            assert len(bx) == 1, f"箱数量异常 {bx}"
            payload = {"planIds": [F_plan], "packingId": box_id, "boxNo": bx[0]["box_no"], "boxNoSuffix": "01",
                       "boxSpecId": spec_id, "weightKg": 0.6, "items": []}
            expect_ok(self.api.call("POST", "/wms/b2dPacking/createBox", body=payload))
            after = boxes_for(F_no)
            assert len(after) == 1 and abs(float(after[0]["weight_kg"]) - 0.6) < 0.001, f"保存箱重量未更新 {after}"
            return after[0]
        self.check("4-domestic-save-box", save_dom)

        def unbox_dom():
            expect_ok(self.api.call("POST", f"/wms/b2dPacking/unbox/{box_id}", body={"planIds": [F_plan]}))
            after = boxes_for(F_no)
            assert len(after) == 0, f"拆箱后仍有箱 {after}"
            return {"remaining_boxes": 0, "state": state(F_no)}
        self.check("4-domestic-unbox", unbox_dom)

        def seal_dom():
            payload = {"planIds": [F_plan], "boxNoSuffix": "02", "boxSpecId": spec_id, "weightKg": 0.6,
                       "items": [{"outboundOrderNo": F_no, "skuCode": "MT190112-BK1-L2", "qty": 1}]}
            expect_ok(self.api.call("POST", "/wms/b2dPacking/createBox", body=payload))
            expect_ok(self.api.call("POST", "/wms/b2dPacking/seal", body={"planIds": [F_plan]}))
            bx = boxes_for(F_no)
            assert len(bx) == 1 and bx[0]["box_status"] == "BOXED", f"封箱后箱状态异常 {bx}"
            s = state(F_no)
            return {"box": bx[0], "packing_status": s["packing_status"], "out_status": s["out_status"]}
        self.check("4-domestic-seal", seal_dom)

    def phase_clear(self):
        # domestic clear
        plan_id, out_no = "910804175510814811", "WOS26111801015"

        def preview_clear():
            r = expect_ok(self.api.call("POST", "/wms/pickingPlan/clearProcessing/preview",
                                        body={"planIds": [plan_id], "outboundCategory": "B2D", "resultFilter": "ALL", "pageNum": 1, "pageSize": 20}))
            d = r.get("data") or {}
            assert int(d.get("successCount") or 0) >= 1 and int(d.get("failCount") or 0) == 0, f"预览失败 {d}"
            return {"successCount": d.get("successCount"), "failCount": d.get("failCount")}
        self.check("6-domestic-clear-preview", preview_clear)

        def submit_clear():
            r = expect_ok(self.api.call("POST", "/wms/pickingPlan/clearProcessing",
                                        body={"planIds": [plan_id], "outboundCategory": "B2D"}))
            tid = task_id_from(r)
            row, units = wait_task(self.api, tid)
            s = state(out_no)
            assert s["box_count"] == "0" and s["pack_batch_no"] == "", f"清空后仍存在箱/批次 {s}"
            assert str(row.get("bizStatus")) in ("SUCCESS", "FAILED"), f"任务未终态 {row}"
            return {"task": row, "units": units, "state": s}
        self.check("6-domestic-clear-submit", submit_clear)

        # overseas clear
        ov_plan, ov_no = "911144903172648966", "WOS26111901252"
        before_ov = state(ov_no)
        before_ov_boxes = boxes_for(ov_no)

        def preview_ov_clear():
            r = expect_ok(self.api.call("POST", "/wms/pickingPlan/clearProcessing/preview",
                                        body={"planIds": [ov_plan], "outboundCategory": "B2D", "resultFilter": "ALL", "pageNum": 1, "pageSize": 20}))
            d = r.get("data") or {}
            return {"preview": {"successCount": d.get("successCount"), "failCount": d.get("failCount")}}
        self.check("6-overseas-clear-preview", preview_ov_clear)

        def submit_ov_clear():
            set_source(ov_no, "OVERSEAS_WMS")
            try:
                r = expect_ok(self.api.call("POST", "/wms/pickingPlan/clearProcessing",
                                            body={"planIds": [ov_plan], "outboundCategory": "B2D"}))
                tid = task_id_from(r)
                row, units = wait_task(self.api, tid)
                all_text = json.dumps(units, ensure_ascii=False) + json.dumps(row, ensure_ascii=False)
                assert MSG in all_text, f"后台失败行无拦截原因 units={units} row={row}"
                after = state(ov_no)
                after_boxes = boxes_for(ov_no)
                assert after_boxes == before_ov_boxes, f"海外清空改动了箱 {before_ov_boxes} -> {after_boxes}"
                assert after["pack_batch_no"] == before_ov["pack_batch_no"], f"海外清空改动批次 {before_ov} -> {after}"
                return {"task": row, "units": units, "state": after}
            finally:
                set_source(ov_no, "")
        self.check("6-overseas-clear-submit-blocked", submit_ov_clear)

        # domestic rollback
        rb_plan, rb_no = "911144794691170399", "WOS26111901250"

        def rollback_dom():
            before = state(rb_no)
            pv = expect_ok(self.api.call("POST", "/wms/pickingPlan/returnRollback/preview",
                                         body={"planIds": [rb_plan], "outboundCategory": "B2D"}))
            r = expect_ok(self.api.call("POST", "/wms/pickingPlan/returnRollback",
                                        body={"planIds": [rb_plan], "outboundCategory": "B2D"}))
            after = state(rb_no)
            changed = before != after
            assert changed, f"回退后状态未变化 before={before} after={after}"
            return {"preview": pv.get("data"), "result": r.get("data"), "before": before, "after": after}
        self.check("6-domestic-rollback", rollback_dom)

        rb_ov_plan, rb_ov_no = "911144849003212865", "WOS26111901251"

        def rollback_ov():
            before = state(rb_ov_no)
            pv = self.api.call("POST", "/wms/pickingPlan/returnRollback/preview",
                               body={"planIds": [rb_ov_plan], "outboundCategory": "B2D"})
            r = self.api.call("POST", "/wms/pickingPlan/returnRollback",
                              body={"planIds": [rb_ov_plan], "outboundCategory": "B2D"})
            expect_msg(r)
            after = state(rb_ov_no)
            assert after == before, f"海外回退被改动 {before} -> {after}"
            return {"preview": pv.get("data"), "msg": result_msg(r)[:200], "before": before, "after": after}
        self.check("6-overseas-rollback-blocked", rollback_ov)

        # package reject
        rj_plan, rj_no = "920260441081622531", "WOS26121401742"

        def package_reject():
            before = state(rj_no)
            r = expect_ok(self.api.call("POST", "/wms/pickingPlan/packageReject", body={"planIds": [rj_plan]}))
            tid = task_id_from(r)
            row, units = wait_task(self.api, tid)
            after = state(rj_no)
            return {"task": row, "units": units, "before": before, "after": after}
        self.check("6-domestic-package-reject", package_reject)

        def hidden_wait_pick():
            r = expect_ok(self.api.call("GET", "/wms/pickingPlan/list",
                                        params={"outboundCategory": "B2D", "outboundStatus": "WAIT_PICK",
                                                "outboundOrderNo": "HD261214000050", "processingRequired": "false",
                                                "pageNum": 1, "pageSize": 20}))
            d = r.get("data") or {}
            rows = rows_of(d)
            assert len(rows) == 0 and int(d.get("total") or 0) == 0, f"海外待拣货单未隐藏 {d}"
            return {"total": d.get("total")}
        self.check("6-overseas-wait-pick-hidden", hidden_wait_pick)

    def _split_once(self, key, out_no, plan_id, clear):
        def run():
            before = state(out_no)
            pv = expect_ok(self.api.call("POST", "/wms/pickingPlan/b2dSplit/preview", body={"planId": str(plan_id)}))
            p = pv.get("data") or {}
            skus = p.get("skus") or []
            if not skus:
                raise AssertionError("预览无 SKU 行: " + json.dumps(p, ensure_ascii=False)[:800])
            has_logistics = bool(p.get("hasLogistics"))
            pkg1, pkg2 = [], []
            total1 = total2 = 0
            for line in skus:
                sku = line.get("sku")
                qty = int(line.get("qty") or 0)
                q1 = qty // 2
                q2 = qty - q1
                if q1 > 0:
                    pkg1.append({"sku": sku, "qty": q1}); total1 += q1
                if q2 > 0:
                    pkg2.append({"sku": sku, "qty": q2}); total2 += q2
            if total2 == 0:
                # move one from pkg1 to pkg2
                if pkg1 and pkg1[0]["qty"] > 1:
                    pkg1[0]["qty"] -= 1
                    pkg2.append({"sku": pkg1[0]["sku"], "qty": 1})
                    total1 -= 1; total2 += 1
                else:
                    raise AssertionError("该单无法拆成两个非空包裹: " + json.dumps(skus, ensure_ascii=False))
            if clear:
                expect_ok(self.api.call("POST", "/wms/pickingPlan/b2dSplit/clearLogistics", body={"planId": str(plan_id)}))
                pv2 = expect_ok(self.api.call("POST", "/wms/pickingPlan/b2dSplit/preview", body={"planId": str(plan_id)}))
                p2 = pv2.get("data") or {}
                choice = "是" if has_logistics else "无物流直拆"
                if not has_logistics:
                    clear = False
                else:
                    assert not p2.get("hasLogistics"), f"清空物流后预览仍显示有物流: {p2}"
            else:
                choice = "否" if has_logistics else "无物流直拆"
            body = {"planId": str(plan_id), "dimension": "SKU", "logisticsCleared": choice,
                    "packages": [{"skus": pkg1}, {"skus": pkg2}]}
            r = expect_ok(self.api.call("POST", "/wms/pickingPlan/b2dSplit/submit", body=body))
            d = r.get("data") or {}
            after = state(out_no)
            return {"before": before, "after": after, "preview": p, "result": d, "choice": choice}
        self.check(key, run)

    def phase_split(self):
        self._split_once("7-domestic-split-waitpick-normal", "WOS26121401745", "920260646803845167", False)
        self._split_once("7-domestic-split-waitpick-clear-logistics", "WOS26121401733", "920259913010360391", True)
        self._split_once("7-domestic-split-waitcheck-normal", "WOS26111901249", "911144740228132956", False)
        self._split_once("7-domestic-split-waitcheck-clear-logistics", "WOS26111901011", "911095681454903359", True)
        self._split_once("7-domestic-split-sealed-normal", "WOS26121301481", "919843545924382744", False)
        self._split_once("7-domestic-split-sealed-clear-logistics", "WOS26121301540", "919864085158481928", True)
        self._split_once("7-overseas-split", "WOS26090401105", "883538084497596445", True)

    def phase_logistics(self):
        # helper for overseas blocked action; ensure source flip and restore
        ov_no, ov_plan_id = "WOS26120801536", "917981504649441295"
        dom1_no, dom1_plan = "WOS26120801421", "917950270271623226"
        dom2_no, dom2_plan = "WOS26120801422", "917950273023086609"
        dom3_no, dom3_plan = "WOS26120801423", "917950275413839962"
        dom4_no, dom4_plan = "WOS26120801424", "917950277842341958"

        # domestic logistics method update + fetch tracking
        def dom_update_logistics():
            cands = self.api.call("GET", "/wms/pickingPlan/b2d/logisticsCandidates", params={"planId": dom1_plan})
            cand_rows = rows_of(cands.get("data"))
            if not cand_rows and isinstance(cands.get("data"), list):
                cand_rows = cands.get("data")
            cur = state(dom1_no)
            ids = [str(x.get("id") or x.get("logisticsTypeId")) for x in cand_rows if isinstance(x, dict)]
            target = next((x for x in ids if x != cur["logistics_type_id"]), cur["logistics_type_id"])
            body = {"planId": dom1_plan, "logisticsTypeId": target, "trackingNo": cur["tracking_no"]}
            r = expect_ok(self.api.call("PUT", "/wms/pickingPlan/b2dLogistics", body=body))
            return {"candidate_count": len(cand_rows), "target_type": target, "result": r.get("data"), "before": cur, "after": state(dom1_no)}
        self.check("8-domestic-update-logistics", dom_update_logistics)

        def dom_tracking_no():
            cur = state(dom1_no)
            r = self.api.call("POST", "/wms/pickingPlan/b2d/trackingNo",
                              body={"planId": dom1_plan, "logisticsTypeId": cur["logistics_type_id"]})
            return {"ok": r.get("ok"), "msg": result_msg(r)[:400], "data": r.get("data")}
        self.check("8-domestic-fetch-tracking-no", dom_tracking_no)

        def dom_label():
            r = self.api.call("POST", "/wms/pickingPlan/b2d/logisticsLabel", body={"planId": dom2_plan})
            return {"ok": r.get("ok"), "msg": result_msg(r)[:400], "data": r.get("data")}
        self.check("8-domestic-fetch-label", dom_label)

        def dom_fill_logistics():
            r = expect_ok(self.api.call("PUT", "/wms/pickingPlan/b2d/fillLogistics",
                                        body={"planId": dom3_plan, "logisticsTypeId": state(dom3_no)["logistics_type_id"],
                                              "trackingNo": "T17707DOM3", "labelSource": "NO_NEED"}))
            after = state(dom3_no)
            assert after["tracking_no"] == "T17707DOM3", f"填写物流未写入跟踪号 {after}"
            return {"result": r.get("data"), "tracking": after["tracking_no"]}
        self.check("8-domestic-fill-logistics", dom_fill_logistics)

        def dom_batch_fill():
            lt = state(dom4_no)["logistics_type_id"]
            r = expect_ok(self.api.call("POST", "/wms/pickingPlan/b2d/fillLogistics/batch",
                                        body={"planIds": [dom4_plan], "logisticsTypeId": lt,
                                              "trackingNo": "T17707DOMBATCH", "labelSource": "NO_NEED"}))
            d = r.get("data") or {}
            after = state(dom4_no)
            assert after["tracking_no"] == "T17707DOMBATCH", f"批量填写物流未写入 {after}"
            return {"result": d, "tracking": after["tracking_no"]}
        self.check("8-domestic-batch-fill-logistics", dom_batch_fill)

        def dom_batch_label():
            r = self.api.call("POST", "/wms/pickingPlan/b2d/logisticsLabel/batch", body={"planIds": [dom1_plan, dom2_plan]})
            return {"ok": r.get("ok"), "msg": result_msg(r)[:400], "data": r.get("data")}
        self.check("8-domestic-batch-fetch-label", dom_batch_label)

        def dom_transit():
            svc = expect_ok(self.api.call("GET", "/wms/pickingPlan/b2dTransit/services"))
            rows = svc.get("data") if isinstance(svc.get("data"), list) else rows_of(svc.get("data"))
            assert rows, f"无中转服务商 {svc.get('data')}"
            sid = str(rows[0].get("id"))
            r = expect_ok(self.api.call("POST", "/wms/pickingPlan/b2dTransit",
                                        body={"planIds": [dom3_plan], "transitServiceId": sid, "transitWaybillNo": "T17707TRANSIT"}))
            after = state(dom3_no)
            assert after["transit_waybill_no"] == "T17707TRANSIT", f"中转运单未保存 {after}"
            return {"service": rows[0], "after": after}
        self.check("8-domestic-transit", dom_transit)

        def dom_remark_single():
            r = expect_ok(self.api.call("POST", f"/wms/pickingPlan/{dom2_plan}/stockRemark", body={"content": "T17707单行备注"}))
            rows = rows_of(self.api.call("GET", f"/wms/pickingPlan/{dom2_plan}/stockRemarks").get("data"))
            assert any("T17707单行备注" in json.dumps(x, ensure_ascii=False) for x in rows), f"单行备注未落库 {rows}"
            return {"result": r.get("data")}
        self.check("8-domestic-stock-remark", dom_remark_single)

        def dom_remark_batch():
            r = expect_ok(self.api.call("POST", "/wms/pickingPlan/stockRemark/batch",
                                        body={"planIds": [dom1_plan, dom2_plan], "content": "T17707批量备注"}))
            d = r.get("data") or {}
            assert int(d.get("successCount") or 0) >= 2 and int(d.get("failCount") or 0) == 0, f"批量备注结果异常 {d}"
            return {"result": d}
        self.check("8-domestic-batch-stock-remark", dom_remark_batch)

        def dom_preallocate():
            cur = self.api.call("GET", "/wms/pickingPlan/preAllocateShipMode", params={"outNo": dom4_no})
            r = expect_ok(self.api.call("POST", "/wms/pickingPlan/preAllocateShipMode",
                                        body={"outNo": dom4_no, "preAllocateShipMode": "PRE_ALLOC"}))
            after = state(dom4_no)
            assert after["pre_allocate_ship_mode"] == "PRE_ALLOC", f"预配模式未修改 {after}"
            return {"context": cur.get("data"), "after": after["pre_allocate_ship_mode"]}
        self.check("8-domestic-preallocate-mode", dom_preallocate)

        def dom_weight_recheck():
            scan = expect_ok(self.api.call("POST", "/wms/weightRecheck/scan",
                                           body={"warehouseId": "565", "trackingNo": "test911457726012542990", "mode": "B2D"}))
            d = scan.get("data") or {}
            orders = d.get("orders") or []
            assert orders, f"重量复核未扫到单据 {d}"
            o = orders[0]
            order_id = str(o.get("orderId"))
            weight = float(o.get("systemWeightKg") or o.get("currentWeightKg") or 0)
            if weight <= 0:
                weight = 0.88
            sub = self.api.call("POST", "/wms/weightRecheck/submit",
                                body={"orderId": order_id, "mode": "B2D", "weightKg": weight,
                                      "limit2kg": False, "compareWeight": False, "goodsWeight": False, "confirmed": True})
            return {"scan": {"outNo": o.get("outNo"), "weight": weight}, "submit_ok": sub.get("ok"),
                    "submit_msg": result_msg(sub)[:400], "submit_data": sub.get("data")}
        self.check("8-domestic-weight-recheck", dom_weight_recheck)

        def dom_edit_weight():
            before = state(dom3_no)
            r = expect_ok(self.api.call("POST", "/wms/pickingPlan/checkWeight",
                                        body={"outboundOrderNos": [dom3_no], "weightKg": 3.2}))
            after = state(dom3_no)
            assert after["ck_weight"] != before["ck_weight"] or after["ck_weight"].startswith("3.2"), f"重量未更新 {before} -> {after}"
            return {"result": r.get("data"), "before_weight": before["ck_weight"], "after_weight": after["ck_weight"]}
        self.check("8-domestic-edit-weight", dom_edit_weight)

        def dom_import_weight():
            set_source(ov_no, "OVERSEAS_WMS")
            try:
                xlsx = str(_TMP / "t17707_weight_import.xlsx")
                with open(xlsx, "rb") as f:
                    content = f.read()
                r = self.api.call("POST", "/wms/pickingPlan/checkWeight/import",
                                  multipart={"file": {"name": "t17707_weight_import.xlsx",
                                                      "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                                      "buffer": content}})
                expect_ok(r)
                d = r.get("data") or {}
                failures = d.get("failures") or []
                assert int(d.get("successCount") or 0) >= 1, f"导入国内行未成功 {d}"
                assert any("WOS26120801536" in json.dumps(x, ensure_ascii=False) and MSG in json.dumps(x, ensure_ascii=False)
                           for x in failures), f"导入海外失败行原因不符 {d}"
                after_ov = state(ov_no)
                return {"result": d, "overseas_weight_after": after_ov["ck_weight"]}
            finally:
                set_source(ov_no, "")
        self.check("8-domestic-import-weight-with-overseas-fail-row", dom_import_weight)

        # overseas blocked actions
        before_ov = state(ov_no)

        def ov_actions():
            set_source(ov_no, "OVERSEAS_WMS")
            try:
                checks = {}
                cur = state(ov_no)
                # update logistics
                r = self.api.call("PUT", "/wms/pickingPlan/b2dLogistics",
                                  body={"planId": ov_plan_id, "logisticsTypeId": cur["logistics_type_id"], "trackingNo": cur["tracking_no"]})
                expect_msg(r); checks["updateLogistics"] = result_msg(r)[:100]
                # fetch tracking no
                r = self.api.call("POST", "/wms/pickingPlan/b2d/trackingNo",
                                  body={"planId": ov_plan_id, "logisticsTypeId": cur["logistics_type_id"]})
                expect_msg(r); checks["trackingNo"] = result_msg(r)[:100]
                # single label
                r = self.api.call("POST", "/wms/pickingPlan/b2d/logisticsLabel", body={"planId": ov_plan_id})
                expect_msg(r); checks["logisticsLabel"] = result_msg(r)[:100]
                # batch label
                r = self.api.call("POST", "/wms/pickingPlan/b2d/logisticsLabel/batch", body={"planIds": [ov_plan_id]})
                # batch label may return per-row failure rather than error; accept either if failure item reason contains MSG
                txt = result_msg(r)
                if r.get("ok"):
                    assert MSG in json.dumps(r.get("data"), ensure_ascii=False), f"批量面单未拦截 {r.get('data')}"
                    checks["batchLabel"] = "per-row fail"
                else:
                    expect_msg(r); checks["batchLabel"] = txt[:100]
                # fill logistics single
                r = self.api.call("PUT", "/wms/pickingPlan/b2d/fillLogistics",
                                  body={"planId": ov_plan_id, "logisticsTypeId": cur["logistics_type_id"],
                                        "trackingNo": cur["tracking_no"], "labelSource": "NO_NEED"})
                expect_msg(r); checks["fillLogistics"] = result_msg(r)[:100]
                # fill logistics batch
                r = self.api.call("POST", "/wms/pickingPlan/b2d/fillLogistics/batch",
                                  body={"planIds": [ov_plan_id], "logisticsTypeId": cur["logistics_type_id"],
                                        "trackingNo": cur["tracking_no"], "labelSource": "NO_NEED"})
                if r.get("ok"):
                    assert MSG in json.dumps(r.get("data"), ensure_ascii=False), f"批量填写未拦截 {r.get('data')}"
                    checks["batchFill"] = "per-row fail"
                else:
                    expect_msg(r); checks["batchFill"] = result_msg(r)[:100]
                # transit
                svc = expect_ok(self.api.call("GET", "/wms/pickingPlan/b2dTransit/services"))
                svc_rows = svc.get("data") if isinstance(svc.get("data"), list) else rows_of(svc.get("data"))
                sid = str(svc_rows[0].get("id"))
                r = self.api.call("POST", "/wms/pickingPlan/b2dTransit",
                                  body={"planIds": [ov_plan_id], "transitServiceId": sid, "transitWaybillNo": "T17707OVTRANSIT"})
                expect_msg(r); checks["transit"] = result_msg(r)[:100]
                # stock remark single
                r = self.api.call("POST", f"/wms/pickingPlan/{ov_plan_id}/stockRemark", body={"content": "T17707OV备注"})
                expect_msg(r); checks["stockRemark"] = result_msg(r)[:100]
                # stock remark batch
                r = self.api.call("POST", "/wms/pickingPlan/stockRemark/batch",
                                  body={"planIds": [ov_plan_id], "content": "T17707OV批量备注"})
                if r.get("ok"):
                    assert MSG in json.dumps(r.get("data"), ensure_ascii=False), f"批量备注未拦截 {r.get('data')}"
                    checks["batchRemark"] = "per-row fail"
                else:
                    expect_msg(r); checks["batchRemark"] = result_msg(r)[:100]
                # edit weight
                r = self.api.call("POST", "/wms/pickingPlan/checkWeight",
                                  body={"outboundOrderNos": [ov_no], "weightKg": 2.0})
                if r.get("ok"):
                    d = r.get("data") or {}
                    assert int(d.get("failCount") or 0) >= 1 and MSG in json.dumps(d, ensure_ascii=False), f"编辑重量未拦截 {d}"
                    checks["editWeight"] = "fail row"
                else:
                    expect_msg(r); checks["editWeight"] = result_msg(r)[:100]
                # preallocate
                r = self.api.call("POST", "/wms/pickingPlan/preAllocateShipMode",
                                  body={"outNo": ov_no, "preAllocateShipMode": "PRE_ALLOC"})
                expect_msg(r); checks["preAllocate"] = result_msg(r)[:100]
                # weight recheck scan (scan should find, submit should reject)
                scan = self.api.call("POST", "/wms/weightRecheck/scan",
                                     body={"warehouseId": "565", "trackingNo": "812730819023123", "mode": "B2D"})
                expect_ok(scan)
                sd = scan.get("data") or {}
                orders = sd.get("orders") or []
                assert orders, f"重量复核扫描未查到海外单 {sd}"
                oid = str(orders[0].get("orderId"))
                sub = self.api.call("POST", "/wms/weightRecheck/submit",
                                    body={"orderId": oid, "mode": "B2D", "weightKg": 2.0,
                                          "limit2kg": False, "compareWeight": False, "goodsWeight": False, "confirmed": True})
                expect_msg(sub)
                checks["weightRecheckScanFound"] = orders[0].get("outNo")
                checks["weightRecheckSubmit"] = result_msg(sub)[:100]
                after = state(ov_no)
                # compare key fields preserved
                for k in ("tracking_no", "transit_waybill_no", "pre_allocate_ship_mode", "ck_weight", "waybill_no"):
                    assert after[k] == before_ov[k], f"海外字段被改动 {k}: {before_ov[k]} -> {after[k]}"
                return checks
            finally:
                set_source(ov_no, "")
        self.check("8-overseas-logistics-weight-blocked", ov_actions)

        # batch mixed domestic + overseas (fill logistics/remark)
        def mixed_batch():
            set_source(ov_no, "OVERSEAS_WMS")
            try:
                checks = {}
                # ensure domestic row has type 27 same as overseas? check states
                dcur = state(dom2_no)
                otype = state(ov_no)["logistics_type_id"]
                # If types differ, batch validate will fail with mixed logistics; still use same type for test by choosing a domestic with type 27 (dom2 is 27) and overseas 27
                r = self.api.call("POST", "/wms/pickingPlan/b2d/fillLogistics/batch",
                                  body={"planIds": [dom2_plan, ov_plan_id], "logisticsTypeId": dcur["logistics_type_id"],
                                        "trackingNo": "T17707MIXBATCH", "labelSource": "NO_NEED"})
                if r.get("ok"):
                    d = r.get("data") or {}
                    assert int(d.get("successCount") or 0) >= 1 and int(d.get("failCount") or 0) >= 1, f"混合批填写结果异常 {d}"
                    assert MSG in json.dumps(d, ensure_ascii=False), f"混合批失败行无原因 {d}"
                    checks["mixedFill"] = d
                else:
                    expect_msg(r); checks["mixedFill"] = result_msg(r)[:150]
                r2 = self.api.call("POST", "/wms/pickingPlan/stockRemark/batch",
                                   body={"planIds": [dom2_plan, ov_plan_id], "content": "T17707MIXREMARK"})
                if r2.get("ok"):
                    d2 = r2.get("data") or {}
                    assert int(d2.get("successCount") or 0) >= 1 and int(d2.get("failCount") or 0) >= 1, f"混合批备注结果异常 {d2}"
                    assert MSG in json.dumps(d2, ensure_ascii=False), f"混合批备注失败行无原因 {d2}"
                    checks["mixedRemark"] = d2
                else:
                    expect_msg(r2); checks["mixedRemark"] = result_msg(r2)[:150]
                return checks
            finally:
                set_source(ov_no, "")
        self.check("8-overseas-mixed-batch-fail-rows", mixed_batch)

    def phase_debug(self):
        out = {}
        for tab, no in [("WAIT_PICK", "WOT26120701031"), ("WAIT_PICK", "WOT26120501029"), ("PICKING", "WOT26121201006"), ("PICKING", "WOT26120501016")]:
            r = self.api.call("GET", "/wms/pickingPlan/list", params={"outboundCategory": "TRANSFER", "outboundStatus": tab, "outboundOrderNo": no, "pageNum": 1, "pageSize": 20})
            rows = rows_of(r.get("data"))
            out[tab + ":" + no] = {"ok": r.get("ok"), "total": (r.get("data") or {}).get("total"), "found": len(rows),
                "row": None if not rows else {k: rows[0].get(k) for k in ["id","outboundOrderNo","outboundStatus","shippingMode","warehouseId","picker","pickingOrderNo","productSku","documentQty"]}}
        with open(str(_TMP / "t17707_debug.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        return out

    def run(self, phase):
        mapping = {
            "add": self.phase_add,
            "old": self.phase_old,
            "clear": self.phase_clear,
            "split": self.phase_split,
            "logistics": self.phase_logistics,
            "debug": self.phase_debug,
        }
        if phase not in mapping:
            raise RuntimeError("unknown phase " + str(phase))
        mapping[phase]()
        return {"phase": phase, "results": self.results}


def run(ctx):
    runner = Runner(ctx)
    phase = ctx.vars.get("phase") if hasattr(ctx.vars, "get") else ctx.vars["phase"]
    phase = phase or "add"
    runner.run(phase)
    failed = [x for x in runner.results if not x.get("passed")]
    return {"phase": phase, "total": len(runner.results), "failed": len(failed),
            "failed_keys": [x.get("key") for x in failed]}
