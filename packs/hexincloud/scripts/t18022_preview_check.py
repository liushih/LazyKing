"""T-18022 只读预检回归，不点击提交。"""
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import t18022_explore as ex

def run(ctx):
    page = ctx.page
    entry = ex._entry(ctx)
    assert urlparse(entry["url"]).hostname == "192.168.66.12"
    numbers = ex._split(ctx.vars["order_nos"])
    page.goto(entry['url'], wait_until='domcontentloaded')
    field = page.locator(f'label[data-query-field-key="orderNo"] {entry["field"]}')
    field.wait_for(state="visible", timeout=45000)
    ctx.watch.fill(field, "\n".join(numbers))
    with page.expect_response(lambda r: entry["list_api"] in r.url and r.status == 200):
        ctx.watch.click(page.locator(".query-actions .query-btn-primary"))
    for no in numbers:
        cb = page.locator(entry['table']+" tbody tr",has_text=no).locator("input.standard-checkbox").first
        cb.wait_for(state="visible",timeout=15000)
        if not cb.is_checked():
            ctx.watch.check(cb)
    dlg = page.locator('[data-testid="batch-inner-processing-dialog"]')
    def open_dialog():
        ctx.watch.click(page.locator(".toolbar-batch-dropdown .toolbar-action-btn, .toolbar-batch-dropdown button").first)
        ctx.watch.click(page.locator('[data-testid="batch-create-inner"]:visible'))
    calls = []
    def record(req):
        calls.append(urlparse(req.url).path)
    page.on("request", record)
    key = '/oms/order/processingPlan/batchPreview'
    glob = '**'+key+'*'
    held = []
    def hold(route):
        held.append(route)
    page.route(glob,hold)
    try:
        with page.expect_request(lambda r: key in r.url,timeout=12000):
            open_dialog()
        mask = dlg.locator('.batch-load-state .el-loading-mask')
        mask.wait_for(state="visible",timeout=5000)
        assert '正在加载订单信息' in mask.inner_text()
        assert not dlg.locator('.batch-plan').count()
        assert not page.locator('.el-message',has_text='正在核对订单明细').count()
        assert not page.locator('[data-testid="batch-create-inner"] .is-loading').count()
        assert dlg.locator('[data-testid="batch-submit-audit"]').is_disabled()
        ctx.watch.click(dlg.get_by_role('button',name="取消",exact=True))
        dlg.wait_for(state='hidden')
        assert len(held)==1
    finally:
        for r in held:
            r.abort()
        page.unroute(glob,hold)
    try:
        with page.expect_response(lambda r: key in r.url,timeout=20000) as res:
            open_dialog()
        response = res.value
        assert response.status==200 and response.request.method=='POST'
        body=response.json()
        assert body.get('code')==200, str(body.get('msg'))[:120]
        assert len(body["data"])==len(numbers)
        actual={item.get('orderNo'):item.get('pendingTotal') for item in body['data']}
        page._t18022_preview_items = body['data']
        assert sorted(actual)==sorted(numbers),str([x.get('previewError') for x in body['data']])
        dlg.locator('.batch-plan').wait_for(state='visible',timeout=15000)
        for no,qty in actual.items():
            row=dlg.locator('.detail-table tbody tr',has_text=no)
            assert row.locator('td.is-right').inner_text().strip()==str(qty)
        assert not dlg.locator('.el-loading-mask:visible').count()
        assert not dlg.locator('[data-testid="batch-submit-audit"]').is_disabled()
        assert sum(url.endswith(key) for url in calls)==2
        assert not any(re.search(r'/oms/(order|manualOrder)/\d+$|/oms/order/processingPlan$',url) for url in calls)
        out = {"entry":entry['name'],"count":len(actual),"totals":list(actual.values()),"loadingInside":True,"cancel":True,"previewsOnReopen":1,"details":0,"created":0}
        ex._write("preview-readonly-"+entry['name']+".json",out)
    finally:
        page.remove_listener("request",record)

def verify_details(ctx):
    if ex._entry(ctx)["name"] != "order":
        return
    page = ctx.page
    checks = []
    for item in page._t18022_preview_items:
        ident = str(item["orderId"])
        assert ident.isdigit()
        with page.expect_response(lambda r: urlparse(r.url).path.endswith("/oms/order/"+ident) and r.request.method=="GET",timeout=22000) as res:
            page.goto(ctx.vars['BASE_URL']+"/oms/orderDetail?id="+ident,wait_until="domcontentloaded")
        detail = res.value.json()["data"]
        assert detail["orderInfo"]["orderNo"] == item["orderNo"]
        assert str(detail["orderInfo"]["platformId"])=="13"
        total=0
        for group in detail["itemList"]:
            if (group.get("requiresShip") or "").strip().upper()=="N":
                continue
            for line in group.get("itemSysSkuVoList") or [group]:
                if int(line.get("orderQty") or 0):
                    total+=int(line["pendingShipQty"])
        checks.append({"orderNo":item["orderNo"],"preview":int(item["pendingTotal"]),"detail":total})
        ex._write("preview-compare-order.json",checks)
        assert total==int(item["pendingTotal"]),str(checks)
