from __future__ import annotations

import json
from pathlib import Path


def _out(ctx) -> Path:
    out = Path(ctx.vars.get("shot_dir") or (Path(ctx.workspace_dir) / "browser" / "evidence" / "20261218-14628"))
    out.mkdir(parents=True, exist_ok=True)
    return out


def _say(text: str) -> None:
    print(text, flush=True)


def _api(page, method: str, path: str, body=None):
    raw = page.evaluate(
        """async ({method, path, body}) => {
          const headers = {
            Authorization: 'Bearer ' + localStorage.getItem('Admin-Token'),
            clientid: 'e5cd7e4891bf95d1d19206ce24a7b32e',
            'Content-Type': 'application/json'
          };
          const res = await fetch('/dev-api' + path, {
            method,
            headers,
            body: body == null ? undefined : JSON.stringify(body)
          });
          return await res.text();
        }""",
        {"method": method, "path": path, "body": body},
    )
    try:
        return json.loads(raw)
    except Exception:
        return {"raw": raw}


def _payload(res):
    if isinstance(res, dict) and "data" in res and res.get("data") is not None:
        return res["data"]
    return res


def _annotate(page, box_selector: str | None, title: str, lines: list[str]) -> None:
    payload = json.dumps({"title": title, "lines": lines, "boxSelector": box_selector}, ensure_ascii=False)
    page.evaluate(
        """(payload) => {
          const data = JSON.parse(payload);
          const old = document.getElementById('evidence-annotation');
          if (old) old.remove();
          if (data.boxSelector) {
            document.querySelectorAll(data.boxSelector).forEach((el) => {
              el.style.outline = '3px solid #e60012';
              el.style.outlineOffset = '2px';
            });
            const first = document.querySelector(data.boxSelector);
            if (first) first.scrollIntoView({block: 'center', inline: 'nearest'});
          }
          const box = document.createElement('div');
          box.id = 'evidence-annotation';
          box.style.cssText = [
            'position:fixed', 'right:16px', 'bottom:16px', 'z-index:2147483647',
            'max-width:600px', 'padding:12px 16px', 'background:rgba(255,255,255,0.97)',
            'border:2px solid #e60012', 'border-radius:8px', 'box-shadow:0 6px 20px rgba(0,0,0,0.25)',
            'font-family:"Microsoft YaHei",sans-serif', 'font-size:16px', 'line-height:1.55', 'color:#222',
            'pointer-events:none'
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


def verify_detail_quantity(ctx):
    page = ctx.page
    out = _out(ctx)
    po_order_id = str(ctx.vars.get("po_order_id") or "920926468937244689")
    page.set_viewport_size({"width": 1600, "height": 1000})

    table = page.locator(".po-expected-inbound-info-table")
    table.wait_for(state="visible", timeout=20000)

    detail_res = _api(page, "POST", "/oms/access/poExpectedInboundInfo/detail", {"poOrderId": po_order_id})
    try:
        api_detail = _payload(detail_res) or {}
    except Exception:
        api_detail = {}
    if isinstance(api_detail, dict) and "raw" in api_detail:
        raise AssertionError(f"详情接口返回异常：{str(api_detail)[:500]}")
    api_rows = api_detail.get("inboundInfoList") or []
    _say(f"API inboundInfoList={json.dumps(api_rows, ensure_ascii=False)}")

    dom = table.evaluate(
        """(table) => {
          const headers = [...table.querySelectorAll('thead th')].map((th) => (th.innerText || th.textContent || '').trim());
          const rows = [...table.querySelectorAll('tbody tr')].map((tr) => [...tr.querySelectorAll('td')].map((td) => (td.innerText || td.textContent || '').trim()));
          return {headers, rows};
        }"""
    )
    headers = dom["headers"]
    qty_index = headers.index("数量") if "数量" in headers else -1
    in_no_index = headers.index("入库单号") if "入库单号" in headers else -1
    if qty_index < 0:
        raise AssertionError(f"入库信息表头缺少「数量」列：{headers}")
    if in_no_index < 0:
        raise AssertionError(f"入库信息表头缺少「入库单号」列：{headers}")

    wms_nums = {}
    expected_qty = []
    for row in api_rows:
        in_no = str(row.get("wmsInOrderNo") or "").strip()
        if not in_no:
            continue
        if row.get("inboundQty") is None:
            raise AssertionError(f"详情接口未返回入库单 {in_no} 的入库数量（OMS 可能未发布）：{json.dumps(row, ensure_ascii=False)}")
        expected_qty.append((in_no, int(row["inboundQty"])))
        list_res = _api(page, "GET", f"/wms/orderIn/list?inNo={in_no}&pageNum=1&pageSize=20")
        wms_rows = list_res.get("rows") if isinstance(list_res, dict) else None
        if wms_rows is None and isinstance(list_res, dict):
            data = list_res.get("data")
            wms_rows = data.get("rows") if isinstance(data, dict) else data
        match = next((r for r in (wms_rows or []) if str(r.get("inNo") or "").strip() == in_no), None)
        if not match or match.get("inNum") is None:
            raise AssertionError(f"未在 WMS 入库单列表查到 {in_no} 的 in_num：{str(list_res)[:500]}")
        wms_nums[in_no] = int(match["inNum"])
        if wms_nums[in_no] != int(row["inboundQty"]):
            raise AssertionError(f"{in_no} 入库数量不一致：详情={row['inboundQty']} WMS in_num={wms_nums[in_no]}")
    if not expected_qty:
        raise AssertionError("候选采购单没有已生成入库单的入库信息行")

    dom_by_in_no = {}
    for cells in dom["rows"]:
        if len(cells) <= max(qty_index, in_no_index):
            continue
        dom_by_in_no[cells[in_no_index]] = cells[qty_index]
    for in_no, qty in expected_qty:
        actual = dom_by_in_no.get(in_no)
        if actual != str(qty):
            raise AssertionError(f"页面数量列与接口不一致：{in_no} 期望 {qty}，实际 {actual}；DOM={dom['rows']}")
    blank_qty_cells = [cells[qty_index] for cells in dom["rows"] if len(cells) > in_no_index and not cells[in_no_index] in [x[0] for x in expected_qty]]
    if not blank_qty_cells or any(v not in ("-", "—") for v in blank_qty_cells):
        raise AssertionError(f"未生成入库单行的数量列应显示 -：{dom['rows']}")

    page.locator(".po-expected-inbound-info-table").scroll_into_view_if_needed()
    page.evaluate(
        """() => {
          const table = document.querySelector('.po-expected-inbound-info-table');
          if (!table) return;
          const headers = [...table.querySelectorAll('thead th')];
          const idx = headers.findIndex((th) => (th.innerText || '').trim() === '数量');
          if (idx >= 0) {
            headers[idx].style.outline = '3px solid #e60012';
            headers[idx].style.outlineOffset = '-3px';
            headers[idx].style.fontWeight = '700';
          }
          [...table.querySelectorAll('tbody tr')].forEach((tr) => {
            const td = tr.querySelectorAll('td')[idx];
            if (td) { td.style.outline = '3px solid #e60012'; td.style.outlineOffset = '-3px'; td.style.fontWeight = '700'; }
          });
        }"""
    )
    _annotate(
        page,
        ".po-expected-inbound-info-table",
        "14628 验证通过：预入库通知单详情入库信息新增「数量」列",
        [
            f"表头顺序：{'、'.join(headers)}",
            *[f"{in_no}：数量 {qty}（与 WMS wms_order_in.in_num 一致）" for in_no, qty in expected_qty],
            f"未生成入库单行的数量显示为「-」",
        ],
    )
    page.screenshot(path=str(out / "14628-detail-quantity.png"), full_page=False)

    result = {
        "bug": 14628,
        "scenario": "detail_inbound_quantity",
        "url": page.url,
        "headers": headers,
        "api_inbound_info": api_rows,
        "wms_order_in_nums": wms_nums,
        "dom_rows": dom["rows"],
        "expected_qty": expected_qty,
        "blank_qty_cells": blank_qty_cells,
        "passed": True,
    }
    (out / "14628-detail-quantity.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    _say(f"DETAIL_QTY_OK {json.dumps({'expected': expected_qty, 'dom_rows': dom['rows']}, ensure_ascii=False)}")
    return {"detail_result": str(out / "14628-detail-quantity.json")}


def verify_create_validation(ctx):
    page = ctx.page
    out = _out(ctx)
    page.set_viewport_size({"width": 1600, "height": 1000})
    submit_requests = []

    def on_request(req):
        if "/wms/orderIn/addPurchaseOrderIn" in req.url:
            submit_requests.append(req.url)

    page.on("request", on_request)
    try:
        table = page.locator(".order-in-edit-table")
        table.wait_for(state="visible", timeout=20000)
        row = table.locator("tbody tr").filter(has_text="MT200067-SK3-L2").first
        row.wait_for(state="visible", timeout=20000)

        headers = table.locator("thead th").all_inner_texts()
        location_header = next((h.strip() for h in headers if "库位" in h), "")
        required_mark = table.locator("thead th .required-mark").first
        if required_mark.count() == 0:
            raise AssertionError(f"库位表头缺少必填 * 标识：{headers}")
        required_text = required_mark.inner_text().strip()
        if required_text != "*":
            raise AssertionError(f"库位必填标识应为 *，实际：{required_text}")
        required_color = required_mark.evaluate("(el) => getComputedStyle(el).color")

        initial_missing = row.evaluate("(el) => el.classList.contains('order-in-row--missing-location')")
        if initial_missing:
            raise AssertionError("合格品数量为 0 时不应显示缺少库位")

        input_number = row.locator(".el-input-number input").first
        input_number.wait_for(state="visible", timeout=10000)
        input_number.click()
        input_number.fill("3")
        input_number.press("Tab")
        page.locator(".order-in-row--missing-location").first.wait_for(state="visible", timeout=10000)

        missing_span = row.locator(".order-in-location-missing").first
        missing_span.wait_for(state="visible", timeout=5000)
        missing_text = missing_span.inner_text().strip()
        missing_color = missing_span.evaluate("(el) => getComputedStyle(el).color")
        headers_trimmed = [h.strip() for h in headers]
        location_index = next((i for i, h in enumerate(headers_trimmed) if "库位" in h), 3)
        location_bg = row.locator("td").nth(location_index).evaluate(
            "(td) => getComputedStyle(td).backgroundColor"
        )
        input_has_missing_class = row.locator(".order-in-qty-input--missing-location").count() > 0
        if missing_text != "缺少库位":
            raise AssertionError(f"缺少库位文案异常：{missing_text}")
        if not input_has_missing_class:
            raise AssertionError("合格品数量输入框缺少缺少库位高亮样式")

        _annotate(
            page,
            ".order-in-edit-table",
            "14628 验证：库位必填 * 与缺少库位高亮",
            [
                f"库位列头：{location_header}",
                f"缺少库位行：{missing_text}（红色提示 + 红色浅底/输入框描边）",
                "合格品数量=3 > 可入库数量=2 时仍实时标红",
            ],
        )
        page.screenshot(path=str(out / "14628-create-missing-location.png"), full_page=False)

        submit_btn = page.locator(".order-in-create-actions .query-btn-primary").first
        submit_btn.wait_for(state="visible", timeout=10000)
        submit_btn.click()
        over_toast = page.locator(".el-message", has_text="已超出可入库数").last
        over_toast.wait_for(state="visible", timeout=15000)
        page.wait_for_function(
            "(el) => getComputedStyle(el).opacity === '1'",
            arg=over_toast.element_handle(),
            timeout=5000,
        )
        over_message = over_toast.inner_text().strip()
        expected_over = "SKU：MT200067-SK3-L2的入库数量3已超出可入库数2，超出1，请刷新页面获取最新可入库数"
        if over_message != expected_over:
            raise AssertionError(f"超出可入库数量提示异常：期望「{expected_over}」，实际「{over_message}」")
        page.screenshot(path=str(out / "14628-create-over-qty-toast.png"), full_page=False)
        over_toast.wait_for(state="hidden", timeout=10000)

        input_number.click()
        input_number.fill("1")
        input_number.press("Tab")
        page.wait_for_function(
            "(el) => el.value === '1'",
            arg=input_number.element_handle(),
            timeout=5000,
        )
        submit_btn.click()
        missing_toast = page.locator(".el-message", has_text="缺少库位，请检查").last
        missing_toast.wait_for(state="visible", timeout=15000)
        page.wait_for_function(
            "(el) => getComputedStyle(el).opacity === '1'",
            arg=missing_toast.element_handle(),
            timeout=5000,
        )
        missing_message = missing_toast.inner_text().strip()
        expected_missing = "SKU：MT200067-SK3-L2缺少库位，请检查"
        if missing_message != expected_missing:
            raise AssertionError(f"缺少库位提示异常：期望「{expected_missing}」，实际「{missing_message}」")
        page.screenshot(path=str(out / "14628-create-missing-location-toast.png"), full_page=False)

        if submit_requests:
            raise AssertionError(f"校验拦截时不应发起新增入库单请求：{submit_requests}")

        result = {
            "bug": 14628,
            "scenario": "create_order_in_validation",
            "url": page.url,
            "headers": [h.strip() for h in headers],
            "required_mark_text": required_text,
            "required_mark_color": required_color,
            "missing_location_text": missing_text,
            "missing_location_color": missing_color,
            "missing_location_cell_bg": location_bg,
            "input_missing_class": input_has_missing_class,
            "over_available_message": over_message,
            "missing_location_message": missing_message,
            "submit_requests": submit_requests,
            "passed": True,
        }
        (out / "14628-create-validation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        _say(f"CREATE_VALIDATION_OK {json.dumps(result, ensure_ascii=False)}")
        return {"create_result": str(out / "14628-create-validation.json")}
    finally:
        page.remove_listener("request", on_request)
