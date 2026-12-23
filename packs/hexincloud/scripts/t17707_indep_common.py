"""Shared read-only test helpers for T-17707 independent verification."""
import io
import json
import os
import re
import time
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit
import sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir

OUT_DIR = str(workspace_dir() / "browser" / "probes" / "t17707")
DAILY_PATH = "/wms/inventoryCount/dailyCount"
LACK_PATH = "/masterdata/lackAbnormal"
TRANSFER_PATH = "/masterdata/transferAbnormal"
ANNUAL_PATH = "/wms/inventoryCount/annualInventoryCount"
ORDER_IN_PATH = "/wms/inbound/orderIn"
ORDER_OUT_PATH = "/wms/outbound/orderOut"
OTHER_OUT_PATH = "/wms/outbound/otherOut"


def sanitize_msg(value):
    if not isinstance(value, str):
        return value
    if "eyJ" in value and value.count(".") >= 2:
        return "<redacted-token-like>"
    if len(value) > 800:
        return value[:800] + "...<truncated>"
    return value


def short_payload(payload):
    if not isinstance(payload, dict):
        return payload
    out = {}
    for k, v in payload.items():
        if k == "rows" and isinstance(v, list):
            out[k] = {"count": len(v), "sample": v[:2]}
        elif k == "data" and isinstance(v, (list, dict)):
            if isinstance(v, list):
                out[k] = {"count": len(v), "sample": v[:2]}
            elif "rows" in v and isinstance(v["rows"], list):
                out[k] = {"rows_count": len(v["rows"]), "total": v.get("total"), "sample": v["rows"][:1]}
            else:
                out[k] = v
        else:
            out[k] = v
    return out


class Harness:
    def __init__(self, ctx):
        self.ctx = ctx
        self.page = ctx.page
        self.base = str(ctx.vars["BASE_URL"]).rstrip("/")
        self.token = self.page.evaluate("localStorage.getItem('Admin-Token')")
        assert self.token, "no login token; browser profile not logged in"
        self.client_id = None
        self.net = []
        self._capture_client_id()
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

    def api(self, method, path, body=None, params=None, raw=False):
        url = self.base + "/dev-api" + (path if path.startswith("/") else "/" + path)
        kwargs = {"headers": self.headers()}
        if params:
            kwargs["params"] = {k: (str(v).lower() if isinstance(v, bool) else v)
                                for k, v in params.items() if v is not None}
        if body is not None:
            kwargs["data"] = json.dumps(body, ensure_ascii=False)
        started = time.perf_counter()
        resp = self.page.request.fetch(url, method=method, **kwargs)
        elapsed = round((time.perf_counter() - started) * 1000, 1)
        blob = resp.body()
        if raw:
            return {
                "http": resp.status,
                "elapsed_ms": elapsed,
                "content_type": resp.headers.get("content-type", ""),
                "filename": resp.headers.get("download-filename", ""),
                "bytes": blob,
            }
        text = resp.text()
        try:
            payload = resp.json()
        except Exception:
            payload = {"_raw": text[:1000]}
        return {
            "http": resp.status,
            "elapsed_ms": elapsed,
            "code": payload.get("code") if isinstance(payload, dict) else None,
            "msg": sanitize_msg(payload.get("msg")) if isinstance(payload, dict) else None,
            "payload": payload,
        }

    def api_bytes(self, method, path, body=None, params=None):
        r = self.api(method, path, body=body, params=params, raw=True)
        return r

    def _on_response(self, response):
        try:
            self.net.append({
                "method": response.request.method,
                "path": urlsplit(response.url).path,
                "status": response.status,
                "query": urlsplit(response.url).query,
                "t": round(time.time(), 3),
            })
        except Exception:
            pass

    def clear_net(self):
        self.net = []

    def goto_wait(self, path, response_paths, timeout=30):
        self.clear_net()
        self.page.goto(self.base + path, wait_until="domcontentloaded")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if any(any(p in r["path"] for p in response_paths) and r["status"] == 200 for r in self.net):
                break
            self.page.wait_for_timeout(150)
        self.page.wait_for_timeout(500)
        return list(self.net)

    def wait_for_net(self, predicate, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            matches = [r for r in self.net if predicate(r)]
            if matches:
                return matches[-1]
            self.page.wait_for_timeout(100)
        return None


def add_result(results, name, passed, detail=None):
    results.append({"name": name, "passed": bool(passed), "detail": detail})
    return passed


def save_results(phase, results, extra=None):
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"result_{phase}.json")
    summary = {
        "phase": phase,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "failed": sum(1 for r in results if not r["passed"]),
        "failures": [r for r in results if not r["passed"]],
        "extra": extra or {},
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "results": results}, f, ensure_ascii=False, indent=2)
    return path, summary


def rows_of(payload):
    if not isinstance(payload, dict):
        return []
    if isinstance(payload.get("rows"), list):
        return payload["rows"]
    data = payload.get("data")
    if isinstance(data, dict) and isinstance(data.get("rows"), list):
        return data["rows"]
    if isinstance(data, list):
        return data
    return []


def total_of(payload):
    if not isinstance(payload, dict):
        return None
    if payload.get("total") is not None:
        try:
            return int(payload["total"])
        except Exception:
            pass
    data = payload.get("data")
    if isinstance(data, dict) and data.get("total") is not None:
        try:
            return int(data["total"])
        except Exception:
            pass
    return None


def ids_of(rows):
    return [str(r.get("id")) for r in rows if isinstance(r, dict)]


def base_headers(h):
    return h.headers()


def parse_xlsx(blob):
    """Parse the first worksheet of a standard xlsx using stdlib only."""
    zf = zipfile.ZipFile(io.BytesIO(blob))
    shared = []
    if "xl/sharedStrings.xml" in zf.namelist():
        root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
        ns = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        for si in root.findall("a:si", ns):
            parts = []
            for t in si.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"):
                parts.append(t.text or "")
            shared.append("".join(parts))
    sheet_names = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
    if not sheet_names:
        return {"sheet_name": None, "rows": []}
    root = ET.fromstring(zf.read(sheet_names[0]))
    ns = {"a": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rows = []
    for row in root.findall(".//a:sheetData/a:row", ns):
        vals = {}
        max_col = 0
        for c in row.findall("a:c", ns):
            ref = c.get("r") or ""
            col_letters = re.match(r"[A-Z]+", ref)
            col_idx = 0
            if col_letters:
                for ch in col_letters.group(0):
                    col_idx = col_idx * 26 + (ord(ch) - ord("A") + 1)
            max_col = max(max_col, col_idx)
            t = c.get("t")
            v = c.find("a:v", ns)
            text = ""
            if t == "s" and v is not None:
                try:
                    text = shared[int(v.text)]
                except Exception:
                    text = ""
            elif t == "inlineStr":
                is_el = c.find("a:is", ns)
                text = "".join(t_el.text or "" for t_el in is_el.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")) if is_el is not None else ""
            elif v is not None:
                text = v.text or ""
            vals[col_idx] = text
        rows.append([vals.get(i, "") for i in range(1, max_col + 1)])
    return {"sheet_name": sheet_names[0], "rows": rows}
