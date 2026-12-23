"""T-17707 independent test probe (read-only)."""
import json
import os
import time
from pathlib import Path
from urllib.parse import urlsplit
import sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir

OUT_DIR = str(workspace_dir() / "browser" / "probes")


def _sanitize(value):
    if isinstance(value, str):
        if "eyJ" in value and value.count(".") >= 2:
            return "<redacted-token-like>"
        return value
    return value


class Harness:
    def __init__(self, ctx):
        self.ctx = ctx
        self.page = ctx.page
        self.base = str(ctx.vars["BASE_URL"]).rstrip("/")
        self.token = self.page.evaluate("localStorage.getItem('Admin-Token')")
        assert self.token, "no login token"
        self.client_id = None
        self._capture_client_id()
        self.net = []
        self.page.on("response", self._on_response)

    def _capture_client_id(self):
        seen = {}

        def on_req(req):
            cid = req.headers.get("clientid")
            if cid and "clientid" not in seen:
                seen["clientid"] = cid

        self.page.on("request", on_req)
        try:
            self.page.goto(self.base + "/index", wait_until="domcontentloaded")
            deadline = time.monotonic() + 15
            while "clientid" not in seen and time.monotonic() < deadline:
                self.page.wait_for_timeout(100)
        finally:
            self.page.remove_listener("request", on_req)
        self.client_id = seen.get("clientid")
        assert self.client_id, "no clientid captured"

    def headers(self):
        return {
            "Authorization": "Bearer " + self.token,
            "Content-Type": "application/json;charset=utf-8",
            "Content-Language": "zh_CN",
            "clientid": self.client_id,
        }

    def api(self, method, path, body=None, params=None):
        url = self.base + "/dev-api" + (path if path.startswith("/") else "/" + path)
        kwargs = {"headers": self.headers()}
        if params:
            kwargs["params"] = {k: (str(v).lower() if isinstance(v, bool) else v) for k, v in params.items() if v is not None}
        if body is not None:
            kwargs["data"] = json.dumps(body, ensure_ascii=False)
        started = time.perf_counter()
        resp = self.page.request.fetch(url, method=method, **kwargs)
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        text = resp.text()
        try:
            payload = resp.json()
        except Exception:
            payload = {"_raw": text[:1000]}
        return {
            "http": resp.status,
            "elapsed_ms": elapsed,
            "code": payload.get("code") if isinstance(payload, dict) else None,
            "msg": _sanitize(payload.get("msg")) if isinstance(payload, dict) else None,
            "payload": payload,
        }

    def _on_response(self, response):
        try:
            path = urlsplit(response.url).path
            req = response.request
            self.net.append({
                "method": req.method,
                "path": path,
                "status": response.status,
                "query": urlsplit(response.url).query,
            })
        except Exception:
            pass

    def clear_net(self):
        self.net = []

    def goto_and_wait(self, path, response_paths, timeout=30):
        self.clear_net()
        self.page.goto(self.base + path, wait_until="domcontentloaded")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if any(path_item in r["path"] and r["status"] == 200 for r in self.net for path_item in response_paths):
                break
            self.page.wait_for_timeout(150)
        self.page.wait_for_timeout(800)
        return list(self.net)


def dom_snapshot(page, panel_selector):
    panel = page.locator(panel_selector).first
    fields = []
    for el in page.locator("[data-query-field-key]").all():
        try:
            key = el.get_attribute("data-query-field-key")
            tag = el.evaluate("e => e.tagName.toLowerCase()")
            ta = el.locator("textarea")
            inp = el.locator("input")
            placeholder = ""
            if ta.count():
                placeholder = ta.first.get_attribute("placeholder") or ""
            elif inp.count():
                placeholder = inp.first.get_attribute("placeholder") or ""
            fields.append({
                "key": key,
                "tag": tag,
                "has_textarea": ta.count() > 0,
                "has_input": inp.count() > 0,
                "placeholder": placeholder,
                "label": (el.locator(".filter-label, .query-label, label").first.inner_text() if el.locator(".filter-label, .query-label, label").count() else "").strip(),
                "visible": el.is_visible(),
            })
        except Exception as exc:
            fields.append({"key": None, "error": str(exc)})
    buttons = []
    for btn in page.locator("button:visible").all():
        try:
            t = (btn.inner_text() or "").strip().replace("\n", " ")
            if t and len(t) < 30:
                buttons.append(t)
        except Exception:
            pass
    headers = []
    if panel.count():
        for th in panel.locator("thead th").all():
            try:
                headers.append((th.inner_text() or "").strip().replace("\n", " "))
            except Exception:
                pass
    rows = []
    if panel.count():
        for tr in panel.locator("tbody tr").all()[:5]:
            try:
                rows.append((tr.inner_text() or "").strip().replace("\n", " | ")[:400])
            except Exception:
                pass
    tabs = []
    for sel in [".inventory-count-status-tab", ".erp-view-tabs .erp-view-tab", ".annual-view-tab", "[role=tab]"]:
        for el in page.locator(sel).all():
            try:
                if el.is_visible():
                    tabs.append({"sel": sel, "text": (el.inner_text() or "").strip().replace("\n", " "), "cls": el.get_attribute("class") or ""})
            except Exception:
                pass
        if tabs:
            break
    pagination = page.locator(".el-pagination").first.inner_text() if page.locator(".el-pagination").count() else ""
    chips = [((el.inner_text() or "").strip().replace("\n", " ")) for el in page.locator(".query-chip").all()]
    body_text = page.locator("body").inner_text()[:2000]
    return {
        "url": page.url,
        "fields": fields,
        "buttons": buttons[:80],
        "headers": headers,
        "rows_preview": rows,
        "tabs": tabs,
        "pagination": pagination.strip().replace("\n", " "),
        "chips": chips,
        "body_head": body_text[:600],
    }


def run(ctx):
    h = Harness(ctx)
    page = h.page
    out = {}

    wh = h.api("GET", "/masterdata/warehouse/redis", params={"warehouseCategory": "Logic", "status": "Enable"})
    wh_all = h.api("GET", "/masterdata/warehouse/redis", params={"warehouseCategory": "Logic"})
    data = wh["payload"].get("data") or []
    data_all = wh_all["payload"].get("data") or []
    out["warehouse_baseline"] = {
        "http": wh["http"], "code": wh["code"], "count_enable": len(data),
        "hx_enable": [{"id": str(w.get("warehouseId") or w.get("id")), "name": w.get("warehouseName"), "status": w.get("status"), "code": w.get("warehouseCode")}
                      for w in data if str(w.get("warehouseIsHxOverseas")) == "1"],
        "non_hx_enable": len([w for w in data if str(w.get("warehouseIsHxOverseas")) != "1"]),
        "count_all": len(data_all),
        "hx_all": len([w for w in data_all if str(w.get("warehouseIsHxOverseas")) == "1"]),
        "sample_non_hx": [{"id": str(w.get("warehouseId") or w.get("id")), "name": w.get("warehouseName")} for w in data if str(w.get("warehouseIsHxOverseas")) != "1"][:10],
    }

    # daily page
    net = h.goto_and_wait("/wms/inventoryCount/dailyCount", ["/wms/inventoryCount/list", "/wms/inventoryCount/countByMainStatus"])
    page.locator("#inventoryCountTablePanel").first.wait_for(state="visible", timeout=20000)
    out["daily"] = {"snapshot": dom_snapshot(page, "#inventoryCountTablePanel"), "net": net}

    # lack abnormal page
    net = h.goto_and_wait("/masterdata/lackAbnormal", ["/wms/lackAbnormal/count/list"])
    out["lack"] = {"snapshot": dom_snapshot(page, "#lackAbnormalTablePanel"), "net": net}

    # transfer abnormal page
    net = h.goto_and_wait("/masterdata/transferAbnormal", ["/wms/lackAbnormal/list"])
    out["transfer"] = {"snapshot": dom_snapshot(page, "#lackAbnormalTablePanel"), "net": net}

    # annual batch page
    net = h.goto_and_wait("/wms/inventoryCount/annualInventoryCount", ["/wms/annualInventoryCount/list"])
    out["annual_batches"] = {"snapshot": dom_snapshot(page, "#annual-count-list"), "net": net}
    # switch execution tab
    try:
        page.get_by_text("执行任务", exact=True).first.click()
        page.wait_for_timeout(1800)
        out["annual_execution"] = {"snapshot": dom_snapshot(page, "#annual-execution-tasks"), "net": list(h.net)}
    except Exception as exc:
        out["annual_execution"] = {"error": str(exc), "url": page.url, "body": page.locator("body").inner_text()[:1500]}

    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "t17707_indep_probe.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps({
        "file": path,
        "warehouse": {k: (v if k != "hx_enable" and k != "sample_non_hx" else v[:5]) for k, v in out["warehouse_baseline"].items()},
        "daily_fields": [f.get("key") for f in out["daily"]["snapshot"]["fields"]],
        "daily_buttons": out["daily"]["snapshot"]["buttons"][:30],
        "daily_tabs": out["daily"]["snapshot"]["tabs"],
        "lack_fields": [f.get("key") for f in out["lack"]["snapshot"]["fields"]],
        "transfer_fields": [f.get("key") for f in out["transfer"]["snapshot"]["fields"]],
        "annual_fields": [f.get("key") for f in out["annual_batches"]["snapshot"]["fields"]],
        "annual_exec_fields": [f.get("key") for f in out.get("annual_execution", {}).get("snapshot", {}).get("fields", [])],
        "annual_exec_buttons": out.get("annual_execution", {}).get("snapshot", {}).get("buttons", [])[:40],
    }, ensure_ascii=False))
