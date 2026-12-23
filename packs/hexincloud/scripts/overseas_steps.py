"""海外仓 trial 作业辅助步骤。"""

import time
from pathlib import Path


def dump_page(ctx):
    """等待页面渲染后输出正文、按钮、输入框，并保存截图用于探索。"""
    page = ctx.page
    try:
        page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    time.sleep(2)
    out = Path(ctx.workspace_dir) / "browser" / "probes"
    out.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(out / "overseas-y48.png"), full_page=True)
    print("URL:", page.url)
    text = page.locator("body").inner_text()
    print("BODY:", text[:4000].replace("\n", " | "))
    buttons = page.locator("button")
    print("BUTTONS:", [buttons.nth(i).inner_text().strip() for i in range(min(buttons.count(), 60))])
    inputs = page.locator("input")
    print("INPUTS:", [inputs.nth(i).get_attribute("placeholder") for i in range(min(inputs.count(), 40))])


def dump_dialog(ctx):
    """输出当前可见弹窗的文本、输入框、按钮、下拉选项。"""
    page = ctx.page
    dialog = page.locator('[role="dialog"]:visible').first
    dialog.wait_for(state="visible", timeout=10000)
    print("DIALOG:", dialog.inner_text().replace("\n", " | ")[:2000])
    print("DIALOG INPUTS:", [dialog.locator("input").nth(i).get_attribute("aria-label") for i in range(dialog.locator("input").count())])
    print("DIALOG SELECTS:", [dialog.locator("select").nth(i).get_attribute("aria-label") for i in range(dialog.locator("select").count())])
    print("DIALOG BUTTONS:", [dialog.locator("button").nth(i).inner_text().strip() for i in range(min(dialog.locator("button").count(), 30))])
    opts = dialog.locator("select option")
    print("PICKER OPTIONS:", [opts.nth(i).inner_text().strip() for i in range(min(opts.count(), 10))])


def accept_and_deliver(ctx):
    """点「转至发货」并接受连续的原生 confirm（物流方式为空 + 加入队列）。"""
    page = ctx.page

    def handler(dialog):
        message = dialog.message
        print("DIALOG:", message)
        try:
            dialog.accept()
        except Exception as ex:  # 连续确认时首个弹窗可能已被处理
            print("DIALOG_ACCEPT_SKIP:", ex)
        if "加入发货队列" in message:
            page.remove_listener("dialog", handler)

    # 原生 confirm 在当前 Chrome 下 accept 会报 No dialog is showing，直接页面内确认为 true
    page.evaluate("window.confirm = () => true")
    ctx.watch.click(page.get_by_role("button", name="转至发货", exact=True))


def select_picker(ctx):
    """按显示名选择绑定拣货人下拉（option value 是用户 UUID）。"""
    ctx.page.locator('select[aria-label="拣货人"]').select_option(label=ctx.vars["picker"])


def debug_deliver(ctx):
    """诊断「转至发货」：记录 dialog 与点击后的页面变化。"""
    page = ctx.page
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append((d.type, d.message)), d.accept()))
    before = page.locator("table tbody tr").count()
    ctx.watch.click(page.get_by_role("button", name="转至发货", exact=True))
    page.wait_for_timeout(5000)
    after = page.locator("table tbody tr").count()
    body = page.locator("body").inner_text().replace("\n", " | ")
    print("DIALOGS:", dialogs)
    print("ROWS:", before, "->", after)
    print("BODY:", body[:3000])


def report_allot_status(ctx):
    """输出海外仓出库计划当前状态与入库单号。"""
    import json

    page = ctx.page
    data = page.evaluate(
        """async (no) => {
          const out = {};
          for (const tab of ['', 30, 55, 60, 65, 70]) {
            const q = tab === '' ? '' : `&tab=${tab}`;
            const r = await fetch(`/api/v1/allot-outs?allotOutNo=${encodeURIComponent(no)}${q}&pageSize=20&page=1`, {credentials: 'include'});
            const j = await r.json();
            out[tab || 'none'] = {total: j?.data?.total, status: j?.data?.items?.[0]?.status, no: j?.data?.items?.[0]?.allotOutNo, inbound: j?.data?.items?.[0]?.inboundNo};
          }
          return out;
        }""",
        ctx.vars["out_no"],
    )
    print("ALLOT_STATUS:", json.dumps(data, ensure_ascii=False)[:3000])


def dump_menus(ctx):
    """输出当前可见的菜单项与按钮。"""
    page = ctx.page
    items = page.locator('[role="menuitem"]:visible')
    print("MENUITEMS:", [items.nth(i).inner_text().strip() for i in range(items.count())])
    btns = page.locator('button:visible')
    print("VISIBLE_BUTTONS:", [btns.nth(i).inner_text().strip() for i in range(min(btns.count(), 80))])


def dump_all_dialogs(ctx):
    """输出全部可见弹窗的文本与按钮。"""
    page = ctx.page
    dialogs = page.locator('[role="dialog"]:visible')
    for i in range(dialogs.count()):
        d = dialogs.nth(i)
        print(f"DIALOG[{i}]:", d.inner_text().replace("\n", " | ")[:1200])
        btns = d.locator("button")
        print(f"BUTTONS[{i}]:", [btns.nth(j).inner_text().strip() for j in range(min(btns.count(), 20))])


def dump_dialog_inputs(ctx):
    """输出可见弹窗内的输入框与下拉。"""
    page = ctx.page
    dialogs = page.locator('[role="dialog"]:visible')
    d = dialogs.last
    inputs = d.locator("input")
    print("INPUTS:", [(inputs.nth(i).get_attribute("placeholder"), inputs.nth(i).get_attribute("aria-label"), inputs.nth(i).get_attribute("type")) for i in range(inputs.count())])
    selects = d.locator("select")
    print("SELECTS:", [selects.nth(i).get_attribute("aria-label") for i in range(selects.count())])


def dump_last_input_html(ctx):
    page = ctx.page
    d = page.locator('[role="dialog"]:visible').last
    print("INPUT_HTML:", d.locator("input").first.evaluate("el => el.outerHTML"))
    print("FORM_HTML:", d.evaluate("el => el.innerHTML")[:2500])


def add_position_sku(ctx):
    """在新增SKU弹窗填写子SKU并保存，打印接口结果。"""
    page = ctx.page
    d = page.locator('[role="dialog"]:visible').last
    d.locator("input").first.fill(ctx.vars["sku"])
    with page.expect_response(
        lambda r: r.request.method in ("POST", "PUT") and "/api/" in r.url,
        timeout=30000,
    ) as info:
        d.get_by_role("button", name="保存", exact=True).click()
    resp = info.value
    print("SAVE:", resp.request.method, resp.url, resp.status)
    try:
        print("SAVE_BODY:", resp.text()[:500])
    except Exception:
        pass
    page.wait_for_timeout(3000)
    print("TOAST:", page.locator("body").inner_text()[-500:].replace("\n", " | "))


def retry_first_job(ctx):
    """重试任务队列首条任务。"""
    page = ctx.page
    page.evaluate("window.confirm = () => true")
    row = page.locator("table tbody tr").first
    row.get_by_role("button", name="重试", exact=True).click()
    page.wait_for_timeout(3000)
    print("ROW:", row.inner_text().replace("\n", " | ")[:300])


def dump_picker_options(ctx):
    """点开拣货人输入框，输出可见选项与弹窗文本。"""
    page = ctx.page
    dlg = page.locator('[role="dialog"]:visible').first
    inp = dlg.locator('input[aria-label="拣货人"]').first
    inp.click()
    page.wait_for_timeout(800)
    opts = page.locator('[role="option"]:visible')
    print("OPTIONS:", [opts.nth(i).inner_text().strip() for i in range(opts.count())][:40])
    print("LISTBOX:", page.locator('[role="listbox"]:visible').count())
    print("DIALOG_HTML:", dlg.inner_html()[:3000])


def dump_dialog_html(ctx):
    """用 evaluate 输出绑定拣货人弹窗 HTML，避免 locator 等待。"""
    page = ctx.page
    html = page.evaluate("() => { const ds=[...document.querySelectorAll('[role=dialog]')].filter(x=>{const r=x.getBoundingClientRect(); return r.width>0 && r.height>0}); return ds.length? ds[ds.length-1].outerHTML : '' }")
    print("DIALOG_HTML:", html[:8000])


def open_picker_dump(ctx):
    """点开拣货人 combobox，用 JS 输出选项，避免 locator 等待。"""
    page = ctx.page
    out = page.evaluate("""async () => {
        const i = document.querySelector('input[aria-label="拣货人"]');
        if (!i) return {error: 'no input'};
        i.focus(); i.click();
        await new Promise(r => setTimeout(r, 900));
        const opts = [...document.querySelectorAll('[role=option]')].filter(o => { const r = o.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
        const lbs = [...document.querySelectorAll('[role=listbox]')].filter(o => { const r = o.getBoundingClientRect(); return r.width > 0 && r.height > 0; });
        return { expanded: i.getAttribute('aria-expanded'), options: opts.map(o => o.innerText.trim()), listboxes: lbs.map(l => l.outerHTML.slice(0, 3000)) };
    }""")
    print("PICKER:", out)


def bind_picker(ctx):
    """绑定拣货人：选人后确定，打印提示与列表行。"""
    page = ctx.page
    page.locator('input[aria-label="拣货人"]').click()
    page.wait_for_selector('[role=listbox] [role=option]', state="visible", timeout=10000)
    page.get_by_role("option", name=ctx.vars["picker"], exact=True).click()
    dlg = page.locator('[role="dialog"]:visible').last
    dlg.get_by_role("button", name="确定", exact=True).click()
    page.wait_for_timeout(3000)
    body = page.locator("body").inner_text()
    print("TOAST:", body[-600:].replace("\n", " | "))
    row = page.locator("tr", has_text=ctx.vars["pkg_no"]).first
    print("ROW:", row.inner_text().replace("\n", " | ")[:500] if row.count() else "no row")


def dump_action_result(ctx):
    """动作后输出提示/弹窗/列表行。"""
    page = ctx.page
    page.wait_for_timeout(2500)
    dlg = page.locator('[role="dialog"]:visible')
    if dlg.count():
        print("DIALOG:", dlg.last.inner_text().replace("\n", " | ")[:500])
        print("DIALOG_BUTTONS:", [dlg.last.get_by_role("button").nth(i).inner_text().strip() for i in range(dlg.last.get_by_role("button").count())])
    body = page.locator("body").inner_text()
    print("TOAST:", body[-400:].replace("\n", " | "))
    row = page.locator("tr", has_text=ctx.vars["pkg_no"]).first
    print("ROW:", row.inner_text().replace("\n", " | ")[:600] if row.count() else "no row")


def y11_tab_search(ctx):
    """切换指定页签并按包裹号查询，输出命中与首个行文本。"""
    page = ctx.page
    tab = ctx.vars.get("tab", "已推送")
    page.get_by_role("tab", name=tab, exact=True).click()
    page.wait_for_timeout(600)
    page.get_by_role("textbox", name="包裹编号", exact=True).fill(ctx.vars["pkg_no"])
    page.get_by_role("button", name="查询", exact=True).click()
    page.wait_for_timeout(3000)
    body = page.locator("body").inner_text()
    print("TAB:", tab, "HAS_PKG:", ctx.vars["pkg_no"] in body)
    rows = page.locator("table tbody tr")
    for i in range(min(rows.count(), 3)):
        print("ROW:", rows.nth(i).inner_text().replace("\n", " | ")[:400])
    tabs = page.get_by_role("tab")
    print("TABS:", [tabs.nth(i).inner_text().strip() for i in range(tabs.count())])
    btns = page.get_by_role("button")
    print("BUTTONS:", [btns.nth(i).inner_text().strip() for i in range(min(btns.count(), 40))])


def dump_inputs_buttons(ctx):
    """输出当前可见的输入控件与按钮。"""
    page = ctx.page
    page.wait_for_timeout(1500)
    print("URL:", page.url)
    data = page.evaluate("""() => {
      const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
      return {
        inputs: [...document.querySelectorAll('input,select,textarea')].filter(vis).map(e => ({tag: e.tagName, type: e.type, ph: e.placeholder, al: e.getAttribute('aria-label'), name: e.name, val: e.value})),
        buttons: [...document.querySelectorAll('button')].filter(vis).map(e => e.innerText.trim()).filter(Boolean)
      };
    }""")
    print("INPUTS:", data["inputs"])
    print("BUTTONS:", data["buttons"][:80])


def scan_package(ctx):
    """核单页扫描包裹编号并输出载入结果。"""
    page = ctx.page
    inp = page.locator('input[placeholder="扫描后回车"]').first
    scan_no = ctx.vars.get("scan_no") or ctx.vars["pkg_no"]
    inp.fill(scan_no)
    inp.press("Enter")
    page.wait_for_timeout(2500)
    print("URL:", page.url, "SCAN:", scan_no)
    body = page.locator("body").inner_text()
    print("BODY_TAIL:", body[-1200:].replace("\n", " | "))
    rows = page.locator("table tbody tr")
    print("ROWS:", rows.count())
    for i in range(min(rows.count(), 5)):
        print("ROW:", rows.nth(i).inner_text().replace("\n", " | ")[:250])
    inputs = page.evaluate("""() => [...document.querySelectorAll('input')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0}).map(e=>({ph:e.placeholder,val:e.value,checked:e.checked}))""")
    print("INPUTS:", inputs)


def check_scan_try(ctx):
    """核单工作台选仓库后依次尝试扫描包裹/跟踪号/出库号。"""
    page = ctx.page
    try:
        page.select_option('select[aria-label="出库仓"]', label="美西海外仓")
        page.wait_for_timeout(800)
        print("WAREHOUSE_SELECTED")
    except Exception as exc:
        print("WAREHOUSE_ERR:", repr(exc))
    inp = page.locator('input[placeholder="扫描后回车"]').first
    cands = [ctx.vars.get("pkg_no"), ctx.vars.get("tracking_no"), ctx.vars.get("out_no")]
    for c in [x for x in cands if x]:
        inp.fill(c)
        inp.press("Enter")
        page.wait_for_timeout(2000)
        body = page.locator("body").inner_text()
        found = "未找到待核单的包裹编号" not in body
        print("SCAN:", c, "FOUND:", found)
        print("BODY_TAIL:", body[-500:].replace("\n", " | "))
        if found:
            print("ROWS:", page.locator("table tbody tr").count())
            break


def check_observe(ctx):
    """核单页选仓扫描包裹，等待加载后输出商品行与输入值。"""
    page = ctx.page
    page.select_option('select[aria-label="出库仓"]', label="美西海外仓")
    page.wait_for_timeout(800)
    inp = page.locator('input[placeholder="扫描后回车"]').first
    inp.fill(ctx.vars["pkg_no"])
    inp.press("Enter")
    page.wait_for_timeout(5000)
    body = page.locator("body").inner_text()
    print("BODY_TAIL:", body[-1500:].replace("\n", " | "))
    rows = page.locator("table tbody tr")
    for i in range(min(rows.count(), 5)):
        print("ROW:", rows.nth(i).inner_text().replace("\n", " | ")[:300])
    inputs = page.evaluate("""() => [...document.querySelectorAll('input')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0}).map((e,i)=>({i,ph:e.placeholder,val:e.value,checked:e.checked,type:e.type}))""")
    print("INPUTS:", inputs)
    print("HAS_WEIGHT_LABEL:", "称重重量" in body)


def check_complete(ctx):
    """核单页选仓、扫描包裹并点击核单完成，输出确认弹窗。"""
    page = ctx.page
    page.select_option('select[aria-label="出库仓"]', label="美西海外仓")
    page.wait_for_timeout(800)
    inp = page.locator('input[placeholder="扫描后回车"]').first
    inp.fill(ctx.vars["pkg_no"])
    inp.press("Enter")
    page.wait_for_timeout(5000)
    page.get_by_role("button", name="核单完成", exact=True).click()
    page.wait_for_timeout(1500)
    page.get_by_role("button", name="确认", exact=True).last.click()
    page.wait_for_timeout(3000)
    body = page.locator("body").inner_text()
    print("BODY_TAIL:", body[-700:].replace("\n", " | "))


def retry_job(ctx):
    """调用海外仓任务队列重试接口，输出响应。"""
    page = ctx.page
    job_id = ctx.vars["job_id"]
    res = page.evaluate("""async (id) => {
        const r = await fetch(`/api/v1/jobs/${id}/retry`, {method: 'POST', credentials: 'include'});
        return {status: r.status, body: await r.text()};
    }""", job_id)
    print("RETRY:", res)
