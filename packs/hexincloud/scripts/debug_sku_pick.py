"""调试：导出加工计划 SKU 选择器候选（直接调 pick 接口）。"""


def dump_candidates(ctx):
    page = ctx.page
    token = page.evaluate("() => localStorage.getItem('Admin-Token') || ''")
    base = ctx.vars["BASE_URL"].rstrip("/")
    url = f"{base}/dev-api/wms/processingPlan/sku/pick?warehouseId=565&pageNum=1&pageSize=100"
    resp = page.request.get(
        url,
        headers={"Authorization": "Bearer " + token, "clientid": "e5cd7e4891bf95d1d19206ce24a7b32e"},
    )
    data = resp.json()
    rows = data.get("rows") or (data.get("data") or {}).get("rows") or []
    skus = [str(row.get("sku")) for row in rows]
    raise RuntimeError("RESP=" + resp.text()[:600] + " || SKU候选(" + str(len(skus)) + ")：" + ",".join(skus))
