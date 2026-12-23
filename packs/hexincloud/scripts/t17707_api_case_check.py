import json
import time

CASES = [
    (
        "packageReceiveOverseasStandard",
        "POST",
        "/dev-api/wms/transferPackageReceive/receive",
        json.dumps({"ids": [915550660467064910], "receiveTime": "2026-12-15 20:00:00"}),
    ),
    (
        "returnRollbackPreview",
        "POST",
        "/dev-api/wms/pickingPlan/returnRollback/preview",
        json.dumps({"planIds": [911171252503437377], "outboundCategory": "TRANSFER"}),
    ),
    (
        "returnRollbackSubmit",
        "POST",
        "/dev-api/wms/pickingPlan/returnRollback",
        json.dumps({"planIds": [911171252503437377], "outboundCategory": "TRANSFER"}),
    ),
    (
        "transferSplitPreview",
        "POST",
        "/dev-api/wms/pickingPlan/transferSplit/preview",
        json.dumps({"planId": 911171252503437377}),
    ),
    (
        "transferSplitSubmit",
        "POST",
        "/dev-api/wms/pickingPlan/transferSplit",
        json.dumps({"planId": 911171252503437377}),
    ),
    (
        "lackAbnormalRejectTransferOutbound",
        "POST",
        "/dev-api/wms/lackAbnormal/rejectTransferOutbound",
        json.dumps({"outNo": "WOT26111901017"}),
    ),
]


def run(ctx):
    page = ctx.page
    token = page.evaluate("localStorage.getItem('Admin-Token')")
    assert token, "页面登录态不存在"
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    seen = {}
    page.on("request", lambda req: seen.setdefault("clientid", req.headers.get("clientid")) if req.headers.get("clientid") else None)
    page.reload(wait_until="domcontentloaded")
    deadline = time.monotonic() + 15
    while "clientid" not in seen and time.monotonic() < deadline:
        page.wait_for_timeout(100)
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
            "requestBody": json.loads(body),
            "httpStatus": resp.status,
            "code": payload.get("code") if isinstance(payload, dict) else None,
            "msg": payload.get("msg") if isinstance(payload, dict) else None,
            "payload": payload,
        })
    from pathlib import Path
    result_file = ctx.vars.get("RESULT_FILE") or str(Path(ctx.workspace_dir) / "browser" / "probes" / "t17707_api_case_results.json")
    Path(result_file).parent.mkdir(parents=True, exist_ok=True)
    with open(result_file, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    return {"summary": [{k: r[k] for k in ("name", "httpStatus", "code", "msg")} for r in results]}
