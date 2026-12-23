import json
from pathlib import Path

def review(ctx):
    page = ctx.page
    page.set_viewport_size({"width": 1740, "height": 1170})
    target = (str(ctx.vars['BASE_URL']).rstrip('/') +
              '/workflow/design/index?definitionId=' + str(ctx.vars['definition_id']) +
              '&from=/workflow/processDefinition')
    page.goto(target,wait_until='domcontentloaded')
    designer = page.frame_locator('iframe[src*="warm-flow-ui"]').first
    designer.get_by_text('领用退还入库',exact=True).first.wait_for(timeout=30000)
    overlay=designer.locator("svg.lf-canvas-overlay")
    overlay.wait_for()
    shrink=designer.get_by_role("button",name="缩小",exact=True)
    fit=designer.get_by_role("button",name="自适应",exact=True)
    fit.click(timeout=10000)
    for _ in range(7):
        fits=overlay.evaluate("""svg => {
            const view=svg.getBoundingClientRect()
            const graph=svg.querySelector(".lf-base").getBoundingClientRect()
            return graph.top >= view.top+24 && graph.bottom <= view.bottom-24 &&
                graph.left >= view.left+24 && graph.right <= view.right-24
        }""")
        if fits:
            break
        shrink.click(timeout=10000)
    else:
        raise AssertionError('流程图超出画布范围 '+str(overlay.evaluate("""s=>[s.getBoundingClientRect().toJSON(),s.querySelector(".lf-base").getBoundingClientRect().toJSON(),s.firstElementChild.getAttribute("transform")]""")))
    data = designer.locator('body').evaluate('''body => ({
        canvas: [...body.querySelectorAll('svg')].filter(s=>s.querySelectorAll('text').length>2).map(s=>({
           outer:s.outerHTML.slice(0,1000), viewBox:s.getAttribute('viewBox'),
           texts:[...s.querySelectorAll('text')].map(t=>({text:t.textContent,x:t.getAttribute('x'),y:t.getAttribute('y'),parent:t.parentElement.outerHTML.slice(0,620)})),
           counts:Object.fromEntries(['circle','rect','line','polyline','path','g','polygon'].map(a=>[a,s.querySelectorAll(a).length])),
           polylines:[...s.querySelectorAll('.lf-edge polyline')].map(e=>e.getAttribute('points')),
           graphBBox: (()=>{let b=s.querySelector(".lf-base").getBBox();return [b.x,b.y,b.width,b.height]})(),
           transform:s.firstElementChild.getAttribute("transform"),
           nodeShapes:[...s.querySelectorAll('.lf-node')].map(n=>[...n.querySelectorAll('circle,rect,polygon')].find(e=>!e.classList.contains('lf-node-outline'))?.outerHTML),
           edgeLabelBoxes:[...s.querySelectorAll('.lf-line-text rect')].map(e=>[e.getAttribute('x'),e.getAttribute('y'),e.getAttribute('width'),e.getAttribute('height')].map(Number)),
           viewport:[s.clientWidth,s.clientHeight],
           classes:[...s.classList]
        })),
        containers:[...body.querySelectorAll('main,canvas,[class*="lf-graph"],[class*="logic-flow"],[id*="container"]')].slice(0,20).map(x=>[x.nodeName,x.className,x.id])
    })''')
    directory=Path(ctx.vars['out_dir'])
    directory.mkdir(parents=True,exist_ok=True)
    (directory/'render.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    designer.locator('svg.lf-canvas-overlay').screenshot(path=str(directory/'flow.png'),animations='disabled')
    assert data['canvas'], '未找到实际流程画布'
