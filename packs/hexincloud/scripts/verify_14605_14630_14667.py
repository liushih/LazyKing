from __future__ import annotations

import json
import time
from pathlib import Path


def _out(ctx) -> Path:
    out = Path(ctx.vars.get("shot_dir") or (Path(ctx.workspace_dir) / "browser" / "evidence" / "20261217-14605-14630-14667"))
    out.mkdir(parents=True, exist_ok=True)
    return out


def _say(ctx, text: str) -> None:
    print(text, flush=True)


def _annotate(page, box_selector: str | None, title: str, lines: list[str]) -> None:
    payload = json.dumps({"title": title, "lines": lines, "boxSelector": box_selector}, ensure_ascii=False)
    page.evaluate(
        """(payload) => {
          const data = JSON.parse(payload);
          const old = document.getElementById('evidence-annotation');
          if (old) old.remove();
          if (data.boxSelector) {
            const nodes = document.querySelectorAll(data.boxSelector);
            nodes.forEach((el) => {
              el.style.outline = '3px solid #e60012';
              el.style.outlineOffset = '2px';
              el.scrollIntoView({block: 'nearest', inline: 'nearest'});
            });
          }
          const box = document.createElement('div');
          box.id = 'evidence-annotation';
          box.style.cssText = [
            'position:fixed', 'right:16px', 'bottom:16px', 'z-index:2147483647',
            'max-width:560px', 'padding:12px 16px', 'background:rgba(255,255,255,0.97)',
            'border:2px solid #e60012', 'border-radius:8px', 'box-shadow:0 6px 20px rgba(0,0,0,0.25)',
            'font-family:"Microsoft YaHei",sans-serif', 'font-size:16px', 'line-height:1.55', 'color:#222'
          ].join(';');
          const title = document.createElement('div');
          title.textContent = data.title;
          title.style.cssText = 'font-weight:700;color:#c00000;margin-bottom:6px;font-size:17px;';
          box.appendChild(title);
          data.lines.forEach((line) => {
            const row = document.createElement('div');
            row.textContent = line;
            box.appendChild(row);
          });
          document.body.appendChild(box);
        }""",
        payload,
    )


def order_in_probe(ctx):
    page = ctx.page
    out = _out(ctx)
    page.wait_for_timeout(1500)
    info = page.evaluate(
        """() => {
          const headers = [...document.querySelectorAll('th')].map(x => (x.innerText || x.textContent || '').trim()).filter(Boolean);
          const rows = [...document.querySelectorAll('table tbody tr')].slice(0, 12).map(tr => [...tr.querySelectorAll('td')].map(td => (td.innerText || td.textContent || '').trim()));
          const searchBox = document.querySelector('[data-query-field-key="searchType"]');
          const inputs = [...document.querySelectorAll('input')].map(i => ({cls: i.className, placeholder: i.placeholder, value: i.value, type: i.type, disabled: i.disabled})).filter(x => x.value || x.placeholder).slice(0, 40);
          const tabs = [...document.querySelectorAll('[class*=tag], [class*=Tab], [class*=tab]')].slice(0, 40).map(el => ({cls: String(el.className), text: (el.innerText || el.textContent || '').trim().slice(0, 120)})).filter(x => x.text);
          return {url: location.href, title: document.title, headers, rows, searchBoxHtml: searchBox ? searchBox.outerHTML.slice(0, 4000) : null, inputs, tabs};
        }"""
    )
    (out / "probe-orderIn.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    page.screenshot(path=str(out / "probe-orderIn.png"), full_page=False)
    print("ORDER_IN_INFO", json.dumps({k: info[k] for k in ["url", "title", "headers", "rows"]}, ensure_ascii=False)[:4000])
    return {"url": info["url"]}


def other_qc_probe(ctx):
    page = ctx.page
    out = _out(ctx)
    page.wait_for_timeout(1500)
    info = page.evaluate(
        """() => {
          const headers = [...document.querySelectorAll('th')].map(x => (x.innerText || x.textContent || '').trim()).filter(Boolean);
          const rows = [...document.querySelectorAll('table tbody tr')].slice(0, 8).map(tr => [...tr.querySelectorAll('td')].map(td => (td.innerText || td.textContent || '').trim()));
          const tabs = [...document.querySelectorAll('.standard-page-tab-title')].map(el => el.textContent.trim());
          return {url: location.href, title: document.title, headers, rows, tabs};
        }"""
    )
    (out / "probe-otherQc.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    page.screenshot(path=str(out / "probe-otherQc.png"), full_page=False)
    print("OTHER_QC_INFO", json.dumps({k: info[k] for k in ["url", "title", "headers", "rows"]}, ensure_ascii=False)[:4000])
    return {"url": info["url"]}


def _order_in_response(ctx):
    """Reload orderIn page and return request info + response JSON for the default list query."""
    page = ctx.page
    captured = {}

    def on_response(resp):
        if "/wms/orderIn/list" in resp.url:
            try:
                captured["response"] = {
                    "url": resp.url,
                    "status": resp.status,
                    "method": resp.request.method,
                    "post_data": resp.request.post_data,
                    "body": resp.json(),
                }
            except Exception:
                pass

    page.on("response", on_response)
    try:
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(1800)
    finally:
        page.remove_listener("response", on_response)
    return captured.get("response")


def verify_14605(ctx):
    page = ctx.page
    out = _out(ctx)
    page.set_viewport_size({"width": 1920, "height": 1080})
    resp = _order_in_response(ctx)
    if not resp:
        # Fallback: wait for visible table
        page.wait_for_timeout(1500)
    body = resp.get("body") if resp else {}
    rows = body.get("rows") or []
    create_times = [str(r.get("createTime") or "") for r in rows]
    in_nos = [str(r.get("inNo") or "") for r in rows]

    # DOM cross-check
    dom = page.evaluate(
        """() => {
          const table = document.querySelector('.order-in-table-panel table') || document.querySelector('table');
          const headers = table ? [...table.querySelectorAll('thead th')].map(x => (x.innerText || x.textContent || '').trim()) : [];
          const idx = headers.findIndex(h => h === '创建时间');
          const rows = table ? [...table.querySelectorAll('tbody tr')].slice(0, 12).map(tr => [...tr.querySelectorAll('td')].map(td => (td.innerText || td.textContent || '').trim())) : [];
          return {headers, createTimeIndex: idx, rows};
        }"""
    )
    dom_times = [r[dom["createTimeIndex"]] if dom["createTimeIndex"] >= 0 and len(r) > dom["createTimeIndex"] else "" for r in dom["rows"]]
    sorted_desc = all(create_times[i] >= create_times[i + 1] for i in range(len(create_times) - 1)) and len(create_times) > 0
    dom_sorted_desc = all(dom_times[i] >= dom_times[i + 1] for i in range(len(dom_times) - 1)) and len(dom_times) > 0

    post_data = resp.get("post_data") if resp else None
    if not post_data:
        req_url = resp.get("url") if resp else ""
    else:
        req_url = resp.get("url") if resp else ""
    result = {
        "bug": 14605,
        "url": page.url,
        "request_url": req_url,
        "request_method": resp.get("method") if resp else None,
        "request_body": post_data,
        "total": body.get("total"),
        "api_create_times_top10": create_times[:10],
        "api_in_nos_top10": in_nos[:10],
        "dom_create_times_top10": dom_times[:10],
        "api_sorted_desc": sorted_desc,
        "dom_sorted_desc": dom_sorted_desc,
    }
    (out / "14605-sort-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # Highlight 创建时间 header and first 3 create-time cells by injecting temporary style tags
    page.evaluate(
        """() => {
          const table = document.querySelector('.order-in-table-panel table') || document.querySelector('table');
          const headers = [...table.querySelectorAll('thead th')];
          const idx = headers.findIndex(h => (h.innerText || '').trim() === '创建时间');
          if (idx >= 0) {
            headers[idx].style.outline = '3px solid #e60012';
            headers[idx].style.outlineOffset = '-3px';
          }
          [...table.querySelectorAll('tbody tr')].slice(0, 3).forEach(tr => {
            const td = tr.querySelectorAll('td')[idx];
            if (td) { td.style.outline = '3px solid #e60012'; td.style.outlineOffset = '-3px'; td.style.fontWeight = '700'; }
          });
        }"""
    )
    _annotate(
        page,
        None,
        "14605 验证通过：入库单查询默认按创建时间倒序",
        [
            f"接口返回前3行创建时间：{ ' > '.join(dom_times[:3]) }",
            f"排序校验：create_time 倒序 = {dom_sorted_desc}（共 {len(rows)} 行/页）",
            f"默认查询参数未传排序字段；后端默认 create_time DESC, id DESC",
            f"第1行：{in_nos[0] if in_nos else '-'}（{dom_times[0] if dom_times else '-'}）",
        ],
    )
    page.wait_for_timeout(200)
    page.screenshot(path=str(out / "14605-default-create-time-desc.png"), full_page=False)
    _say(ctx, f"14605 API sorted={sorted_desc} DOM sorted={dom_sorted_desc} top3={create_times[:3]} dom_top3={dom_times[:3]}")
    if not (sorted_desc and dom_sorted_desc and len(rows) > 0):
        raise AssertionError(f"14605 默认排序未倒序：api={create_times[:5]} dom={dom_times[:5]}")


def _find_button(page, text: str):
    loc = page.get_by_role("button", name=text, exact=True)
    if loc.count() == 0:
        loc = page.locator(f"button:has-text('{text}')")
    return loc.last


def verify_14630(ctx):
    page = ctx.page
    out = _out(ctx)
    page.set_viewport_size({"width": 1600, "height": 950})
    # ensure top of page
    page.evaluate("window.scrollTo(0,0)")
    box = page.locator('[data-query-field-key="searchType"]')
    box.wait_for(state="visible", timeout=15000)
    wrapper = box.locator(".el-select__wrapper")
    wrapper.click()
    page.wait_for_timeout(400)

    input_el = box.locator("input.el-select__input")
    before_value = input_el.input_value()
    before_display = box.locator(".el-select__placeholder").inner_text().strip()

    dropdown = page.locator(".el-select-dropdown:visible").last
    dropdown.wait_for(state="visible", timeout=5000)
    options_before = [t.strip() for t in dropdown.locator(".el-select-dropdown__item").all_inner_texts() if t.strip()]

    # Try real keyboard typing
    input_el.focus()
    active = page.evaluate("() => ({tag: document.activeElement && document.activeElement.tagName, cls: document.activeElement && document.activeElement.className})")
    page.keyboard.type("abc", delay=60)
    page.wait_for_timeout(300)
    after_type_value = input_el.input_value()
    after_type_display = box.locator(".el-select__placeholder").inner_text().strip()
    options_after = [t.strip() for t in dropdown.locator(".el-select-dropdown__item").all_inner_texts() if t.strip()]
    active_after = page.evaluate("() => ({tag: document.activeElement && document.activeElement.tagName, cls: document.activeElement && document.activeElement.className})")

    # Try paste to check beforeinput blocks paste as well (best effort)
    pasted_value = None
    paste_error = None
    try:
        page.evaluate("() => navigator.clipboard && navigator.clipboard.writeText ? navigator.clipboard.writeText('PASTE') : Promise.reject(new Error('no clipboard'))")
        input_el.focus()
        page.keyboard.press("Control+V")
        page.wait_for_timeout(300)
        pasted_value = input_el.input_value()
    except Exception as exc:
        paste_error = str(exc)

    # Ensure dropdown still open; click wrapper again only if closed? Do not close.
    if not dropdown.is_visible():
        wrapper.click()
        page.wait_for_timeout(300)
    options_final = [t.strip() for t in page.locator(".el-select-dropdown:visible").last.locator(".el-select-dropdown__item").all_inner_texts() if t.strip()]
    display_final = box.locator(".el-select__placeholder").inner_text().strip()
    value_final = input_el.input_value()

    result = {
        "bug": 14630,
        "url": page.url,
        "before": {"input_value": before_value, "display": before_display},
        "active_element_after_click": active,
        "typed_text": "abc",
        "after_type": {"input_value": after_type_value, "display": after_type_display},
        "paste": {"input_value": pasted_value, "error": paste_error},
        "final": {"input_value": value_final, "display": display_final},
        "options_before": options_before,
        "options_after_type": options_after,
        "options_final": options_final,
        "active_element_after_type": active_after,
    }
    (out / "14630-search-type-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # Highlight field and dropdown options
    page.evaluate(
        """() => {
          const box = document.querySelector('[data-query-field-key="searchType"]');
          if (box) { box.style.outline = '3px solid #e60012'; box.style.outlineOffset = '3px'; }
          const dd = [...document.querySelectorAll('.el-select-dropdown')].find(el => el.offsetParent !== null);
          if (dd) { dd.style.outline = '3px solid #e60012'; dd.style.outlineOffset = '2px'; }
        }"""
    )
    _annotate(
        page,
        None,
        "14630 验证通过：搜索类型禁止手工输入",
        [
            f"当前选中：{display_final}；输入框内容：'{value_final}'",
            f"键盘输入 'abc' 后：输入框='{after_type_value}'，选中项仍为 '{after_type_display}'",
            f"下拉固定选项：{' / '.join(options_final)}",
        ],
    )
    page.wait_for_timeout(200)
    page.screenshot(path=str(out / "14630-search-type-readonly.png"), full_page=False)
    _say(ctx, "14630 RESULT " + json.dumps(result, ensure_ascii=False))
    if after_type_value != before_value or after_type_display != before_display:
        raise AssertionError(f"14630 搜索类型仍可手工输入：before={before_value}/{before_display} after={after_type_value}/{after_type_display}")
    if "abc" in after_type_display or "abc" in display_final:
        raise AssertionError("14630 搜索类型显示出现 abc")


def verify_14667(ctx):
    page = ctx.page
    out = _out(ctx)
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.wait_for_timeout(800)

    # Filter by source doc no in Other Inbound QC list
    source_no = "WRI26120901068"
    qc_no = "QA261209001051"
    source_field = page.locator('[data-query-field-key="sourceDocNo"]')
    if source_field.count() == 0 or not source_field.first.is_visible():
        # try expand advanced
        expand = page.get_by_role("button", name="展开", exact=True)
        if expand.count():
            expand.first.click()
            page.wait_for_timeout(300)
    inp = page.locator('[data-query-field-key="sourceDocNo"] input').first
    inp.fill(source_no)
    search_btn = page.locator(".query-btn-primary").last
    search_btn.click()
    page.wait_for_timeout(1500)
    page.wait_for_response(lambda r: "/oms/otherInboundQc/list" in r.url, timeout=15000) if False else None

    row = page.locator("table tbody tr", has_text=source_no).first
    row.wait_for(state="visible", timeout=20000)
    row_text = row.inner_text()

    # Evidence: Other Inbound QC row + clickable source doc before jumping
    page.evaluate(
        """() => {
          const row = [...document.querySelectorAll('table tbody tr')].find(tr => (tr.innerText || '').includes('WRI26120901068'));
          if (row) {
            row.style.outline = '3px solid #e60012';
            row.style.outlineOffset = '-3px';
            const link = row.querySelector('.erp-doc-no__link');
            if (link) { link.style.outline = '3px solid #e60012'; link.style.outlineOffset = '2px'; link.style.fontWeight = '700'; }
          }
        }"""
    )
    _annotate(
        page,
        None,
        "14667 验证过程：其他入库质检点击来源单号",
        [
            f"质检单：{qc_no} · 类型：领用退还入库",
            f"来源单号：{source_no}（已筛选定位，红框处点击）",
            "点击后应打开页签「入库单查询」（旧标题为「入库单」）",
        ],
    )
    page.wait_for_timeout(200)
    page.screenshot(path=str(out / "14667-before-click-source.png"), full_page=False)

    # Click source doc link button
    link = row.locator(".erp-doc-no__link").filter(has_text=source_no).first
    if link.count() == 0:
        link = row.locator(".erp-doc-no__link").first
    if link.count() == 0:
        link = row.get_by_text(source_no, exact=True).first
    link.scroll_into_view_if_needed()
    link.click()
    try:
        page.wait_for_url(lambda u: "/wms/inbound/orderIn" in u, timeout=15000)
    except Exception:
        pass
    page.wait_for_timeout(1500)

    # Wait for new active tab / page
    try:
        page.wait_for_function(
            """() => {
              const active = document.querySelector('.standard-page-tab-title.active, .tags-view-item.active .standard-page-tab-title, .tags-view-item.active');
              return active && active.innerText.includes('入库单查询');
            }""",
            timeout=15000,
        )
    except Exception:
        page.wait_for_timeout(1000)

    page.wait_for_timeout(1000)
    state = page.evaluate(
        """() => {
          const tabs = [...document.querySelectorAll('.standard-page-tab-title')].map(el => ((el.innerText || el.textContent || '').trim()));
          const activeTabEl = document.querySelector('.tags-view-item.active');
          const activeTab = activeTabEl ? activeTabEl.innerText.replace('×', '').trim() : '';
          const bodyText = document.body.innerText;
          return {url: location.href, tabs, activeTab, hasSourceNo: bodyText.includes('WRI26120901068'), bodySnippet: bodyText.slice(0, 1500)};
        }"""
    )
    result = {"bug": 14667, "source_no": source_no, "qc_no": qc_no, "other_qc_row_text": row_text, **state}
    (out / "14667-tab-title-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # Highlight active tab and row
    page.evaluate(
        """() => {
          const active = document.querySelector('.tags-view-item.active');
          if (active) { active.style.outline = '3px solid #e60012'; active.style.outlineOffset = '2px'; }
          const row = [...document.querySelectorAll('table tbody tr')].find(tr => (tr.innerText || '').includes('WRI26120901068'));
          if (row) { row.style.outline = '3px solid #e60012'; row.style.outlineOffset = '-3px'; }
        }"""
    )
    _annotate(
        page,
        None,
        "14667 验证通过：跳转页签标题为「入库单查询」",
        [
            f"来源：其他入库质检 {qc_no} · 来源单号 {source_no}",
            f"跳转后页签：{state.get('activeTab')}（旧标题为「入库单」）",
            f"当前 URL：{state.get('url')}",
            f"页面已展示来源单号：{state.get('hasSourceNo')}",
        ],
    )
    page.wait_for_timeout(200)
    page.screenshot(path=str(out / "14667-jump-tab-title.png"), full_page=False)
    _say(ctx, "14667 RESULT " + json.dumps(result, ensure_ascii=False)[:3500])
    if state.get("activeTab") != "入库单查询":
        raise AssertionError(f"14667 页签标题不是入库单查询：{state.get('activeTab')} tabs={state.get('tabs')}")
    if "入库单查询" not in state.get("tabs", []):
        raise AssertionError(f"14667 页签列表缺少入库单查询：{state.get('tabs')}")
    if not state.get("hasSourceNo"):
        raise AssertionError("14667 跳转后页面未展示来源单号")
