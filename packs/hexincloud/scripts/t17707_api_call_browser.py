from urllib.parse import urlparse

def run(ctx):
    page = ctx.page
    base = ctx.vars['BASE_URL'].rstrip('/')
    trace = ctx.vars['trace']
    log_id = ctx.vars['log_id']
    api_code = ctx.vars['api_code']
    assert base == 'http://192.168.66.12'
    assert trace.startswith('T17707SMK') and log_id.isdecimal()
    page.goto(base + '/system/log/apiCall', wait_until='commit', timeout=15_000)
    relevant = page.locator('table.api-call-table tbody tr').filter(has_text=trace).filter(
        has=page.get_by_text(api_code, exact=True)
    )
    relevant.wait_for(state='visible', timeout=15_000)
    assert relevant.count() == 1, '回归数据行应唯一'

    def matches(response, suffix, method):
        return response.request.method == method and urlparse(response.url).path.endswith(suffix)

    with page.expect_response(lambda response: matches(response, '/log/apiCall/' + log_id, 'GET'), timeout=15_000) as detail:
        ctx.watch.click(relevant.get_by_role('button',name='详情',exact=True),timeout=10_000)
    assert detail.value.json()['code'] == 200, '日志详情未正确加载'
    drawer = page.locator('.api-call-detail-drawer')
    ctx.watch.click(drawer.get_by_role('button',name='确认已处理',exact=True),timeout=10_000)
    dialog = page.locator('section[role="dialog"][aria-label="确认已处理"]')
    dialog.wait_for(state='visible',timeout=10_000)
    assert dialog.locator('input[type="radio"]:checked').count() == 0, '结案结论应由操作员选择'
    submit = dialog.get_by_role('button',name='确认结案',exact=True)
    ctx.watch.click(submit,timeout=10_000)
    dialog.get_by_text('请选择结案结论',exact=True).wait_for(state='visible',timeout=10_000)
    dialog.get_by_text('请填写结案依据',exact=True).wait_for(state='visible',timeout=10_000)

    option = dialog.get_by_text('无需补办',exact=True)
    ctx.watch.click(option,timeout=10_000)
    ctx.watch.fill(dialog.locator('textarea'),'T-17707 浏览器回归核对的是隔离模拟单，无需补办',timeout=10_000)
    with page.expect_response(lambda response: matches(response, '/log/apiCall/' + log_id + '/confirmHandled', 'POST'), timeout=15_000) as confirmation:
        ctx.watch.click(submit,timeout=10_000)
    assert confirmation.value.request.post_data_json['result'] == 'NO_ACTION'
    assert confirmation.value.json()['code'] == 200, '浏览器结案未获成功响应'
    dialog.wait_for(state='hidden',timeout=10_000)
    drawer.get_by_text('已处理',exact=True).wait_for(state='visible',timeout=12_000)
    return {'confirmed_log':log_id,'ui_conclusion':'NO_ACTION'}
