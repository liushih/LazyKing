import json
import time

CASES = [
    ("transferInboundReceive", "POST", "/dev-api/wms/transferInbound/receive/WOT26121301007", "{}"),
    ("transferInboundPutaway", "POST", "/dev-api/wms/transferInbound/putaway/WOT26121301007", "{}"),
    ("orderInBatchApprove", "PUT", "/dev-api/wms/orderIn/batchApprovePurchaseOrderIn", json.dumps({"ids": [916888156366917717]})),
    ("orderInBatchOneClickPutaway", "PUT", "/dev-api/wms/orderIn/batchOneClickPutaway", json.dumps([919869348225667130])),
]


def run(ctx):
    page = ctx.page
    token = page.evaluate("localStorage.getItem('Admin-Token')")
    assert token, "页面登录态不存在"
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    seen = {}
    page.on("request", lambda req: seen.setdefault("clientid", req.headers.get("clientid")) if req.headers.get("clientid") else None)
    try:
        page.reload(wait_until="domcontentloaded")
        deadline = time.monotonic() + 15
        while "clientid" not in seen and time.monotonic() < deadline:
            page.wait_for_timeout(100)
    finally:
        pass
    client_id = seen.get("clientid")
    assert client_id, "未能取得 clientid"
    headers = {
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json;charset=utf-8",
        "Content-Language": "zh_CN",
        "clientid": client_id,
    }
    results = []
    for name, method, path, body in CASES:
        resp = page.request.fetch(base + path, method=method, headers=headers, data=body)
        try:
            payload = resp.json()
        except Exception:
            payload = {"_raw": resp.text()[:500]}
        results.append({
            "name": name,
            "method": method,
            "path": path,
            "httpStatus": resp.status,
            "code": payload.get("code") if isinstance(payload, dict) else None,
            "msg": payload.get("msg") if isinstance(payload, dict) else None,
            "payload": payload,
        })
    from pathlib import Path
    result_file = ctx.vars.get("RESULT_FILE") or str(Path(ctx.workspace_dir) / "browser" / "probes" / "t17707_inbound_guard_results.json")
    Path(result_file).parent.mkdir(parents=True, exist_ok=True)
    with open(result_file, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    return {"results": results}
