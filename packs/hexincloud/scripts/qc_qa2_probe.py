from pathlib import Path
"""质检列表/详情探测：打印表格行文本与详情页标签，用于沉淀演示流程。"""


def dump(ctx):
    page = ctx.page
    rows = page.locator("table tbody tr").all_inner_texts()
    print("rows:", len(rows))
    for t in rows[:20]:
        print(repr(" | ".join(x.strip() for x in t.splitlines() if x.strip())[:300]))
    heads = page.locator("table thead th").all_inner_texts()
    print("heads:", [h.strip() for h in heads])
    return {}


def try_check_deep(ctx):
    page = ctx.page
    row = page.locator("table tbody tr").filter(has_text="WOS26120401005").first
    row.locator("input.standard-checkbox").first.check()
    page.get_by_role("button", name="核单", exact=True).first.click()
    page.wait_for_timeout(1200)
    print("menu:", [b.strip() for b in page.locator(".el-dropdown-menu:visible li, .row-action-menu:visible button, .el-popper:visible button").all_inner_texts()])
    html = page.evaluate("""
      () => {
        const els = [...document.querySelectorAll('.el-dropdown-menu, .el-popper')].filter(e => {
          const st = getComputedStyle(e); const r = e.getBoundingClientRect();
          return st.display !== 'none' && st.visibility !== 'hidden' && r.height > 0;
        });
        return els.map(e => e.outerHTML.slice(0, 1500));
      }
    """)
    for h in html:
        print("popper html:", h)
    try:
        with page.expect_response(lambda r: "checkTask" in r.url, timeout=8000) as info:
            page.locator(".el-dropdown-menu:visible li").filter(has_text="单SKU核单").first.click(force=True)
        resp = info.value
        print("check resp:", resp.url, resp.status, resp.text()[:300])
    except Exception as e:
        print("no check response:", e)
        page.screenshot(path=str(Path(ctx.workspace_dir) / "browser" / "probes" / "gate-check-after.png"), full_page=False)
    page.wait_for_timeout(300)
    print("pages:", [p.url for p in page.context.pages])
    info = page.evaluate("""
      () => {
        const out = [];
        for (const el of document.querySelectorAll('.el-overlay, .el-dialog, .el-message, .el-notification, .el-message-box, [class*="modal"], [class*="dialog"], [class*="drawer"]')) {
          const r = el.getBoundingClientRect();
          const st = getComputedStyle(el);
          if (st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0) {
            out.push({cls: el.className, text: (el.innerText || '').trim().slice(0, 300)});
          }
        }
        return {url: location.href, overlays: out, tail: (document.body.innerText || '').slice(-500)};
      }
    """)
    print("url:", info["url"])
    for o in info["overlays"][-10:]:
        print("overlay:", o["cls"], "=>", o["text"].replace("\n", " | "))
    print("tail:", info["tail"].replace("\n", " | "))
    page.screenshot(path=str(Path(ctx.workspace_dir) / "browser" / "probes" / "gate-check.png"), full_page=False)
    return {}


def proc_probe(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(2000)
    row = page.locator("table tbody tr").filter(has_text="JGN202612041004").first
    row.wait_for(state="visible", timeout=30000)
    print("row:", " | ".join(x.strip() for x in row.inner_text().splitlines() if x.strip())[:400])
    print("row buttons:", [b.strip() for b in row.get_by_role("button").all_inner_texts()])
    row.locator("input.standard-checkbox").first.check()
    page.wait_for_timeout(800)
    btns = page.locator("button:visible").all_inner_texts()
    print("toolbar:", [b.strip() for b in btns if b.strip()][-25:])
    try:
        row.get_by_role("button", name="更多", exact=True).first.click(timeout=3000)
        page.wait_for_timeout(500)
        print("more:", [b.strip() for b in page.locator(".row-action-menu:visible button").all_inner_texts()])
        page.keyboard.press("Escape")
    except Exception as e:
        print("more err:", e)
    return {}


def try_submit(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.wait_for_load_state("domcontentloaded")
    row = page.locator("table tbody tr").filter(has_text="JGN202612041004").first
    row.wait_for(state="visible", timeout=30000)
    row.locator("input.standard-checkbox").first.check()
    page.wait_for_timeout(800)
    target = page.get_by_role("button", name="提交加工", exact=True).first
    if target.count() and target.is_visible():
        print("提交加工 in toolbar")
        target.click()
    else:
        print("提交加工 not in toolbar; open more")
        row.get_by_role("button", name="更多", exact=True).first.click()
        page.wait_for_timeout(600)
        items = page.locator(".row-action-menu:visible button").all_inner_texts()
        print("more:", [b.strip() for b in items])
        page.locator(".row-action-menu:visible").get_by_role("button", name="提交加工", exact=True).first.click()
    page.wait_for_timeout(2500)
    print("dialogs:", [t.strip()[:200] for t in page.locator(".el-dialog:visible").all_inner_texts()])
    print("messages:", [t.strip()[:300] for t in page.locator(".el-message:visible, .el-notification:visible").all_inner_texts()])
    return {}


def try_submit_deep(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.wait_for_load_state("domcontentloaded")
    row = page.locator("table tbody tr").filter(has_text="JGN202612041004").first
    row.wait_for(state="visible", timeout=30000)
    row.locator("input.standard-checkbox").first.check()
    page.wait_for_timeout(800)
    page.get_by_role("button", name="提交加工", exact=True).first.click()
    page.wait_for_timeout(5000)
    info = page.evaluate("""
      () => {
        const out = [];
        for (const el of document.querySelectorAll('.el-overlay, .el-dialog, .el-message, .el-notification, .el-message-box, [class*="modal"], [class*="dialog"]')) {
          const r = el.getBoundingClientRect();
          const st = getComputedStyle(el);
          if (st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0) {
            out.push({cls: el.className, text: (el.innerText || '').trim().slice(0, 400)});
          }
        }
        return {url: location.href, overlays: out, tail: (document.body.innerText || '').slice(-400)};
      }
    """)
    print("url:", info["url"])
    for o in info["overlays"][-10:]:
        print("overlay:", o["cls"], "=>", o["text"].replace("\n", " | "))
    print("tail:", info["tail"].replace("\n", " | "))
    page.screenshot(path=str(Path(ctx.workspace_dir) / "browser" / "probes" / "gate-submit.png"), full_page=False)
    return {}


def try_submit_confirm(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/processingOrder")
    page.wait_for_load_state("domcontentloaded")
    row = page.locator("table tbody tr").filter(has_text="JGN202612041004").first
    row.wait_for(state="visible", timeout=30000)
    row.locator("input.standard-checkbox").first.check()
    page.wait_for_timeout(800)
    page.get_by_role("button", name="提交加工", exact=True).first.click()
    modal = page.locator("section.standard-modal:visible").filter(has_text="提交加工").first
    modal.wait_for(state="visible", timeout=15000)
    qty_inputs = modal.locator("input.el-input__inner")
    print("inputs:", [(qty_inputs.nth(i).input_value()) for i in range(qty_inputs.count())])
    try:
        with page.expect_response(lambda r: "/processingOrder/submit" in r.url or "submit" in r.url, timeout=20000) as info:
            modal.get_by_role("button", name="确定", exact=True).click()
        resp = info.value
        print("submit resp:", resp.url, resp.status, resp.text()[:400])
    except Exception as e:
        print("no submit response:", e)
    page.wait_for_timeout(500)
    print("messages:", [t.strip()[:300] for t in page.locator(".el-message:visible, .el-notification:visible").all_inner_texts()])
    print("modal tail:", (modal.inner_text()[:300] if modal.count() else "-"))
    page.screenshot(path=str(Path(ctx.workspace_dir) / "browser" / "probes" / "gate-submit-confirm.png"), full_page=False)
    return {}


def waitcheck_tools(ctx):
    page = ctx.page
    row = page.locator("table tbody tr").filter(has_text="WOS26120401005").first
    row.locator("input.standard-checkbox").first.check()
    page.wait_for_timeout(800)
    btns = page.locator("button:visible").all_inner_texts()
    print("visible buttons:", [b.strip() for b in btns if b.strip()])
    return {}


def row_buttons(ctx):
    page = ctx.page
    rows = page.locator("table tbody tr").filter(has_text="WOS26120401005")
    n = rows.count()
    print("rows:", n)
    for i in range(n):
        row = rows.nth(i)
        print(repr(" | ".join(x.strip() for x in row.inner_text().splitlines() if x.strip())[:400]))
        btns = row.get_by_role("button").all_inner_texts()
        print("  buttons:", [b.strip() for b in btns])
        details = row.locator("button").evaluate_all(
            "els => els.map(e => [e.innerText.trim(), e.getAttribute('title'), e.getAttribute('aria-label'), e.className])"
        )
        print("  button details:", details)
        try:
            row.get_by_role("button", name="更多", exact=True).first.click(timeout=3000)
            page.wait_for_timeout(500)
            items = page.locator(".row-action-menu:visible button").all_inner_texts()
            print("  more:", [b.strip() for b in items])
            page.keyboard.press("Escape")
        except Exception as e:
            print("  more err:", e)
    return {}


def tabs(ctx):
    page = ctx.page
    texts = page.locator(".picking-plan-status-tabs .delivery-status-tab").all_inner_texts()
    print("tabs:", [t.strip() for t in texts])
    return {}


def dump_detail(ctx):
    page = ctx.page
    urls = page.evaluate(
        "() => performance.getEntriesByType('resource').map(e => e.name).filter(n => /packageQc|qc/i.test(n))"
    )
    print("== api urls ==")
    for u in urls[-30:]:
        print(u)
    text = page.locator("body").inner_text()
    print("== body text ==")
    print(text[:3000])
    return {}


def js_files(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/outbound/outboundB2d")
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(2500)
    urls = page.evaluate("() => performance.getEntriesByType('resource').map(e => e.name).filter(n => n.endsWith('.js'))")
    for u in urls:
        print(u)
    return {}


def find_chunk(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/outbound/outboundB2d")
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(2500)
    hits = page.evaluate("""
      async () => {
        const urls = performance.getEntriesByType('resource').map(e => e.name).filter(n => n.endsWith('.js'));
        const out = [];
        for (const u of urls) {
          try {
            const t = await (await fetch(u)).text();
            if (t.includes('单SKU核单') || t.includes('核单称重')) out.push(u);
          } catch (e) {}
        }
        return out;
      }
    """)
    print("hits:", hits)
    return {}


def dump_page(ctx):
    page = ctx.page
    page.wait_for_timeout(4000)
    print("url:", page.url)
    print("body:", " | ".join(x.strip() for x in page.locator("body").inner_text().splitlines() if x.strip())[:2500])
    print("inputs:", page.locator("input:visible").count(), page.locator("input:visible").evaluate_all("els => els.map(e => [e.placeholder, e.type, e.value])"))
    print("buttons:", [b.strip() for b in page.locator("button:visible").all_inner_texts() if b.strip()][:40])
    return {}


def waitcheck_dump(ctx):
    page = ctx.page
    page.goto(ctx.vars["BASE_URL"] + "/wms/outbound/outboundB2d")
    page.wait_for_load_state("domcontentloaded")
    page.locator(".picking-plan-status-tabs").wait_for(state="visible", timeout=60000)
    with page.expect_response(lambda r: "/wms/pickingPlan/list" in r.url, timeout=60000) as info:
        page.locator(".picking-plan-status-tabs .delivery-status-tab").filter(has_text="核单装箱").first.click()
    print("resp url:", info.value.url)
    payload = info.value.json()
    rows = (payload.get("rows") or payload.get("data") or [])
    print("api rows:", len(rows))
    nos = [r.get("outboundOrderNo") or r.get("outNo") for r in rows][:10]
    print("first outbound:", nos)
    print("page rows:", page.locator("table tbody tr").count())
    texts = page.locator("table tbody tr").all_inner_texts()
    for t in texts[:5]:
        print("row:", " | ".join(x.strip() for x in t.splitlines() if x.strip())[:200])
    return {}
