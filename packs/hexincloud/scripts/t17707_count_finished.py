import sys, json, re
from pathlib import Path
from types import SimpleNamespace
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir
from t17707_indep_ui import Ui, total_of, rows_of, ANNUAL_PATH
out = workspace_dir() / 'browser' / 'probes' / 't17707-finished'
out.mkdir(parents=True,exist_ok=True)
daily='/wms/inventoryCount/list'
batch='/wms/annualInventoryCount/list'
tasks='/wms/annualInventoryCount/workbench/tasks'
main='#inventoryCountTablePanel'
bpanel='#annual-count-list'
tpanel='#annual-execution-tasks'
done='IC202612171002'
local='IC202612161004'
bno='YCP918824772761190412'
tno='YC918824772782161975'
def run(ctx):
    phase=ctx.vars['phase']
    after=phase.startswith('after')
    page=ctx.page
    ui=Ui(SimpleNamespace(page=page,base=ctx.vars['BASE_URL'].rstrip('/')))
    page.set_default_timeout(12000)
    data={}
    def check(name,ok,detail):
        data[name]=dict(ok=bool(ok),detail=detail)
        print(name,'PASS' if ok else 'FAIL',detail,flush=True)
        (out/(phase+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    def shot(tag):
        page.screenshot(path=str(out/(phase+'-'+tag+'.png')))
    def tab(key,api):
        with page.expect_response(lambda r: api in r.url and r.request.method in ['POST','GET'], timeout=20000) as resp:
            page.locator('[role=tab]:visible').filter(has_text=re.compile('^'+key)).last.click()
        p=resp.value.json()
        assert p.get('code') in (200,0), str((p.get('code'),p.get('msg','')[:400]))
        page.wait_for_timeout(550)
        return p
    def query(key,value,api):
        ui.fill(key,value)
        resp,p,body=ui.click_search(api)
        assert p.get('code') in (200,0), str((p.get('code'),p.get('msg','')[:400]))
        page.wait_for_timeout(250)
        return p
    def only(name,p,panel,number,expected):
        rows=ui.rows(panel)
        check(name,total_of(p)==int(expected) and any(number in r and '已完成' in r for r in rows)==expected,
              [number,total_of(p),any(number in r for r in rows)])
    def dropdown(key,name):
        field=ui.field(key)
        field.locator('.el-select:visible').last.click()
        page.wait_for_timeout(350)
        opt=page.locator('.el-select-dropdown:visible .el-select-dropdown__item').filter(has_text=name).first
        found=opt.count()>0
        page.keyboard.press('Escape')
        page.wait_for_timeout(260)
        return found
    try:
        if 'negative' in phase:
            page.wait_for_timeout(700)
            p=query('countNo',done,daily)
            chip=page.locator('.query-chip:visible').filter(has_text='创建时间').first
            assert chip.count()
            with page.expect_response(lambda r: daily in r.url,timeout=20000) as info:
                chip.click()
            assert info.value.json().get('code') in (200,0)
            page.wait_for_timeout(500)
            _,p,body=ui.click_search(daily)
            check('unlimited_date',not body.get('beginCreateTime') and not body.get('endCreateTime'),body.get('beginCreateTime'))
            nums='IC202609071102\nIC202609071114\nIC202611091029'
            p=query('countNo',nums,daily)
            p=tab('全部',daily)
            check('hx_nonfinished_hidden',total_of(p)==0 and sum(p.get('countByMainStatus',{}).values())==0,[total_of(p),p.get('countByMainStatus')])
            shot('daily-negative')
            if after:
                check('daily_all_option',dropdown('warehouseId','美中PL-SHOP海外仓'),phase)
                tab('已完成',daily)
                check('daily_done_option',dropdown('warehouseId','美中PL-SHOP海外仓'),phase)
                field=ui.field('warehouseId')
                field.locator('.el-select:visible').last.click()
                page.locator('.el-select-dropdown:visible .el-select-dropdown__item').filter(has_text='美中PL-SHOP海外仓').first.click()
                page.wait_for_timeout(500)
                resp,filtered,body=ui.click_search(daily)
                check('daily_hx_filter',str(body.get('warehouseId'))=='1220' and total_of(filtered)==0 and filtered.get('code') in (0,200),[body.get('warehouseId'),total_of(filtered)])
            p=tab('待开始',daily)
            p=query('countNo',done+'\n'+nums,daily)
            counts=p.get('countByMainStatus') or {}
            check('counts_finished_only', total_of(p)==0 and counts.get('FINISHED')==1 and sum(counts.values())==1, [total_of(p),counts])
            shot('daily-counts')
            if after:
                check('daily_work_option_hidden',not dropdown('warehouseId','美中PL-SHOP海外仓') and any('美中PL-SHOP海外仓' in s for s in ui.chips()),ui.chips())
                chip=page.locator('.query-chip:visible').filter(has_text='美中PL-SHOP海外仓').first
                with page.expect_response(lambda r: daily in r.url,timeout=20000) as info:
                    chip.click()
                page.wait_for_timeout(450)
                check('daily_clear_filter',not info.value.request.post_data_json.get('warehouseId') and not any('美中PL-SHOP海外仓' in s for s in ui.chips()),ui.chips())
            assert all(r['ok'] for r in data.values())
            return data
        if 'daily-check' in phase:
            page.wait_for_timeout(700)
            p=query('countNo',done,daily)
            counts=p.get('countByMainStatus') or {}
            check('daily_count_only', total_of(p)==0 and counts.get('FINISHED')==1, [total_of(p),counts])
            if 'finished-only' not in phase:
                p=tab('全部',daily)
                only('daily_all_exact',p,main,done,True)
            p=tab('已完成',daily)
            only('daily_done_exact',p,main,done,True)
            shot('daily-exact')
            return data
        if 'annual' not in phase:
            page.wait_for_timeout(750)
            p=tab('全部',daily)
            chip=page.locator('.query-chip:visible').filter(has_text='创建时间').first
            if chip.count():
                with page.expect_response(lambda r: daily in r.url,timeout=20000):
                    chip.click()
                page.wait_for_timeout(450)
            p=query('countNo','\n'.join([done,local,'IC202609071102','IC202609071114','IC202611091029']),daily)
            nos={r['countNo'] for r in rows_of(p)}
            check('daily_all',nos==({done,local} if after else {local}) and all(any(n in r for r in ui.rows(main)) for n in nos),[sorted(nos),p.get('countByMainStatus'),ui.chips()])
            shot('daily-all')
            p=tab('已完成',daily)
            only('daily_finished',p,main,done,after)
            shot('daily-finished')
            check('daily_hx_option',dropdown('warehouseId','美中PL-SHOP海外仓')==after,phase)
            p=tab('待开始',daily)
            check('daily_work',total_of(p)==1 and local in ' '.join(ui.rows(main)) and not dropdown('warehouseId','美中PL-SHOP海外仓'),[total_of(p),p.get('countByMainStatus')])
        ui.goto(ANNUAL_PATH,batch)
        page.locator(bpanel).wait_for(state='visible',timeout=20000)
        p=query('batchNo',bno,batch)
        only('annual_batch',p,bpanel,bno,after)
        shot('annual-batch')
        page.locator('[role=tab]:visible').filter(has_text='执行任务').first.click()
        page.locator(tpanel).wait_for(state='visible',timeout=20000)
        page.wait_for_timeout(850)
        p=query('taskNos',tno,tasks)
        only('annual_tasks_all',p,tpanel,tno,after)
        p=tab('已完成',tasks)
        only('annual_tasks_finished',p,tpanel,tno,after)
        if after:
            with page.expect_response(lambda r:'/wms/annualInventoryCount/workbench/summary' in r.url,timeout=20000) as summary_response:
                page.locator('button:visible').filter(has_text='展开汇总').last.click()
            summary=summary_response.value.json()
            values=summary['data']
            check('annual_summary',float(values['requiredQuantity'])==1001 and float(values['profitQuantity'])==199 and int(values['differenceSkuCount'])==1, [values.get(k) for k in ['requiredQuantity','profitQuantity','differenceSkuCount']])
            page.wait_for_timeout(550)
        shot('annual-finished')
        check('annual_hx_option',dropdown('warehouseIds','美西FG-TTS海外仓')==(after and not phase.endswith('backend')),phase)
        p=tab('待盘点',tasks)
        check('annual_work',total_of(p)==0 and not dropdown('warehouseIds','美西FG-TTS海外仓'),total_of(p))
        if after:
            p=tab('已完成',tasks)
            page.locator(tpanel+' .row-action:visible').filter(has_text='查看与处理').first.click()
            page.locator('.summary-extra:visible').filter(has_text=tno).first.wait_for(state='visible',timeout=25000)
            page.wait_for_timeout(800)
            detail=page.locator('body').inner_text()
            check('annual_detail',tno in detail and '已完成' in detail and '美西FG-TTS海外仓' in detail, [tno,'已完成' in detail,'美西FG-TTS海外仓' in detail])
            shot('annual-detail')
        failed=[k for k,v in data.items() if not v['ok']]
        assert not failed, str(failed)
    except Exception:
        shot('debug')
        raise
    return {'checks':len(data),'phase':phase}
