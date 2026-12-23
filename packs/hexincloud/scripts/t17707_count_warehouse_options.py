"""Read-only check for the inventory count creation dialog."""
from collections import Counter
from urllib.parse import parse_qs, urlsplit
from playwright.sync_api import expect


def run(ctx):
    page = ctx.page
    def matches(r):
        url = urlsplit(r.url)
        return (r.request.method == "GET" and url.path.endswith("/masterdata/warehouse/redis")
                and "warehouseIsHxOverseas" in parse_qs(url.query))

    button = page.get_by_role("button", name="新增盘点任务", exact=True)
    with page.expect_response(matches, timeout=20000) as info:
        ctx.watch.click(button)
    response = info.value
    assert response.status == 200
    url = urlsplit(response.url)
    assert url.netloc == urlsplit(page.url).netloc and url.scheme == urlsplit(page.url).scheme
    query = parse_qs(url.query)
    assert query["status"] == ["Enable"] and query["warehouseCategory"] == ["Logic"]
    assert query["warehouseIsHxOverseas"] == ["0"]
    data = response.json()
    assert data["code"] == 200 and data["data"]
    rows = data["data"]
    assert all(w["warehouseCategory"] == "Logic" and w["status"] == "Enable"
               and w.get("warehouseIsHxOverseas") != "1" for w in rows)

    # Compare with the same user's unfiltered logical warehouses.
    headers = {k: v for k, v in response.request.headers.items() if k.lower() in ("authorization", "clientid")}
    baseline = page.request.get(response.url.split("?")[0], headers=headers,
                                params={"warehouseCategory": "Logic", "status": "Enable"})
    assert baseline.ok and baseline.json()["code"] == 200
    all_rows = baseline.json()["data"]
    excluded = [w for w in all_rows if w.get("warehouseIsHxOverseas") == "1"]
    def ids(items):
        return Counter(str(w.get("warehouseId") or w["id"]) for w in items)
    assert excluded and ids(rows) == ids(all_rows) - ids(excluded)

    modal = page.locator(".create-count-modal")
    ctx.watch.click(modal.get_by_text("请选择仓库", exact=True))
    options = page.locator(".create-count-select-popper:visible .el-select-dropdown__item")
    expect(options).to_have_count(len(rows), timeout=20000)
    names = Counter(w["warehouseName"].strip() for w in rows)
    assert Counter(label.strip() for label in options.all_text_contents()) == names
    search = modal.get_by_role("combobox").first
    def check_keyword(value):
        ctx.watch.fill(search, value)
        matches = [w for w in rows if any(value.strip().lower() in (w.get(k) or "").lower()
                                        for k in ("warehouseName", "warehouseCode"))]
        expect(options).to_have_count(len(matches), timeout=12000)
        assert Counter(t.strip() for t in options.all_text_contents()) == Counter(w["warehouseName"].strip() for w in matches)
        return len(matches)

    code = next(w["warehouseCode"] for w in excluded if w.get("warehouseCode") and
                not any(w["warehouseCode"].lower() in (x.get(k) or "").lower()
                        for x in rows for k in ("warehouseName", "warehouseCode")))
    assert check_keyword(code) == 0
    sample = next(w for w in rows if w.get("warehouseCode") and w.get("warehouseName"))
    assert check_keyword(sample["warehouseCode"]) > 0
    assert check_keyword(sample["warehouseName"]) > 0
    assert check_keyword("") == len(rows)
    print("inventory-count: status=Enable, warehouseCategory=Logic, warehouseIsHxOverseas=0, "
          f"baseline={len(all_rows)}, excluded={len(excluded)}, options={len(rows)}, search=OK")

