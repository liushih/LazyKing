"""T-18091 加工出库批量打印 SKU 浏览器真实点击流程步骤。"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

DIALOG = '[data-testid="outbound-sku-label-print-dialog"]'
SUBMIT_BTN = '[data-testid="outbound-sku-label-print-submit"]'
COPIES_INPUT = '[data-testid="outbound-sku-label-copies"]'
PRINT_TEXTS = '[data-testid="outbound-sku-label-print-texts"]'
SPECS = '[data-testid="outbound-sku-label-specs"]'
ENTRY_TEXT = "批量打印SKU"
OVER_LIMIT_TEXT = "单次最多打印 500 张标签，请减少勾选或打印数量"

_RECORDER_JS = r"""
(() => {
  if (window.__t18091RecorderReady) return;
  window.__t18091RecorderReady = true;
  window.__t18091PrintLog = [];
  const orig = window.getCLodop;
  let real = orig;
  const wraps = new WeakMap();
  const wrap = (lodop) => {
    if (!lodop || typeof lodop !== 'object') return lodop;
    if (wraps.has(lodop)) return wraps.get(lodop);
    const proxy = new Proxy(lodop, {
      get(target, prop) {
        const value = target[prop];
        if (typeof value !== 'function') return value;
        if (prop === 'PRINT_INIT') {
          return (...args) => {
            window.__t18091Task = String(args[0] ?? '');
            window.__t18091PrintLog.push({ type: 'PRINT_INIT', task: window.__t18091Task });
            return value.apply(target, args);
          };
        }
        if (prop === 'SET_PRINT_PAGESIZE') {
          return (...args) => {
            window.__t18091PrintLog.push({
              type: 'SET_PRINT_PAGESIZE',
              task: window.__t18091Task || '',
              args: args.map((v) => String(v))
            });
            return value.apply(target, args);
          };
        }
        if (prop === 'ADD_PRINT_IMAGE') {
          return (...args) => {
            const content = String(args[4] ?? '');
            window.__t18091PrintLog.push({
              type: 'ADD_PRINT_IMAGE',
              task: window.__t18091Task || '',
              len: content.length,
              head: content.slice(0, 160)
            });
            return value.apply(target, args);
          };
        }
        if (prop === 'PRINT') {
          return (...args) => {
            window.__t18091PrintLog.push({ type: 'PRINT', task: window.__t18091Task || '' });
            const result = value.apply(target, args);
            window.__t18091PrintLog.push({ type: 'PRINT_RESULT', task: window.__t18091Task || '', result: String(result) });
            return result;
          };
        }
        return value.bind(target);
      }
    });
    wraps.set(lodop, proxy);
    return proxy;
  };
  const wrappedGet = (...args) => {
    const direct = real ? real(...args) : null;
    return direct ? wrap(direct) : direct;
  };
  Object.defineProperty(window, 'getCLodop', {
    configurable: true,
    get() { return real ? wrappedGet : undefined; },
    set(fn) {
      real = fn;
      if (window.__t18091PrintLog) {
        window.__t18091PrintLog.push({ type: 'WRAP', detail: 'getCLodop' });
      }
    }
  });
})();
"""


_FAKE_LODOP_JS = r"""
(() => {
  if (window.__t18091FakeLodopReady) return;
  window.__t18091FakeLodopReady = true;
  window.__t18091FailSeparator = false;
  const fake = {
    VERSION: '6.6',
    PRINT_INIT() {},
    SET_PRINT_MODE() {},
    SET_PRINTER_INDEXA() {},
    SET_PRINT_PAGESIZE() {},
    SET_PRINT_STYLEA() {},
    ADD_PRINT_IMAGE() {},
    NewPageA() {},
    SET_PRINT_COPIES() {},
    PRINT() {
      const task = String(window.__t18091Task || '');
      if (window.__t18091FailSeparator && task.indexOf('_SEPARATOR') >= 0) return false;
      return true;
    }
  };
  window.getCLodop = () => fake;
})();
"""


def _shot(ctx, name: str) -> str:
    path = Path(ctx.workspace_dir) / "browser" / "evidence" / "t18091"
    path.mkdir(parents=True, exist_ok=True)
    target = path / name
    ctx.page.screenshot(path=str(target), full_page=False)
    return str(target)


def _toasts(page) -> list[str]:
    return [t.strip().replace("\n", " ") for t in page.locator(".el-message:visible").all_inner_texts()]


def _wait_toast(page, text: str, timeout_ms: int = 15000) -> list[str]:
    deadline = time.monotonic() + timeout_ms / 1000
    seen: list[str] = []
    while time.monotonic() < deadline:
        seen = _toasts(page)
        if any(text in item for item in seen):
            return seen
        time.sleep(0.1)
    raise AssertionError(f"未出现提示「{text}」，当前提示：{seen}")


def _dismiss_update_overlay(page, timeout_ms: int = 31000):
    """前端发布新版本后出现的「系统已更新」遮罩，点击重新加载后继续。"""
    button = page.get_by_role("button", name="重新加载", exact=True)
    if button.count() and button.first.is_visible():
        button.first.click()
        page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
        page.wait_for_timeout(1000)
        return True
    return False


def _wait_table_or_reload(page, table_selector: str, timeout_ms: int = 60000):
    deadline = time.monotonic() + timeout_ms / 1000
    reload_button = page.get_by_role("button", name="重新加载", exact=True)
    row = page.locator(table_selector).first
    while time.monotonic() < deadline:
        if row.count() and row.is_visible():
            return
        if reload_button.count() and reload_button.first.is_visible():
            reload_button.first.click()
            try:
                page.wait_for_load_state("domcontentloaded", timeout=30000)
            except Exception:
                pass
            page.wait_for_timeout(1000)
            continue
        time.sleep(0.2)
    row.wait_for(state="visible", timeout=1000)


def _open_list(ctx):
    page = ctx.page
    script = _RECORDER_JS
    if str(ctx.vars.get("fake_print") or "") == "1":
        script += _FAKE_LODOP_JS
    page.context.add_init_script(script)
    if "/wms/processingOutbound" not in page.url:
        page.goto(ctx.vars["BASE_URL"] + "/wms/processingOutbound")
    _wait_table_or_reload(page, "table.erp-query-table tbody tr")
    page.wait_for_timeout(300)


def _trigger_print_menu(page):
    return page.locator("button.toolbar-action-btn").filter(has_text=re.compile(r"^\s*打印\s*▾\s*$")).first


def _open_print_menu(page):
    if page.locator(".el-dropdown-menu:visible").count():
        _hide_feedback(page)
    button = _trigger_print_menu(page)
    button.wait_for(state="visible", timeout=15000)
    button.click()
    menu = page.locator(".el-dropdown-menu:visible").last
    menu.wait_for(state="visible", timeout=8000)
    return menu


def _selected_out_nos(ctx) -> list[str]:
    value = str(ctx.vars.get("out_nos") or "").strip()
    if value:
        return [item.strip() for item in value.split(",") if item.strip()]
    first = str(ctx.vars.get("out_no_1") or "").strip()
    second = str(ctx.vars.get("out_no_2") or "").strip()
    return [item for item in (first, second) if item]


def _hide_feedback(page):
    for _ in range(2):
        if not page.locator(".el-dropdown-menu:visible").count():
            return
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        page.wait_for_timeout(300)
    if page.locator(".el-dropdown-menu:visible").count():
        try:
            _trigger_print_menu(page).click()
        except Exception:
            pass
        page.wait_for_timeout(300)


def check_entry(ctx):
    """入口文案、菜单项与未勾选拦截。"""
    page = ctx.page
    _open_list(ctx)
    menu = _open_print_menu(page)
    items = [t.strip() for t in menu.locator(".el-dropdown-menu__item").all_inner_texts()]
    if ENTRY_TEXT not in items:
        raise AssertionError(f"打印菜单缺少「{ENTRY_TEXT}」，实际：{items}")
    if "SKU 标签" in items:
        raise AssertionError(f"打印菜单仍存在旧文案「SKU 标签」：{items}")
    for expected in ("补打按单拣货单", "补拣拣货单", "出库标签", "加工箱唛", "UPC 标签"):
        if expected not in items:
            raise AssertionError(f"打印菜单缺少既有项「{expected}」，实际：{items}")
    _shot(ctx, "01-打印菜单.png")
    _hide_feedback(page)

    rows = page.locator("table.erp-query-table tbody tr")
    for index in range(rows.count()):
        checkbox = rows.nth(index).locator("input.standard-checkbox").first
        if checkbox.count() and checkbox.is_checked():
            checkbox.click()
    page.wait_for_timeout(200)
    menu = _open_print_menu(page)
    menu.get_by_text(ENTRY_TEXT, exact=True).first.click()
    _wait_toast(page, "请至少选择一张单据", 10000)
    if page.locator(DIALOG).count() and page.locator(DIALOG).first.is_visible():
        raise AssertionError("未勾选时不应打开打印SKU弹窗")
    _shot(ctx, "02-未勾选提示.png")
    return {"entry_menu": "|".join(items)}


def _search_rows(ctx, out_nos: list[str]):
    page = ctx.page
    if not out_nos:
        return
    field = page.locator("label.filter-field").filter(has_text="加工出库单号").first
    field.locator("input").first.fill(",".join(out_nos))
    with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
        page.get_by_role("button", name="搜索", exact=True).last.click()
    for out_no in out_nos:
        page.locator("table.erp-query-table tbody tr").filter(has_text=out_no).first.wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(300)


def _extract_out_nos(row, expected: list[str]) -> str:
    text = row.inner_text()
    for out_no in expected:
        if out_no in text:
            return out_no
    match = re.search(r"\b[A-Z]{2,6}\d{10,}\b", text)
    return match.group(0) if match else text.strip().split("\n")[0][:40]


def _select_rows(ctx, wanted: list[str]) -> list[str]:
    page = ctx.page
    if str(ctx.vars.get("skip_search") or "") != "1":
        _search_rows(ctx, wanted)
    chosen: list[str] = []
    if wanted:
        for out_no in wanted:
            row = page.locator("table.erp-query-table tbody tr").filter(has_text=out_no).first
            row.wait_for(state="visible", timeout=20000)
            checkbox = row.locator("input.standard-checkbox").first
            if not checkbox.is_checked():
                checkbox.check()
            chosen.append(out_no)
        return chosen
    rows = page.locator("table.erp-query-table tbody tr")
    for index in range(rows.count()):
        row = rows.nth(index)
        checkbox = row.locator("input.standard-checkbox").first
        if not checkbox.count():
            continue
        if not checkbox.is_checked():
            checkbox.check()
        chosen.append(_extract_out_nos(row, []))
        if len(chosen) >= 2:
            break
    if not chosen:
        raise AssertionError("加工出库列表没有可勾选单据，无法打开打印SKU弹窗")
    return chosen


def _attach_print_request_log(page):
    if getattr(page, "_t18091_listener_installed", False):
        return
    page._t18091_listener_installed = True
    page._t18091_requests = []
    page._t18091_responses = []

    def on_request(request):
        if "/printTask/processingSku/" in request.url:
            try:
                headers = dict(request.headers)
            except Exception:
                headers = {}
            page._t18091_requests.append({
                "method": request.method,
                "url": request.url,
                "post": request.post_data if request.method in ("POST", "PUT") else None,
                "headers": headers
            })

    def on_response(response):
        if "/printTask/processingSku/" in response.url:
            body = None
            try:
                body = response.json()
            except Exception:
                body = {"unparsed": True}
            page._t18091_responses.append({
                "method": response.request.method,
                "url": response.url,
                "status": response.status,
                "body": body
            })

    page.on("request", on_request)
    page.on("response", on_response)


def _open_dialog(ctx, wanted: list[str]):
    page = ctx.page
    _open_list(ctx)
    _attach_print_request_log(page)
    if "/wms/processingOutbound" not in page.url:
        page.goto(ctx.vars["BASE_URL"] + "/wms/processingOutbound")
        page.locator("table.erp-query-table tbody tr").first.wait_for(state="visible", timeout=30000)
    selected = _select_rows(ctx, wanted)
    page.wait_for_timeout(200)
    menu = _open_print_menu(page)
    with page.expect_response(
        lambda r: "/printTask/processingSku/options" in r.url and r.request.method == "POST",
        timeout=30000,
    ) as info:
        menu.get_by_text(ENTRY_TEXT, exact=True).first.click()
    response = info.value
    if response.status != 200:
        raise AssertionError(f"options 接口 HTTP {response.status}")
    body = response.json()
    if body.get("code") not in (0, 200):
        raise AssertionError(f"options 接口失败：{body}")
    data = body.get("data") or {}
    dialog = page.locator(DIALOG)
    dialog.wait_for(state="visible", timeout=20000)
    page._t18091_state = {
        "selected": selected,
        "options": data,
        "options_request": response.request.post_data,
    }
    return dialog, data, selected


def open_dialog_and_check(ctx):
    """勾选单据打开弹窗，核对字段、单号隐藏、默认文案和预览。"""
    wanted = _selected_out_nos(ctx)
    dialog, data, selected = _open_dialog(ctx, wanted)
    page = ctx.page

    title = dialog.locator("#outboundSkuLabelPrintTitle").inner_text().strip()
    if title != "打印SKU":
        raise AssertionError(f"弹窗标题应为「打印SKU」，实际：{title}")
    texts = dialog.inner_text()
    for required in ("打印规格", "打印文字", "系统SKU", "库位", "打印数量", "合计张数", "确定", "取消"):
        if required not in texts:
            raise AssertionError(f"弹窗缺少字段/按钮：{required}")
    headers = [t.strip() for t in dialog.locator("table.outbound-sku-label-table thead th").all_inner_texts()]
    if headers != ["系统SKU", "库位", "打印数量"]:
        raise AssertionError(f"明细列应为 系统SKU/库位/打印数量，实际：{headers}")
    if "加工出库单号" in texts:
        raise AssertionError("弹窗不应展示加工出库单号列/标签")

    lines = data.get("lines") or []
    if not lines:
        raise AssertionError("options 返回的明细为空")
    order_nos = []
    for line in lines:
        order_no = str(line.get("outboundOrderNo") or "")
        if order_no and order_no not in order_nos:
            order_nos.append(order_no)
    if wanted:
        missing = [no for no in wanted if no not in order_nos]
        if missing:
            raise AssertionError(f"options 明细缺少勾选单据：{missing}，实际单号：{order_nos}")
    for order_no in order_nos:
        if order_no and order_no in texts:
            raise AssertionError(f"弹窗中出现了加工出库单号：{order_no}")

    row_count = dialog.locator("table.outbound-sku-label-table tbody tr").count()
    if row_count != len(lines):
        raise AssertionError(f"弹窗明细行数 {row_count} 与 options 明细 {len(lines)} 不一致")
    for index, line in enumerate(lines):
        row_text = dialog.locator("table.outbound-sku-label-table tbody tr").nth(index).inner_text()
        sku = str(line.get("sku") or "").strip()
        if sku and sku not in row_text:
            raise AssertionError(f"第 {index + 1} 行未展示系统SKU「{sku}」，实际：{row_text}")
        location = str(line.get("locationName") or "").strip()
        if location and location not in row_text:
            raise AssertionError(f"第 {index + 1} 行未展示库位「{location}」，实际：{row_text}")

    templates = data.get("templates") or []
    submit = dialog.locator(SUBMIT_BTN)
    if not templates:
        if "未配置可用的打印SKU模板" not in texts and "未配置" not in texts:
            raise AssertionError("无启用模板时未给出打印中心维护提示")
        if not submit.is_disabled():
            raise AssertionError("无启用模板时确定按钮应禁用")
        page._t18091_state["preview_ready"] = False
        _shot(ctx, "03-无模板提示.png")
        return {"dialog_lines": str(row_count), "templates": "0"}

    specs = [t.strip().replace("\n", " ") for t in dialog.locator(f"{SPECS} .el-radio").all_inner_texts()]
    if not specs:
        raise AssertionError("弹窗未展示打印规格选项")
    checked_text = dialog.locator(f"{PRINT_TEXTS} .el-radio.is-checked").inner_text().strip()
    expected_text = str(data.get("defaultText") or "").strip() or "Made in China"
    if checked_text != expected_text:
        raise AssertionError(f"打印文字预选应为「{expected_text}」，实际「{checked_text}」")

    deadline = time.monotonic() + 25
    preview_visible = False
    while time.monotonic() < deadline:
        current = dialog.inner_text()
        if "正在加载标签预览" not in current and "模板加载中" not in current:
            if dialog.locator(".label-template-preview").count() > 0:
                preview_visible = True
            break
        time.sleep(0.1)
    preview_error = dialog.locator(".outbound-sku-label-template-hint.is-error").count() > 0
    if not preview_visible and not preview_error:
        raise AssertionError("弹窗预览既未渲染也未给出错误提示")
    page._t18091_state["preview_ready"] = preview_visible and not preview_error
    page._t18091_state["spec"] = str(templates[0].get("paperWidthMm") or "") + "x" + str(templates[0].get("paperHeightMm") or "")
    _shot(ctx, "04-打印SKU弹窗.png")
    return {
        "dialog_title": title,
        "dialog_lines": str(row_count),
        "order_nos": "|".join(order_nos),
        "templates": str(len(templates)),
        "preview": "yes" if preview_visible and not preview_error else "error_or_pending",
    }


def _set_copies(input_el, value: str, expected: str):
    input_el.click()
    input_el.fill(value)
    input_el.press("Tab")
    deadline = time.monotonic() + 5000
    current = ""
    while time.monotonic() < deadline:
        current = input_el.input_value()
        if current == expected:
            return
        time.sleep(0.05)
    raise AssertionError(f"打印数量输入「{value}」失焦后应变为「{expected}」，实际「{current}」")


def check_validation(ctx):
    """数量归一、500/501 上限、打印文字切换与取消不提交。"""
    page = ctx.page
    dialog = page.locator(DIALOG)
    inputs = dialog.locator(COPIES_INPUT)
    count = inputs.count()
    if count == 0:
        raise AssertionError("弹窗没有打印数量输入框")
    checked_text = dialog.locator(f"{PRINT_TEXTS} .el-radio.is-checked").inner_text().strip()

    for raw, expected in (("0", "1"), ("-3", "1"), ("2.5", "2"), ("1200", "999"), ("", "1")):
        _set_copies(inputs.nth(0), raw, expected)
    page._t18091_state["copy_normalize"] = "ok"

    first_target = max(1, 500 - (count - 1))
    for index in range(1, count):
        _set_copies(inputs.nth(index), "1", "1")
    _set_copies(inputs.nth(0), str(first_target), str(first_target))
    total_text = dialog.locator(".outbound-sku-label-total").inner_text()
    if "合计张数：500" not in total_text:
        raise AssertionError(f"合计应为 500，实际：{total_text}")
    if dialog.locator(".outbound-sku-label-total__error").count():
        raise AssertionError("合计 500 时不应提示超限")
    submit = dialog.locator(SUBMIT_BTN)
    if page._t18091_state.get("preview_ready") and submit.is_disabled():
        raise AssertionError("合计 500 且预览正常时确定按钮应可用")

    _set_copies(inputs.nth(0), str(first_target + 1), str(first_target + 1))
    total_text = dialog.locator(".outbound-sku-label-total").inner_text()
    if f"合计张数：{first_target + 1 + (count - 1)}" not in total_text:
        raise AssertionError(f"超限合计显示异常：{total_text}")
    error_text = dialog.locator(".outbound-sku-label-total__error").inner_text().strip()
    if OVER_LIMIT_TEXT not in error_text:
        raise AssertionError(f"超限文案不符：{error_text}")
    if not submit.is_disabled():
        raise AssertionError("合计超过 500 时确定按钮应禁用")
    _shot(ctx, "05-超过500张拦截.png")

    for index in range(count):
        _set_copies(inputs.nth(index), "1", "1")

    radios = dialog.locator(f"{PRINT_TEXTS} .el-radio")
    radio_texts = [item.strip() for item in radios.all_inner_texts()]
    if "无文字" not in radio_texts:
        raise AssertionError(f"打印文字缺少「无文字」选项：{radio_texts}")
    radios.filter(has_text=re.compile(r"^\s*无文字\s*$")).first.click()
    deadline = time.monotonic() + 5000
    while time.monotonic() < deadline:
        if dialog.locator(f"{PRINT_TEXTS} .el-radio.is-checked").inner_text().strip() == "无文字":
            break
        time.sleep(0.1)
    else:
        raise AssertionError("切换打印文字为「无文字」未生效")
    dialog.locator(f"{PRINT_TEXTS} .el-radio").filter(has_text=re.compile(r"^\s*" + re.escape(checked_text) + r"\s*$")).first.click()
    deadline = time.monotonic() + 5000
    while time.monotonic() < deadline:
        if dialog.locator(f"{PRINT_TEXTS} .el-radio.is-checked").inner_text().strip() == checked_text:
            break
        time.sleep(0.1)
    else:
        raise AssertionError(f"切换打印文字回「{checked_text}」未生效")

    dialog.get_by_role("button", name="取消", exact=True).click()
    dialog.wait_for(state="hidden", timeout=10000)
    submits = [r for r in getattr(page, "_t18091_requests", []) if "/processingSku/submit" in r["url"]]
    if submits:
        raise AssertionError(f"取消后仍提交了打印任务：{submits}")
    _shot(ctx, "06-取消后列表.png")
    return {"copy_normalize": "ok", "limit": "500/501", "cancel_no_submit": "yes"}


def open_dialog_for_print(ctx):
    """为真实提交重新打开弹窗，记录打印前单据状态。"""
    page = ctx.page
    wanted = _selected_out_nos(ctx)
    dialog, data, selected = _open_dialog(ctx, wanted)
    lines = data.get("lines") or []
    templates = data.get("templates") or []
    if not templates:
        raise AssertionError("未启用打印SKU模板，无法验证提交出纸")
    spec_choice = str(ctx.vars.get("spec_label") or "").strip()
    if spec_choice:
        radio = dialog.locator(f"{SPECS} .el-radio").filter(has_text=spec_choice).first
        if not radio.count():
            raise AssertionError(f"弹窗打印规格缺少「{spec_choice}」")
        radio.click()
        deadline = time.monotonic() + 10000
        while time.monotonic() < deadline:
            checked = dialog.locator(f"{SPECS} .el-radio.is-checked").inner_text().strip()
            if spec_choice in checked:
                break
            time.sleep(0.1)
        else:
            raise AssertionError(f"切换打印规格「{spec_choice}」未生效")
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        current = dialog.inner_text()
        if "正在加载标签预览" not in current and "模板加载中" not in current:
            if dialog.locator(".label-template-preview").count() > 0 or dialog.locator(".outbound-sku-label-template-hint.is-error").count() > 0:
                break
        time.sleep(0.1)
    if dialog.locator(".label-template-preview").count() == 0:
        error = dialog.locator(".outbound-sku-label-template-hint.is-error").inner_text() if dialog.locator(".outbound-sku-label-template-hint.is-error").count() else ""
        raise AssertionError(f"打印SKU预览未成功，不能提交：{error}")
    order_nos = []
    for line in lines:
        no = str(line.get("outboundOrderNo") or "")
        if no and no not in order_nos:
            order_nos.append(no)
    states = {}
    for no in order_nos:
        row = page.locator("table.erp-query-table tbody tr").filter(has_text=no).first
        tag = row.locator(".erp-status-tag").first
        states[no] = tag.inner_text().strip() if tag.count() else row.inner_text()
    choice = str(ctx.vars.get("print_text") or "").strip()
    if choice:
        radio = dialog.locator(f"{PRINT_TEXTS} .el-radio").filter(has_text=re.compile(r"^\s*" + re.escape(choice) + r"\s*$")).first
        if not radio.count():
            raise AssertionError(f"弹窗打印文字缺少选项「{choice}」")
        radio.click()
        deadline = time.monotonic() + 5000
        while time.monotonic() < deadline:
            if dialog.locator(f"{PRINT_TEXTS} .el-radio.is-checked").inner_text().strip() == choice:
                break
            time.sleep(0.1)
        else:
            raise AssertionError(f"改选打印文字「{choice}」未生效")
    selected_spec_text = dialog.locator(f"{SPECS} .el-radio.is-checked").inner_text().strip()
    match = re.search(r"(\d+)\s*[×xX]\s*(\d+)", selected_spec_text)
    template_id = None
    if match:
        width, height = int(match.group(1)), int(match.group(2))
        for template in templates:
            if int(template.get("paperWidthMm") or 0) == width and int(template.get("paperHeightMm") or 0) == height:
                template_id = str(template.get("id"))
                break
    page._t18091_state = {
        "selected": selected,
        "options": data,
        "status_before": states,
        "order_nos": order_nos,
        "line_count": len(lines),
        "selected_spec": selected_spec_text,
        "template_id": template_id,
    }
    _shot(ctx, "07-提交前弹窗.png")
    return {"print_order_nos": "|".join(order_nos), "print_lines": str(len(lines))}


def submit_and_verify(ctx):
    """真实点击确定，校验提交/回执、出纸序列、成功日志与单据状态。"""
    page = ctx.page
    state = page._t18091_state
    dialog = page.locator(DIALOG)
    lines = state["options"].get("lines") or []
    inputs = dialog.locator(COPIES_INPUT)
    copies = []
    for index in range(len(lines)):
        raw = inputs.nth(index).input_value().strip()
        value = max(1, min(999, int(float(raw)))) if raw not in ("", "-") else 1
        copies.append(value)
    print_text = dialog.locator(f"{PRINT_TEXTS} .el-radio.is-checked").inner_text().strip()
    spec_text = dialog.locator(f"{SPECS} .el-radio.is-checked").inner_text().strip()

    page._t18091_requests.clear()
    page._t18091_responses.clear()
    submit_btn = dialog.locator(SUBMIT_BTN)
    if submit_btn.is_disabled():
        raise AssertionError("确定按钮处于禁用状态（模板/预览/数量校验未通过）")
    submit_btn.click()

    submit_req = None
    blocked_toast = []
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        submit_reqs = [r for r in page._t18091_requests if "/processingSku/submit" in r["url"]]
        if submit_reqs:
            submit_req = submit_reqs[-1]
            break
        toasts = _toasts(page)
        blocked = [t for t in toasts if any(word in t for word in ("未检测到本机设备标识", "打印插件", "打印机", "失败", "不可用"))]
        if blocked:
            blocked_toast = blocked
            break
        time.sleep(0.1)
    if not submit_req:
        raise AssertionError(
            "点击确定后未提交打印任务，打印前置未就绪（需要 WMS 本地数据助手 + C-Lodop 打印服务 + 已绑定打印机）。"
            f"提示：{blocked_toast}"
        )

    payload = json.loads(submit_req.get("post") or "{}")
    order_ids = [str(item.get("outboundId")) for item in lines]
    unique_order_ids = []
    for item in order_ids:
        if item not in unique_order_ids:
            unique_order_ids.append(item)
    payload_orders = [str(i) for i in payload.get("outboundIds") or []]
    if payload_orders != unique_order_ids:
        raise AssertionError(f"提交单据顺序不对：payload={payload_orders} options={unique_order_ids}")
    if payload.get("printText") != print_text:
        raise AssertionError(f"提交打印文字不对：payload={payload.get('printText')} 弹窗={print_text}")
    if payload.get("revision") != state["options"].get("revision"):
        raise AssertionError("提交 revision 与 options 返回不一致")
    expected_template = state.get("template_id")
    if expected_template and str(payload.get("templateId")) != expected_template:
        raise AssertionError(f"提交模板与所选规格不符：payload={payload.get('templateId')} 期望={expected_template}")
    if [int(v) for v in payload.get("copies") or []] != copies:
        raise AssertionError(f"提交份数不对：payload={payload.get('copies')} 期望={copies}")
    if sum(copies) > 500:
        raise AssertionError(f"提交份数合计超过 500：{sum(copies)}")

    deadline = time.monotonic() + 180
    success = False
    failure_toasts: list[str] = []
    while time.monotonic() < deadline:
        toasts = _toasts(page)
        if any("标签打印成功" in t for t in toasts):
            success = True
            break
        failed = [t for t in toasts if any(word in t for word in ("失败", "未响应", "未检测到", "打印插件"))]
        if failed:
            failure_toasts = failed
            break
        if not dialog.is_visible():
            break
        time.sleep(0.2)
    if not success:
        raise AssertionError(f"打印未成功，页面提示：{failure_toasts or _toasts(page)}")

    finish = [r for r in page._t18091_requests if "/processingSku/" in r["url"] and r["url"].rstrip("/").endswith("/finish")]
    if not finish:
        raise AssertionError("打印成功后未回传 finish 回执")
    state["last_finish"] = finish[-1]
    submit_resp = [r for r in page._t18091_responses if "/processingSku/submit" in r["url"]]
    if not submit_resp:
        raise AssertionError("未捕获 submit 响应")
    resp_body = submit_resp[-1]["body"] or {}
    if resp_body.get("code") not in (0, 200):
        raise AssertionError(f"submit 响应异常：{resp_body}")
    task = resp_body.get("data") or {}
    items = task.get("items") or []
    if len(items) != len(lines):
        raise AssertionError(f"任务行数 {len(items)} 与明细行数 {len(lines)} 不一致")
    if sum(int(item.get("copies") or 0) for item in items) != sum(copies):
        raise AssertionError("任务行份数合计与提交份数不一致")
    for item in items:
        if not item.get("processingOutboundId"):
            raise AssertionError(f"任务行缺少 processingOutboundId：{item}")

    dialog.wait_for(state="hidden", timeout=15000)

    log = page.evaluate("() => window.__t18091PrintLog || []")
    sheets = []
    current = {"task": "", "image": None, "printed": False}
    for event in log:
        if event.get("type") == "PRINT_INIT":
            if current["task"] or current["image"] or current["printed"]:
                sheets.append(current)
            current = {"task": event.get("task", ""), "image": None, "printed": False}
        elif event.get("type") == "ADD_PRINT_IMAGE" and not current["image"]:
            current["image"] = event
        elif event.get("type") == "PRINT" and current["image"]:
            current["printed"] = True
    if current["task"] or current["image"] or current["printed"]:
        sheets.append(current)
    kinds = ["blank" if "_SEPARATOR" in sheet["task"] else "label" for sheet in sheets]
    expected_kinds = []
    previous_order = None
    for line, copy_count in zip(lines, copies):
        out_id = str(line.get("outboundId"))
        if previous_order is not None and out_id != previous_order:
            expected_kinds.append("blank")
        previous_order = out_id
        expected_kinds.extend(["label"] * copy_count)
    if not log:
        print_sequence_note = "no_lodop_log_recorded"
    elif kinds != expected_kinds:
        raise AssertionError(f"出纸序列不符：实际={kinds} 期望={expected_kinds} 日志={log[:20]}")
    else:
        print_sequence_note = f"verified:{len(kinds)}"

    _search_rows(ctx, state["order_nos"])
    changed = []
    for no in state["order_nos"]:
        row = page.locator("table.erp-query-table tbody tr").filter(has_text=no).first
        row.wait_for(state="visible", timeout=20000)
        tag = row.locator(".erp-status-tag").first
        after = tag.inner_text().strip() if tag.count() else row.inner_text()
        if after != state["status_before"].get(no):
            changed.append(f"{no}: {state['status_before'].get(no)} -> {after}")
    if changed:
        raise AssertionError(f"打印后单据状态发生变化：{changed}")
    _shot(ctx, "08-打印成功后列表.png")
    return {
        "task_no": str(task.get("taskNo") or ""),
        "copies_total": str(sum(copies)),
        "sheets": str(len(sheets)),
        "print_sequence": print_sequence_note,
        "status_unchanged": "yes",
        "spec": spec_text,
    }

def check_tabs(ctx):
    """逐个页签核对打印菜单入口与文案。"""
    page = ctx.page
    _open_list(ctx)
    tabs = page.locator("button.erp-view-tabs__item")
    checked = []
    total = tabs.count()
    if total == 0:
        raise AssertionError("加工出库列表未找到状态页签")
    for index in range(total):
        tab = tabs.nth(index)
        if not tab.is_visible() or tab.is_disabled():
            continue
        key = tab.get_attribute("data-tab-key") or "ALL"
        label = tab.inner_text().strip().replace("\n", " ")
        if "is-active" not in (tab.get_attribute("class") or ""):
            with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
                tab.click()
            page.wait_for_timeout(250)
        menu = _open_print_menu(page)
        items = [t.strip() for t in menu.locator(".el-dropdown-menu__item").all_inner_texts()]
        if ENTRY_TEXT not in items:
            raise AssertionError(f"页签「{label}」打印菜单缺少「{ENTRY_TEXT}」，实际：{items}")
        if "SKU 标签" in items:
            raise AssertionError(f"页签「{label}」仍存在旧文案「SKU 标签」：{items}")
        _hide_feedback(page)
        checked.append(f"{label}({key})")
    return {"tabs_checked": "|".join(checked)}


def check_cross_warehouse(ctx):
    """跨仓单据预选 Made in China，改选后整批共用所选文案。"""
    page = ctx.page
    wanted = _selected_out_nos(ctx)
    if len(wanted) < 2:
        raise AssertionError("跨仓用例需要传入两张不同仓单据的 out_no_1/out_no_2")
    _open_list(ctx)
    tab_label = str(ctx.vars.get("tab_label") or "").strip()
    if tab_label:
        tab = page.locator("button.erp-view-tabs__item").filter(has_text=tab_label).first
        tab.wait_for(state="visible", timeout=15000)
        with page.expect_response(lambda r: "/processingOutbound/list" in r.url, timeout=30000):
            tab.click()
        page.wait_for_timeout(300)
    dialog, data, selected = _open_dialog(ctx, wanted)
    lines = data.get("lines") or []
    warehouse_ids = []
    order_nos = []
    for line in lines:
        wid = str(line.get("warehouseId") or "")
        if wid not in warehouse_ids:
            warehouse_ids.append(wid)
        order_no = str(line.get("outboundOrderNo") or "")
        if order_no and order_no not in order_nos:
            order_nos.append(order_no)
    if len(warehouse_ids) < 2:
        raise AssertionError(f"勾选单据未跨仓，warehouseId={warehouse_ids}，单号={order_nos}")
    if str(data.get("defaultText") or "").strip():
        raise AssertionError(f"跨仓时 defaultText 应为空，实际：{data.get('defaultText')}")
    checked = dialog.locator(f"{PRINT_TEXTS} .el-radio.is-checked").inner_text().strip()
    if checked != "Made in China":
        raise AssertionError(f"跨仓默认打印文字应为 Made in China，实际：{checked}")

    target_text = "无文字"
    dialog.locator(f"{PRINT_TEXTS} .el-radio").filter(has_text=re.compile(r"^\s*" + re.escape(target_text) + r"\s*$")).first.click()
    deadline = time.monotonic() + 5000
    while time.monotonic() < deadline:
        if dialog.locator(f"{PRINT_TEXTS} .el-radio.is-checked").inner_text().strip() == target_text:
            break
        time.sleep(0.1)
    else:
        raise AssertionError(f"跨仓批量改选打印文字「{target_text}」未生效")
    _shot(ctx, "09-跨仓默认MadeInChina.png")
    dialog.get_by_role("button", name="取消", exact=True).click()
    dialog.wait_for(state="hidden", timeout=10000)
    return {
        "cross_warehouses": "|".join(warehouse_ids),
        "cross_orders": "|".join(order_nos),
        "default_text": "Made in China",
        "changed_text": target_text,
    }


def check_no_detail(ctx):
    """无明细加工出库单：提示没有可打印的标签，不弹窗不提交。"""
    page = ctx.page
    wanted = _selected_out_nos(ctx)
    if not wanted:
        raise AssertionError("无明细用例需要通过 out_no_1 传入单据号")
    _open_list(ctx)
    _attach_print_request_log(page)
    _search_rows(ctx, wanted[:1])
    row = page.locator("table.erp-query-table tbody tr").filter(has_text=wanted[0]).first
    row.wait_for(state="visible", timeout=20000)
    checkbox = row.locator("input.standard-checkbox").first
    if not checkbox.is_checked():
        checkbox.check()
    page._t18091_requests.clear()
    page._t18091_responses.clear()
    menu = _open_print_menu(page)
    menu.get_by_text(ENTRY_TEXT, exact=True).first.click()
    deadline = time.monotonic() + 15000
    body = None
    toasts: list[str] = []
    while time.monotonic() < deadline:
        responses = [r for r in page._t18091_responses if "/processingSku/options" in r["url"]]
        toasts = _toasts(page)
        if responses:
            body = responses[-1]["body"]
            if any(str(body.get("msg") or "") in t for t in toasts) or toasts:
                break
        if toasts:
            break
        time.sleep(0.1)
    expected_msg = str(ctx.vars.get("expected_msg") or "没有可打印的标签").strip()
    options_requests = [r for r in getattr(page, "_t18091_requests", []) if "/processingSku/options" in r["url"]]
    toast_text = next((t for t in toasts if expected_msg in t), "")
    if body:
        code = body.get("code")
        msg = str(body.get("msg") or "")
        if str(code) in ("0", "200"):
            raise AssertionError(f"异常单据不应返回成功：{body}")
        if expected_msg not in msg:
            raise AssertionError(f"提示不符，期望包含「{expected_msg}」，实际：{msg}")
    elif options_requests and toast_text:
        code, msg = "500", toast_text
    else:
        raise AssertionError(f"异常单据未调用 options 接口或未提示，请求={options_requests}，页面提示：{toasts}")
    submits = [r for r in getattr(page, "_t18091_requests", []) if "/processingSku/submit" in r["url"]]
    if submits:
        raise AssertionError(f"无明细单据不应提交打印任务：{submits}")
    if page.locator(DIALOG).count() and page.locator(DIALOG).first.is_visible():
        raise AssertionError("无明细单据不应打开打印SKU弹窗")
    _shot(ctx, "10-无明细拦截.png")
    return {"no_detail_code": str(code), "no_detail_msg": msg[:80]}


def b2c_regression(ctx):
    """B2C 出库列表行「更多 → 打印SKU」仍走原弹窗，不受加工入口影响。"""
    page = ctx.page
    wanted = _selected_out_nos(ctx)
    _attach_print_request_log(page)
    page.goto(ctx.vars["BASE_URL"] + "/wms/outbound/outboundB2c")
    page.wait_for_url(re.compile(r".*/wms/outbound/outboundB2c.*"), timeout=30000)
    _wait_table_or_reload(page, "table.picking-plan-table tbody tr")
    if wanted:
        input_el = page.locator('label[data-query-field-key="outboundOrderNo"] textarea:visible')
        if input_el.count() == 0:
            expand = page.get_by_role("button", name="展开", exact=True)
            if expand.count():
                expand.last.click()
            input_el = page.locator('label[data-query-field-key="outboundOrderNo"] textarea:visible')
        input_el.first.wait_for(state="visible", timeout=10000)
        input_el.first.fill(wanted[0])
        with page.expect_response(lambda r: "/pickingPlan/list" in r.url, timeout=30000):
            page.get_by_role("button", name="搜索", exact=True).last.click()
        page.locator("table.picking-plan-table tbody tr").filter(has_text=wanted[0]).first.wait_for(state="visible", timeout=20000)
    row_selector = "table.picking-plan-table tbody tr"
    rows = page.locator(row_selector)
    target = None
    if wanted:
        row = rows.filter(has_text=wanted[0]).first
        if row.count() and row.is_visible():
            target = row
    if target is None:
        for index in range(min(rows.count(), 10)):
            candidate = rows.nth(index)
            if candidate.is_visible():
                target = candidate
                break
    if target is None:
        raise AssertionError("B2C 出库列表没有可操作行")
    target.get_by_role("button", name="更多", exact=True).click()
    menu = page.locator("#erp-row-action-menu-root button[data-testid='plan-row-sku-print-btn']")
    if not menu.count():
        menu = page.locator("button[data-testid='plan-row-sku-print-btn']")
    menu.first.wait_for(state="visible", timeout=8000)
    page._t18091_requests.clear()
    menu.first.click()
    dialog = page.locator(DIALOG)
    dialog.wait_for(state="visible", timeout=20000)
    title = dialog.locator("#outboundSkuLabelPrintTitle").inner_text().strip()
    if title != "批量打印sku":
        raise AssertionError(f"B2C 弹窗标题应为「批量打印sku」，实际：{title}")
    texts = dialog.inner_text()
    for required in ("打印规格", "打印文字", "系统SKU", "库位", "打印数量", "确定", "取消"):
        if required not in texts:
            raise AssertionError(f"B2C 弹窗缺少字段：{required}")
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        current = dialog.inner_text()
        if "正在加载标签预览" not in current and "模板加载中" not in current:
            break
        time.sleep(0.1)
    processing_calls = [r for r in page._t18091_requests if "/processingSku/" in r["url"]]
    if processing_calls:
        raise AssertionError(f"B2C 入口不应调用加工打印接口：{processing_calls}")
    _shot(ctx, "11-B2C打印SKU弹窗.png")
    dialog.get_by_role("button", name="取消", exact=True).click()
    dialog.wait_for(state="hidden", timeout=10000)
    return {"b2c_title": title, "b2c_order": (wanted[0] if wanted else "first_row")}


def submit_expect_separator_failure(ctx):
    """分隔纸送印失败：整批失败、单据状态不变、弹窗保留，不出现成功提示。"""
    page = ctx.page
    state = page._t18091_state
    dialog = page.locator(DIALOG)
    page.evaluate("() => { window.__t18091FailSeparator = true; }")
    page._t18091_requests.clear()
    page._t18091_responses.clear()
    submit_btn = dialog.locator(SUBMIT_BTN)
    if submit_btn.is_disabled():
        raise AssertionError("确定按钮处于禁用状态，无法验证分隔纸失败")
    submit_btn.click()
    deadline = time.monotonic() + 90
    failure_toasts: list[str] = []
    success = False
    while time.monotonic() < deadline:
        toasts = _toasts(page)
        if any("标签打印成功" in t for t in toasts):
            success = True
            break
        failed = [t for t in toasts if any(word in t for word in ("失败", "未响应", "分隔纸", "错误"))]
        if failed:
            failure_toasts = failed
            break
        if not dialog.is_visible():
            break
        time.sleep(0.2)
    if success:
        raise AssertionError("分隔纸失败时不应提示标签打印成功")
    if not failure_toasts:
        raise AssertionError(f"分隔纸失败未提示失败原因，当前提示：{_toasts(page)}")
    submits = [r for r in page._t18091_requests if "/processingSku/submit" in r["url"]]
    finishes = [r for r in page._t18091_requests if "/processingSku/" in r["url"] and r["url"].rstrip("/").endswith("/finish")]
    if not submits:
        raise AssertionError(f"未提交打印任务，提示：{failure_toasts}")
    if not finishes:
        raise AssertionError("分隔纸失败后未回传 finish 整批结果")
    finish_body = json.loads(finishes[-1].get("post") or "{}")
    results = finish_body.get("results") or []
    if not results or all(bool(r.get("success")) for r in results):
        raise AssertionError(f"整批回执不应全为成功：{results}")
    if "分隔纸" not in " ".join(str(r.get("errorMsg") or "") for r in results):
        raise AssertionError(f"回执缺少分隔纸失败原因：{results}")
    if not dialog.is_visible():
        raise AssertionError("打印失败后弹窗应保留以便重打")
    _shot(ctx, "12-分隔纸失败提示.png")
    dialog.get_by_role("button", name="取消", exact=True).click()
    dialog.wait_for(state="hidden", timeout=10000)
    page.evaluate("() => { window.__t18091FailSeparator = false; }")
    return {
        "fail_toast": failure_toasts[0][:60],
        "finish_failed": "yes",
        "dialog_kept": "yes",
    }

def replay_finish(ctx):
    """重复回传同一批 finish 结果，验证幂等不重复写成功日志。"""
    page = ctx.page
    last = (getattr(page, "_t18091_state", {}) or {}).get("last_finish") or {}
    if not last.get("url") or not last.get("post"):
        raise AssertionError("未找到上一次成功打印的 finish 请求")
    headers = {k: v for k, v in (last.get("headers") or {}).items()
               if k.lower() not in ("content-length", "host", "connection")}
    headers.setdefault("content-type", "application/json")
    result = page.evaluate(
        """async ({url, headers, body}) => {
            const res = await fetch(url, { method: 'PUT', headers, body });
            const text = await res.text();
            return { status: res.status, body: text };
        }""",
        {"url": last["url"], "headers": headers, "body": last["post"]},
    )
    if result.get("status") != 200:
        raise AssertionError(f"重复回执 HTTP 失败：{result}")
    try:
        payload = json.loads(result.get("body") or "{}")
    except Exception as exc:
        raise AssertionError(f"重复回执响应非 JSON：{exc} body={str(result.get('body'))[:1000]}") from exc
    if payload.get("code") not in (0, 200):
        raise AssertionError(f"重复回执业务失败：{payload}")
    data = payload.get("data") or {}
    if data.get("taskStatus") and data.get("taskStatus") != "COMPLETED":
        raise AssertionError(f"重复回执后任务状态异常：{data.get('taskStatus')}")
    wrong_headers = {k: v for k, v in headers.items() if k.lower() != "x-device-id"}
    wrong_headers["X-Device-Id"] = "PC-" + "a" * 32
    wrong = page.evaluate(
        """async ({url, headers, body}) => {
            const res = await fetch(url, { method: 'PUT', headers, body });
            const text = await res.text();
            return { status: res.status, body: text };
        }""",
        {"url": last["url"], "headers": wrong_headers, "body": last["post"]},
    )
    try:
        wrong_payload = json.loads(wrong.get("body") or "{}")
    except Exception:
        wrong_payload = {"raw": str(wrong.get("body"))[:400]}
    wrong_ok = wrong.get("status") == 200 and wrong_payload.get("code") in (0, 200)
    if wrong_ok:
        raise AssertionError(f"非原打印设备回执未被拦截：{wrong}")
    wrong_msg = str(wrong_payload.get("msg") or wrong_payload.get("message") or wrong.get("body") or "")
    if "原打印设备" not in wrong_msg and "提交人" not in wrong_msg:
        raise AssertionError(f"非原设备回执拦截文案不符：status={wrong.get('status')} body={wrong_msg[:300]}")
    evidence = {
        "replay": True,
        "http": result.get("status"),
        "code": payload.get("code"),
        "taskNo": data.get("taskNo") or data.get("task_no"),
        "taskStatus": data.get("taskStatus") or data.get("task_status"),
        "totalCount": data.get("totalCount") if "totalCount" in data else data.get("total_count"),
        "successCount": data.get("successCount") if "successCount" in data else data.get("success_count"),
        "failCount": data.get("failCount") if "failCount" in data else data.get("fail_count"),
        "items": [{"itemStatus": i.get("itemStatus") or i.get("item_status"), "copies": i.get("copies")}
                  for i in (data.get("items") or [])],
        "wrongDevice": {
            "http": wrong.get("status"),
            "code": wrong_payload.get("code"),
            "msg": wrong_msg,
        },
    }
    evidence_path = Path(ctx.workspace_dir) / "browser" / "evidence" / "t18091" / "15-重复回执.json"
    evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"replay_finish": "ok", "task_no": str(evidence.get("taskNo") or ""), "task_status": str(evidence.get("taskStatus") or "")}


def check_other_prints(ctx):
    """回归其他打印菜单项：UPC 标签、加工箱唛、出库标签、补打/补拣拣货单。"""
    page = ctx.page
    wanted = _selected_out_nos(ctx)
    items = [x.strip() for x in str(ctx.vars.get("items") or "UPC 标签,加工箱唛,出库标签").split(",") if x.strip()]
    if not wanted:
        raise AssertionError("其他打印项回归需要传入 out_no_1")
    _open_list(ctx)
    _attach_print_request_log(page)
    _search_rows(ctx, wanted[:1])
    row = page.locator("table.erp-query-table tbody tr").filter(has_text=wanted[0]).first
    row.wait_for(state="visible", timeout=20000)
    checkbox = row.locator("input.standard-checkbox").first
    if not checkbox.is_checked():
        checkbox.check()
    page.wait_for_timeout(200)

    results = []
    for item in items:
        page.evaluate("() => { window.__t18091LastClick = null; }")
        menu = _open_print_menu(page)
        response_holder = {}
        expected_urls = {
            "出库标签": "/processingOutboundLabels/templates",
            "加工箱唛": "/processingCartonMarks/templates",
            "UPC 标签": "/processingOutbound/printData",
            "补拣拣货单": "/processingOutbound/printData",
            "补打按单拣货单": "/processingOutbound/previewReprintA4",
        }.get(item)
        try:
            with page.expect_response(
                lambda r: expected_urls in r.url if expected_urls else True,
                timeout=15000,
            ) as info:
                menu.get_by_text(item, exact=True).first.click()
            resp = info.value
            body = None
            try:
                body = resp.json()
            except Exception:
                body = None
            response_holder = {"status": resp.status, "code": body.get("code") if isinstance(body, dict) else None,
                               "msg": body.get("msg") if isinstance(body, dict) else None}
        except Exception as exc:
            # 模板为空等场景可能只有 toast，不请求预览
            response_holder = {"no_response": str(exc)[:120]}

        outcome = _collect_print_popup(page)
        detail = {
            "item": item,
            "popup": outcome,
            "response": response_holder,
            "toasts": _toasts(page),
        }
        _close_print_popup(page)
        if outcome == "无反馈":
            raise AssertionError(f"打印菜单项「{item}」点击后无弹窗、无提示、无响应：{response_holder}")
        results.append(detail)
    evidence_path = Path(ctx.workspace_dir) / "browser" / "evidence" / "t18091" / ("print-menu-" + str(ctx.vars.get("items") or "other").replace(",", "_").replace(" ", "") + ".json")
    evidence_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"other_prints": "|".join(f"{r['item']}={r['popup']}({r['response'].get('code', r['response'].get('status', '-'))})" for r in results)}


def _collect_print_popup(page, timeout_ms: int = 12000) -> str:
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        a4 = page.locator(".picking-a4-print-dialog:visible")
        if a4.count():
            return "A4预览"
        modal = page.locator(".standard-modal:visible")
        if modal.count():
            return "弹窗:" + (modal.first.locator("h3").first.inner_text(timeout=1000).strip() or "打开")[:24]
        box = page.locator(".el-message-box:visible")
        if box.count():
            title = box.first.locator(".el-message-box__title").first.inner_text(timeout=1000).strip() if box.first.locator(".el-message-box__title").count() else ""
            return "提示框:" + title
        toasts = _toasts(page)
        if toasts:
            return "提示:" + toasts[-1][:40]
        time.sleep(0.1)
    return "无反馈"


def _close_print_popup(page):
    a4 = page.locator(".picking-a4-print-dialog:visible")
    if a4.count():
        close_btn = a4.first.locator("button").filter(has_text=re.compile(r"关\s*闭"))
        if close_btn.count():
            close_btn.first.click()
        else:
            page.keyboard.press("Escape")
        a4.first.wait_for(state="hidden", timeout=10000)
        page.wait_for_timeout(200)
        return
    modal = page.locator(".standard-modal:visible")
    if modal.count():
        for name in ("取消", "关闭", "×"):
            btn = modal.first.get_by_role("button", name=name, exact=True)
            if btn.count() and btn.first.is_visible():
                btn.first.click()
                break
        else:
            close_x = modal.first.locator(".standard-modal-close")
            if close_x.count():
                close_x.first.click()
        try:
            modal.first.wait_for(state="hidden", timeout=8000)
        except Exception:
            pass
        page.wait_for_timeout(200)
        return
    box = page.locator(".el-message-box:visible")
    if box.count():
        btn = box.first.get_by_role("button", name="取消", exact=True)
        if not btn.count():
            btn = box.first.get_by_role("button", name="确定", exact=True)
        if btn.count():
            btn.first.click()
        page.wait_for_timeout(300)

