"""Local UI verification of other-out references and export payload; no export submitted."""
from urllib.parse import urlsplit, parse_qs
from playwright.sync_api import expect
import re


CASES = [
    ('WOA2026121001001', '918672424680181780', 'YC918672423946178636', '918672423946178636'),
    ('WOA2026110601001', '906428340204888142', 'YC905997910569889889', '905997910569889889'),
]
LIST = '/wms/outbound/otherOut'
ANNUAL = '/wms/annualInventoryCountChild/detail'
REF = '/wms/annualInventoryCount/workbench/reference'
API = '/wms/annualInventoryCount/workbench/tasks'
WAIT = 35000


def read(resp):
    assert resp.status == 200, (urlsplit(resp.url).path, resp.status)
    body = resp.json()
    assert str(body.get('code')) == '200', (urlsplit(resp.url).path, body.get('code'), str(body.get('msg'))[:90])
    return body


def open_source(ctx, link, case):
    out, order_id, no, task_id = case
    page = ctx.page
    expect(link).to_be_visible(timeout=WAIT)
    expect(link).to_have_text(no)
    with page.expect_response(lambda r: urlsplit(r.url).path.endswith(API+'/'+task_id), timeout=WAIT) as detail:
        with page.expect_response(lambda r: urlsplit(r.url).path.endswith('/reference'), timeout=WAIT) as ref:
            ctx.watch.click(link)
        target = ref.value
        parsed = urlsplit(target.url)
        assert target.request.method == 'GET' and parsed.path.endswith(REF), (parsed.path, target.request.method)
        assert parse_qs(parsed.query).get('taskNo') == [no]
        rows = read(target).get('rows', [])
        assert len(rows) == 1 and str(rows[0]['task']['id']) == task_id and rows[0]['task']['taskNo'] == no
    read(detail.value)
    page.wait_for_url(lambda url: urlsplit(url).path == ANNUAL,timeout=WAIT)
    target = parse_qs(urlsplit(page.url).query)
    assert target.get('id') == [task_id] and urlsplit(target['from'][0]).path == LIST and 'fromId' not in target, target
    expect(page.locator('.annual-execution .detail-summary-left .summary-extra')).to_have_text(no,timeout=WAIT)
    print('OPEN', out, no, 'annual reference and task HTTP/business=200', task_id, 'from='+target['from'][0],flush=True)
    ctx.watch.click(page.locator('.annual-execution .detail-summary-left').get_by_role('button',name='返回',exact=True))
    page.wait_for_url(lambda url: urlsplit(url).path == LIST,timeout=15000,wait_until='domcontentloaded')
    expect(page.locator('.other-out-query-panel:visible')).to_be_visible(timeout=WAIT)
    assert 'id' not in parse_qs(urlsplit(page.url).query)
    print('RETURN',out,'other out list OK, no task or source id on list', flush=True)


def check_detail(ctx, case):
    out, order_id, no, _ = case
    page = ctx.page
    with page.expect_response(lambda r: urlsplit(r.url).path.endswith('/wms/otherOut/'+order_id), timeout=WAIT) as resp:
        page.goto(ctx.vars['BASE_URL']+'/otherOutChild/detail?id='+order_id+'&from='+LIST,wait_until='domcontentloaded')
    row = read(resp.value)['data']
    assert row['outNo'] == out and (row.get('sourceNo') or row.get('relationNo')) == no
    open_source(ctx,page.locator('.source-no-link:visible'),case)


def check_list(ctx, case):
    out, _, no, _ = case
    page = ctx.page
    with page.expect_response(lambda r: urlsplit(r.url).path.endswith('/wms/otherOut/list'),timeout=WAIT) as resp:
        page.goto(ctx.vars['BASE_URL']+LIST,wait_until='domcontentloaded')
    read(resp.value)
    inp=page.locator('.other-out-query-panel .filter-field:visible').filter(has=page.get_by_text('出库单号',exact=True)).locator('input')
    expect(inp).to_be_visible(timeout=WAIT)
    ctx.watch.fill(inp,out)
    with page.expect_response(lambda r: urlsplit(r.url).path.endswith('/wms/otherOut/list') and parse_qs(urlsplit(r.url).query).get('outNo')==[out], timeout=WAIT) as response:
        inp.press('Enter')
    result=read(response.value)
    assert len(result['rows'])==1 and result['rows'][0]['outNo']==out
    row=page.locator('tbody tr:visible').filter(has_text=out)
    expect(row).to_have_count(1,timeout=WAIT)
    link=row.locator('button.erp-doc-no__link').filter(has_text=no)
    open_source(ctx,link,case)
    expect(inp).to_have_value(out,timeout=7000)
    expect(row).to_have_count(1,timeout=WAIT)
    expect(link).to_have_text(no,timeout=WAIT)
    print('RETAINED',out,'exact number field and row',flush=True)


def export_preview(ctx, traces):
    page = ctx.page
    with page.expect_response(lambda r: urlsplit(r.url).path.endswith(API), timeout=WAIT) as first:
        page.goto(ctx.vars['BASE_URL']+'/wms/inventoryCount/annualInventoryCount',wait_until='domcontentloaded')
        tab=page.get_by_role('tab',name='执行任务',exact=True)
        expect(tab).to_be_visible(timeout=WAIT)
        ctx.watch.click(tab)
    read(first.value)
    btn=page.locator('#annual-execution-tasks .list-export-btn:visible')
    expect(btn).to_be_enabled(timeout=WAIT)
    inp=page.locator('.annual-execution-list textarea[aria-label="盘点单号"]:visible')
    numbers=','.join(x[2] for x in CASES)
    ctx.watch.fill(inp,numbers)
    with page.expect_response(lambda r: urlsplit(r.url).path.endswith(API) and numbers in (r.request.post_data or ''),timeout=WAIT) as filtered:
        inp.press('Enter')
    rows=read(filtered.value)['rows']
    assert [row['task']['taskNo'] for row in rows]==[CASES[1][2]],len(rows)
    expect(btn).to_be_enabled(timeout=WAIT)
    with page.expect_response(lambda r: urlsplit(r.url).path.endswith('/wms/listExport/submit'), timeout=15000) as submit:
        ctx.watch.click(btn)
    assert submit.value.status==200 and len(traces)==1
    data=traces[0]
    actual=data.get('api')
    columns=data['columns']
    plan=data['plan']
    print('EXPORT intercepted locally:',actual,'columns',len(columns),len(plan['columns']),'from',plan['sources'][0]['api'],flush=True)
    assert actual == API+'/page' and data.get('title')=='年度盘点任务导出'
    assert data['query']['taskNos']==numbers and not {'pageNum','pageSize','ids'}.intersection(data['query'])
    assert not data.get('ids')
    assert len(columns)==len(plan['columns'])==24
    assert len(plan['sources'])==1 and plan['sources'][0]['alias']=='main' and plan['sources'][0]['api']==actual
    assert len({c['key'] for c in columns})==24
    assert all(c['path'].startswith(('task.','presentation.')) for c in plan['columns'])
    print('EXPORT PASS filtered ordinary only, applied taskNos retained, no paging, no ids, no real export task',flush=True)


def run(ctx):
    page = ctx.page
    assert urlsplit(ctx.vars['BASE_URL']).hostname in ('127.0.0.1','localhost')
    page.set_default_timeout(18000)
    page.on('framenavigated', lambda frame: print('PATH',urlsplit(frame.url).path,flush=True) if frame==page.main_frame else None)
    traces=[]
    def trap(route):
        request=route.request
        traces.append(request.post_data_json)
        route.fulfill(status=200,json={'code':4999,'msg':'Local payload captured. No job created.'})
    page.route(re.compile(r'/listExport/submit(?:\?.*)?$'), trap)
    which = ctx.vars.get('CASE') or 'all'
    for name,func in (
        ('detailHx',lambda:check_detail(ctx,CASES[0])),
        ('detailRegular',lambda:check_detail(ctx,CASES[1])),
        ('list',lambda:check_list(ctx,CASES[0])),
        ('export',lambda:export_preview(ctx,traces))
    ):
        if which=='all' or name in which.split(','):
            print('BEGIN',name,flush=True)
            func()
            print('PASS',name,flush=True)
