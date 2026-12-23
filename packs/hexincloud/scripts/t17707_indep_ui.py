"""T-17707 independent browser UI verification: daily count, shortage, transfer, annual."""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from t17707_indep_common import (
    Harness, add_result, save_results, rows_of, total_of, ids_of, OUT_DIR,
    DAILY_PATH, LACK_PATH, TRANSFER_PATH, ANNUAL_PATH,
)

DS = "2026-12-10 00:00:00"
DE = "2026-12-16 23:59:59"
LS = "2026-11-16"
LE = "2026-12-16"


def ok_code(payload):
    return isinstance(payload, dict) and payload.get("code") in (200, 0)


def req_json(resp):
    try:
        return resp.json()
    except Exception:
        return {"_raw": resp.text()[:500]}


class Ui:
    def __init__(self, h):
        self.h = h
        self.page = h.page
        self.callbacks = []
        self.page.on("response", self._on_resp)

    def _on_resp(self, resp):
        try:
            path = resp.url.split("://", 1)[1].split("/", 1)[1].split("?", 1)[0] if "://" in resp.url else resp.url
            if any(x in path for x in [
                "/wms/inventoryCount/list", "/wms/inventoryCount/exportDetail",
                "/wms/lackAbnormal/count/list", "/wms/lackAbnormal/list",
                "/wms/annualInventoryCount/list", "/wms/annualInventoryCount/workbench/tasks",
                "/wms/annualInventoryCount/workbench/summary",
                "/masterdata/warehouse/redis", "/masterdata/access/warehouse",
            ]):
                body = None
                try:
                    body = resp.request.post_data_json
                except Exception:
                    try:
                        sd = resp.request.post_data
                        body = json.loads(sd) if sd and sd.strip().startswith("{") else sd
                    except Exception:
                        body = None
                payload = None
                try:
                    payload = resp.json()
                except Exception:
                    payload = None
                self.callbacks.append({
                    "method": resp.request.method,
                    "path": "/" + path,
                    "url": resp.url,
                    "status": resp.status,
                    "req_body": body,
                    "rows": len(rows_of(payload)) if isinstance(payload, dict) else None,
                    "total": total_of(payload) if isinstance(payload, dict) else None,
                    "code": payload.get("code") if isinstance(payload, dict) else None,
                })
        except Exception:
            pass

    def last(self, path_substr):
        for c in reversed(self.callbacks):
            if path_substr in c["path"]:
                return c
        return None

    def clear_cb(self):
        self.callbacks = []

    def goto(self, path, wait_resp_path):
        self.clear_cb()
        self.page.goto(self.h.base + path, wait_until="domcontentloaded")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not self.last(wait_resp_path):
            self.page.wait_for_timeout(150)
        self.page.wait_for_timeout(500)

    def field(self, key):
        loc = self.page.locator(f"[data-query-field-key='{key}']:visible")
        if loc.count() == 0:
            # try expand advanced fields
            btn = self.page.locator(".query-actions button:visible").filter(has_text="展开").first
            if btn.count():
                btn.click()
                self.page.wait_for_timeout(300)
            loc = self.page.locator(f"[data-query-field-key='{key}']:visible")
        return loc.first

    def fill(self, key, value):
        el = self.field(key)
        if el.count() == 0:
            raise AssertionError(f"field not visible: {key}")
        target = el.locator("textarea").first if el.locator("textarea").count() else el.locator("input").first
        target.fill(value)
        return target

    def clear_field_input(self, key):
        el = self.field(key)
        target = el.locator("textarea").first if el.locator("textarea").count() else el.locator("input").first
        target.fill("")

    def click_search(self, endpoint_substr, timeout=20000):
        btn = self.page.locator(".query-btn-primary:visible").last
        with self.page.expect_response(lambda r: endpoint_substr in r.url and r.request.method in ("POST", "GET"),
                                       timeout=timeout) as info:
            btn.click()
        resp = info.value
        payload = req_json(resp)
        self.page.wait_for_timeout(350)
        body = None
        try:
            body = resp.request.post_data_json
        except Exception:
            pass
        return resp, payload, body

    def click_reset(self, endpoint_substr, timeout=20000):
        btn = self.page.locator(".query-actions button:visible").filter(has_text="重置").last
        with self.page.expect_response(lambda r: endpoint_substr in r.url and r.request.method in ("POST", "GET"),
                                       timeout=timeout) as info:
            btn.click()
        resp = info.value
        payload = req_json(resp)
        self.page.wait_for_timeout(350)
        return resp, payload

    def chips(self):
        out = []
        for el in self.page.locator(".query-chip:visible").all():
            try:
                t = (el.inner_text() or "").strip()
                if t and t not in ("暂无筛选条件",) and not t.startswith("已选"):
                    out.append(t)
            except Exception:
                pass
        return out

    def rows(self, panel_sel):
        out = []
        for tr in self.page.locator(f"{panel_sel} table.erp-query-table tbody tr").all():
            try:
                t = (tr.inner_text() or "").strip().replace("\n", " | ")
                if t:
                    out.append(t)
            except Exception:
                pass
        return out

    def wait_message(self, text_substr, timeout=5000):
        deadline = time.monotonic() + timeout
        seen = []
        while time.monotonic() < deadline:
            for el in self.page.locator(".el-message:visible, .el-message-box:visible").all():
                try:
                    t = (el.inner_text() or "").strip()
                    if t:
                        seen.append(t)
                        if text_substr in t:
                            return t
                except Exception:
                    pass
            self.page.wait_for_timeout(100)
        return None

    def shot(self, name):
        os.makedirs(OUT_DIR, exist_ok=True)
        path = os.path.join(OUT_DIR, name + ".png")
        self.page.screenshot(path=path, full_page=False)
        return path


def run(ctx):
    h = Harness(ctx)
    ui = Ui(h)
    page = h.page
    results = []
    extra = {}
    shots = {}

    # ================= DAILY UI =================
    ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
    page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(600)
    shots["daily_default"] = ui.shot("ui_daily_default")
    tabs_text = [t.strip().replace("\n", " ") for t in page.locator("[role=tab]:visible").all_inner_texts()]
    extra["daily_ui_tabs"] = tabs_text
    extra["daily_ui_chips"] = ui.chips()
    extra["daily_ui_rows"] = ui.rows("#inventoryCountTablePanel")[:3]
    add_result(results, "ui.daily.default.hx_absent_n_from_dom",
               any("IC202612161004" in r for r in ui.rows("#inventoryCountTablePanel"))
               and all("IC202612161006" not in r for r in ui.rows("#inventoryCountTablePanel")),
               {"rows": ui.rows("#inventoryCountTablePanel")[:4]})
    add_result(results, "ui.daily.default.tabs_show_non_hx_counts",
               any("待开始盘点 2" in t for t in tabs_text) and any("已完成 82" in t for t in tabs_text)
               and not any("35" == t.split()[-1] for t in tabs_text),
               {"tabs": tabs_text})
    add_result(results, "ui.daily.default.create_time_chip",
               any("创建时间：" in c and "2026-12-10" in c for c in ui.chips()),
               {"chips": ui.chips()})

    # single countNo query
    ui.fill("countNo", "IC202612161004")
    resp, payload, body = ui.click_search("/wms/inventoryCount/list")
    add_result(results, "ui.daily.countNo.single_query",
               ok_code(payload) and total_of(payload) == 1 and body.get("countNo") == "IC202612161004"
               and "IC202612161004" in " ".join(ui.rows("#inventoryCountTablePanel"))
               and any("盘点单号：IC202612161004" in c for c in ui.chips()),
               {"body": body, "total": total_of(payload), "chips": ui.chips()})
    # delete chip triggers query
    ui.clear_cb()
    chip = page.locator(".query-chip:visible").filter(has_text="盘点单号").first
    with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=15000) as info:
        chip.click()
    resp = info.value
    payload = req_json(resp)
    page.wait_for_timeout(300)
    add_result(results, "ui.daily.countNo.delete_chip",
               ok_code(payload) and total_of(payload) == 2
               and ui.field("countNo").locator("textarea").first.input_value() == ""
               and not any("盘点单号" in c for c in ui.chips()),
               {"total": total_of(payload), "chips": ui.chips()})

    # switch ALL tab
    ui.clear_cb()
    all_tab = page.locator("[role=tab]:visible").filter(has_text="全部").first
    with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=15000) as info:
        all_tab.click()
    payload = req_json(info.value)
    page.wait_for_timeout(350)
    add_result(results, "ui.daily.tab.all_switch",
               ok_code(payload) and total_of(payload) == 90 and len(ui.rows("#inventoryCountTablePanel")) == 20,
               {"total": total_of(payload), "rows": len(ui.rows("#inventoryCountTablePanel"))})

    # SKU single + multi paste via newline (ALL tab, default date range kept)
    ui.fill("sku", "MT220075-BK1-S")
    resp, payload, body = ui.click_search("/wms/inventoryCount/list")
    add_result(results, "ui.daily.sku.single_query",
               ok_code(payload) and total_of(payload) == 2 and body.get("sku") == "MT220075-BK1-S"
               and "IC202612151009" in " ".join(ui.rows("#inventoryCountTablePanel"))
               and any("SKU：MT220075-BK1-S" in c for c in ui.chips()),
               {"body": body, "total": total_of(payload), "chips": ui.chips()})
    ui.fill("sku", "MT220075-BK1-S\nMT220075-BK1f-S")
    resp, payload, body = ui.click_search("/wms/inventoryCount/list")
    add_result(results, "ui.daily.sku.multiline_paste",
               ok_code(payload) and total_of(payload) == 4 and "MT220075-BK1-S\nMT220075-BK1f-S" in str(body.get("sku"))
               and any("SKU（多）：2 个" in c for c in ui.chips()),
               {"body_sku": body.get("sku"), "total": total_of(payload), "chips": ui.chips()})
    # clear sku via clear button? fill empty
    ui.fill("sku", "")
    ui.fill("warehouseAreaName", "4D")
    resp, payload, body = ui.click_search("/wms/inventoryCount/list")
    add_result(results, "ui.daily.area.single_query",
               ok_code(payload) and total_of(payload) == 37 and body.get("warehouseAreaName") == "4D"
               and "IC202612161003" in " ".join(ui.rows("#inventoryCountTablePanel"))
               and any("库区：4D" in c for c in ui.chips()),
               {"body": body, "total": total_of(payload), "chips": ui.chips()})
    ui.fill("warehouseAreaName", "")
    # expand sourceNo? it was hidden in probe (advanced false); field() will click 展开
    ui.fill("sourceNo", "PK261214001014")
    resp, payload, body = ui.click_search("/wms/inventoryCount/list")
    add_result(results, "ui.daily.sourceNo.single_exact",
               ok_code(payload) and total_of(payload) == 1 and body.get("sourceNo") == "PK261214001014"
               and "IC202612161004" in " ".join(ui.rows("#inventoryCountTablePanel"))
               and any("来源单号：PK261214001014" in c for c in ui.chips()),
               {"body": body, "total": total_of(payload), "chips": ui.chips()})
    ui.fill("sourceNo", "PK261214001014,PK261215001005")
    resp, payload, body = ui.click_search("/wms/inventoryCount/list")
    add_result(results, "ui.daily.sourceNo.comma_not_split",
               ok_code(payload) and total_of(payload) == 0 and "暂无数据" in " ".join(ui.rows("#inventoryCountTablePanel")),
               {"body": body, "total": total_of(payload), "rows": ui.rows("#inventoryCountTablePanel")[:2]})

    # reset
    resp, payload = ui.click_reset("/wms/inventoryCount/list")
    add_result(results, "ui.daily.reset.restores_fields",
               ok_code(payload) and total_of(payload) in (2, 90, 125)
               and ui.field("sourceNo").locator("input").first.input_value() == ""
               and all(not c.startswith("来源单号") for c in ui.chips()),
               {"total": total_of(payload), "chips": ui.chips(), "url": page.url})

    # validation > 200 and only separators (front-end no request)
    ui.clear_cb()
    ui.fill("countNo", ",".join([f"BAD{i:04d}" for i in range(201)]))
    page.locator(".query-btn-primary:visible").last.click()
    msg = ui.wait_message("最多支持 200 个值")
    add_result(results, "ui.daily.validation.countNo_201_warning",
               msg is not None and "盘点单号" in msg and ui.last("/wms/inventoryCount/list") is None,
               {"message": msg, "requests": list(ui.callbacks)})
    ui.fill("countNo", ",，  ")
    page.locator(".query-btn-primary:visible").last.click()
    msg2 = ui.wait_message("请输入有效的盘点单号")
    add_result(results, "ui.daily.validation.countNo_only_separators",
               msg2 is not None and ui.last("/wms/inventoryCount/list") is None,
               {"message": msg2, "requests": list(ui.callbacks)})
    resp, payload = ui.click_reset("/wms/inventoryCount/list")
    page.wait_for_timeout(350)

    # ensure ALL tab for pagination
    all_tab = page.locator("[role=tab]:visible").filter(has_text="全部").first
    if "is-active" not in (all_tab.get_attribute("class") or ""):
        with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=15000) as info:
            all_tab.click()
        page.wait_for_timeout(350)
    # pagination next page
    ui.clear_cb()
    p2 = page.locator(".table-pagination .page-btn").filter(has_text="2").first
    if p2.count() == 0:
        p2 = page.locator(".table-pagination button[aria-label]").nth(2)
    with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=15000) as info:
        p2.click()
    payload = req_json(info.value)
    query = info.value.url.split("?", 1)[1] if "?" in info.value.url else ""
    page.wait_for_timeout(350)
    add_result(results, "ui.daily.pagination.page2",
               ok_code(payload) and "pageNum=2" in query and total_of(payload) == 90,
               {"query": query, "total": total_of(payload)})
    # page size 50
    ui.clear_cb()
    page.locator(".page-size-trigger:visible").last.click()
    page.wait_for_timeout(300)
    size_btn = page.locator(".page-size-item:visible").filter(has_text="50").first
    if size_btn.count() == 0:
        size_btn = page.locator(".page-size-item:visible").last
    with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=15000) as info:
        size_btn.click()
    payload = req_json(info.value)
    query = info.value.url.split("?", 1)[1] if "?" in info.value.url else ""
    page.wait_for_timeout(400)
    add_result(results, "ui.daily.pagination.page_size_50",
               ok_code(payload) and "pageSize=50" in query and len(ui.rows("#inventoryCountTablePanel")) == 50
               and total_of(payload) == 90,
               {"query": query, "total": total_of(payload), "rows": len(ui.rows("#inventoryCountTablePanel"))})

    # new count modal (switch WAIT_START tab first)
    wait_tab = page.locator("[role=tab]:visible").filter(has_text="待开始盘点").first
    if wait_tab.count():
        with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=15000):
            wait_tab.click()
        page.wait_for_timeout(350)
    open_btn = page.get_by_role("button", name="新增盘点任务", exact=True)
    if open_btn.count():
        with page.expect_response(lambda r: "/masterdata/warehouse/redis" in r.url
                                  and "warehouseIsHxOverseas" in r.url and "warehouseCategory=Logic" in r.url,
                                  timeout=20000) as info:
            open_btn.click()
        wh_resp = info.value
        wh_payload = req_json(wh_resp)
        wh_rows = rows_of(wh_payload) or wh_payload.get("data") or []
        url_q = wh_resp.url.split("?", 1)[1] if "?" in wh_resp.url else ""
        page.locator(".create-count-modal").wait_for(state="visible", timeout=10000)
        page.wait_for_timeout(300)
        add_result(results, "ui.daily.modal.warehouse_request_filtered",
                   "status=Enable" in url_q and "warehouseCategory=Logic" in url_q and "warehouseIsHxOverseas=0" in url_q
                   and ok_code(wh_payload) and len(wh_rows) > 0
                   and all(str(w.get("warehouseIsHxOverseas")) != "1" for w in wh_rows)
                   and all(str(w.get("warehouseCategory")) == "Logic" and str(w.get("status")) == "Enable" for w in wh_rows),
                   {"query": url_q, "rows": len(wh_rows), "sample": [(w.get("warehouseId"), w.get("warehouseName")) for w in wh_rows[:3]]})
        modal = page.locator(".create-count-modal")
        # open warehouse dropdown and inspect options count
        modal.get_by_text("请选择仓库", exact=True).click()
        options = page.locator(".create-count-select-popper:visible .el-select-dropdown__item")
        options.first.wait_for(state="visible", timeout=10000)
        option_texts = [t.strip() for t in options.all_text_contents()]
        hx_names = {str(w.get("warehouseName") or "").strip() for w in wh_rows if str(w.get("warehouseIsHxOverseas")) == "1"}
        add_result(results, "ui.daily.modal.options_match_response_and_no_hx",
                   len(option_texts) == len(wh_rows)
                   and all("美中PL-SHOP海外仓" != x for x in option_texts)
                   and any("厦门普货仓" == x for x in option_texts),
                   {"options": len(option_texts), "expected": len(wh_rows), "has_xiamen": "厦门普货仓" in option_texts,
                    "has_hx_name": "美中PL-SHOP海外仓" in option_texts})
        search = modal.get_by_role("combobox").first
        search.fill("美中PL-SHOP海外仓")
        page.wait_for_timeout(400)
        vis_texts = [t.strip() for t in page.locator(".create-count-select-popper:visible .el-select-dropdown__item").all_text_contents()]
        add_result(results, "ui.daily.modal.search_hx_returns_zero",
                   all("美中PL-SHOP海外仓" != x for x in vis_texts),
                   {"visible_options": vis_texts[:5]})
        modal.locator(".standard-modal-close").first.click()
        page.wait_for_timeout(300)
        add_result(results, "ui.daily.modal.close", page.locator(".create-count-modal").count() == 0 or not page.locator(".create-count-modal").is_visible(),
                   {"visible": page.locator(".create-count-modal").is_visible() if page.locator(".create-count-modal").count() else False})
    else:
        add_result(results, "ui.daily.modal.open_button_present", False, {"tab_tabs": tabs_text})

    # warehouse physical/region/logic linkage (query panel)
    try:
        ui.goto(DAILY_PATH, "/wms/inventoryCount/list")
        page.locator("#inventoryCountTablePanel").wait_for(state="visible", timeout=15000)
        wf = page.locator(".inventory-count-warehouse-filter").first
        if wf.count() == 0:
            ui.field("warehouseId")
            wf = page.locator(".inventory-count-warehouse-filter").first
        wf.locator(".el-select").nth(0).click()
        page.wait_for_timeout(500)
        phys_opts = [t.strip() for t in page.locator(".el-select-dropdown:visible .el-select-dropdown__item").all_text_contents()]
        extra["daily_physical_options_sample"] = phys_opts[:10]
        # choose 国贸同安仓
        opt = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(has_text="国贸同安仓").first
        opt.click()
        page.wait_for_timeout(500)
        wf.locator(".el-select").nth(1).click()
        page.wait_for_timeout(500)
        region_opts = [t.strip() for t in page.locator(".el-select-dropdown:visible .el-select-dropdown__item").all_text_contents()]
        r_opt = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(has_text="国贸同安仓").first
        add_result(results, "ui.daily.warehouse_link.region_filtered",
                   r_opt.count() > 0 and all("控股" not in x for x in region_opts),
                   {"region_options": region_opts[:10]})
        if r_opt.count():
            r_opt.click()
            page.wait_for_timeout(500)
        wf.locator(".el-select").nth(2).click()
        page.wait_for_timeout(500)
        logic_opts = [t.strip() for t in page.locator(".el-select-dropdown:visible .el-select-dropdown__item").all_text_contents()]
        extra["daily_logic_options"] = logic_opts[:20]
        add_result(results, "ui.daily.warehouse_link.logic_options_exclude_hx",
                   len(logic_opts) > 0 and "美中PL-SHOP海外仓" not in logic_opts and "厦门普货仓" in logic_opts,
                   {"logic_count": len(logic_opts), "has_xiamen": "厦门普货仓" in logic_opts,
                    "has_hx": "美中PL-SHOP海外仓" in logic_opts})
        # choose 厦门普货仓
        l_opt = page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(has_text="厦门普货仓").first
        if l_opt.count():
            l_opt.click()
        page.wait_for_timeout(400)
        # switch ALL then search
        all_tab = page.locator("[role=tab]:visible").filter(has_text="全部").first
        if all_tab.count():
            with page.expect_response(lambda r: "/wms/inventoryCount/list" in r.url, timeout=15000):
                all_tab.click()
            page.wait_for_timeout(300)
        resp, payload, body = ui.click_search("/wms/inventoryCount/list")
        add_result(results, "ui.daily.warehouse_link.search_request_scope",
                   ok_code(payload) and body.get("physicalWarehouseId") is not None and body.get("regionWarehouseId") is not None
                   and all("美中PL-SHOP海外仓" not in r for r in ui.rows("#inventoryCountTablePanel")),
                   {"body": body, "total": total_of(payload), "chips": ui.chips()})
    except Exception as exc:
        add_result(results, "ui.daily.warehouse_link.exception", False, {"error": str(exc)})

    save_results("ui_partial_daily", results, {"extra": extra, "screenshots": shots})
    # ================= LACK ABNORMAL UI =================
    ui.goto(LACK_PATH, "/wms/lackAbnormal/count/list")
    page.locator("#lackAbnormalTablePanel").wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(500)
    shots["lack_default"] = ui.shot("ui_lack_default")
    fields_info = []
    for el in page.locator("[data-query-field-key]:visible").all():
        key = el.get_attribute("data-query-field-key")
        ph = ""
        ta = el.locator("textarea")
        inp = el.locator("input")
        if ta.count():
            ph = ta.first.get_attribute("placeholder") or ""
        elif inp.count():
            ph = inp.first.get_attribute("placeholder") or ""
        fields_info.append({"key": key, "textarea": ta.count() > 0, "placeholder": ph})
    extra["lack_ui_fields"] = fields_info
    add_result(results, "ui.lack.fields.order_and_placeholders",
               [f["key"] for f in fields_info][:5] == ["positionName", "sku", "lackNo", "countNo", "outboundOrderNo"]
               and all(f["textarea"] for f in fields_info[:5])
               and fields_info[0]["placeholder"] == "多个用逗号或换行分隔"
               and all(f["placeholder"] == "多个用逗号、空格或换行分隔" for f in fields_info[1:5]),
               {"fields": fields_info})
    initial_rows = ui.rows("#lackAbnormalTablePanel")
    add_result(results, "ui.lack.default.no_hx_from_dom",
               len(initial_rows) > 0 and all("美中PL-SHOP海外仓" not in r for r in initial_rows)
               and any("厦门普货仓" in r for r in initial_rows),
               {"rows_preview": initial_rows[:2]})
    # multi-field batch query (newline in position, sku)
    ui.fill("positionName", "4D22-10\n4D10-11")
    ui.fill("sku", "MT220075-BK1f-S")
    resp, payload, body = ui.click_search("/wms/lackAbnormal/count/list")
    rows_now = ui.rows("#lackAbnormalTablePanel")
    add_result(results, "ui.lack.multi_fields.query",
               ok_code(payload) and body.get("positionName") == "4D22-10\n4D10-11" and body.get("sku") == "MT220075-BK1f-S"
               and any("920576400149393434".__len__() and "4D22-10" in r for r in rows_now)
               and any("库位（多）：2 个" in c for c in ui.chips())
               and any("SKU：MT220075-BK1f-S" in c for c in ui.chips()),
               {"body": body, "total": total_of(payload), "chips": ui.chips(), "sample_rows": rows_now[:2]})
    # delete position chip
    ui.clear_cb()
    pos_chip = page.locator(".query-chip:visible").filter(has_text="库位").first
    with page.expect_response(lambda r: "/wms/lackAbnormal/count/list" in r.url, timeout=15000) as info:
        pos_chip.click()
    payload = req_json(info.value)
    page.wait_for_timeout(350)
    add_result(results, "ui.lack.delete_chip",
               ok_code(payload) and ui.field("positionName").locator("textarea").first.input_value() == ""
               and not any(c.startswith("库位") for c in ui.chips()),
               {"total": total_of(payload), "chips": ui.chips()})
    # reset
    resp, payload = ui.click_reset("/wms/lackAbnormal/count/list")
    add_result(results, "ui.lack.reset.restores_fields",
               ok_code(payload) and ui.field("sku").locator("textarea").first.input_value() == ""
               and all(not c.startswith("SKU") for c in ui.chips())
               and any("缺货登记时间" in c for c in ui.chips()),
               {"total": total_of(payload), "chips": ui.chips()})
    # paste multiline+tab into lackNo (historical display values)
    ui.fill("lackNo", "BO20261215001140\tBO20261117001124")
    resp, payload, body = ui.click_search("/wms/lackAbnormal/count/list")
    rows_now = ui.rows("#lackAbnormalTablePanel")
    add_result(results, "ui.lack.lackNo.multiline_tab_paste",
               ok_code(payload) and total_of(payload) >= 2
               and any("BO20261215001140" in r for r in rows_now)
               and any("BO20261117001124" in r for r in rows_now),
               {"body": body, "total": total_of(payload), "chips": ui.chips()})
    # historical position display via outbound order
    ui.fill("lackNo", "")
    ui.fill("outboundOrderNo", "WOS26121501610")
    resp, payload, body = ui.click_search("/wms/lackAbnormal/count/list")
    rows_now = ui.rows("#lackAbnormalTablePanel")
    add_result(results, "ui.lack.historical_position.display_and_filter",
               ok_code(payload) and total_of(payload) == 1 and any("4D22-10" in r for r in rows_now),
               {"body": body, "total": total_of(payload), "rows": rows_now})
    # positionName query includes historical row
    ui.fill("outboundOrderNo", "")
    ui.fill("positionName", "4D22-10")
    resp, payload, body = ui.click_search("/wms/lackAbnormal/count/list")
    rows_now = ui.rows("#lackAbnormalTablePanel")
    add_result(results, "ui.lack.positionName.historical_filter_ui",
               ok_code(payload) and any("MT220075-BK1f-S" in r and "4D22-10" in r for r in rows_now),
               {"total": total_of(payload), "sample": rows_now[:2]})
    # validation 201
    ui.clear_cb()
    ui.fill("countNo", ",".join([f"BAD{i:04d}" for i in range(201)]))
    page.locator(".query-btn-primary:visible").last.click()
    msg = ui.wait_message("最多支持 200 个值")
    add_result(results, "ui.lack.validation.countNo_201_warning",
               msg is not None and "盘点单号" in msg and ui.last("/wms/lackAbnormal/count/list") is None,
               {"message": msg})
    ui.fill("countNo", "")
    # pagination: reset, page 2
    resp, payload = ui.click_reset("/wms/lackAbnormal/count/list")
    page.wait_for_timeout(300)
    ui.clear_cb()
    p2 = page.locator(".table-pagination .page-btn").filter(has_text="2").first
    with page.expect_response(lambda r: "/wms/lackAbnormal/count/list" in r.url, timeout=15000) as info:
        p2.click()
    payload = req_json(info.value)
    page.wait_for_timeout(300)
    add_result(results, "ui.lack.pagination.page2",
               ok_code(payload) and total_of(payload) == 318 and "pageNum=2" in info.value.url,
               {"total": total_of(payload), "url": info.value.url})

    save_results("ui_partial_lack", results, {"extra": extra, "screenshots": shots})
    # ================= TRANSFER ABNORMAL UI =================
    ui.goto(TRANSFER_PATH, "/wms/lackAbnormal/list")
    page.locator("#lackAbnormalTablePanel").wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(500)
    shots["transfer_default"] = ui.shot("ui_transfer_default")
    transfer_fields = []
    for el in page.locator("[data-query-field-key]:visible").all():
        key = el.get_attribute("data-query-field-key")
        transfer_fields.append({"key": key, "textarea": el.locator("textarea").count() > 0})
    extra["transfer_ui_fields"] = transfer_fields
    headers = [t.strip().replace("\n", " ") for t in page.locator("#lackAbnormalTablePanel thead th").all_inner_texts()]
    extra["transfer_ui_headers"] = headers
    add_result(results, "ui.transfer.fields_original_no_batch",
               [f["key"] for f in transfer_fields] == ["warehouseId", "positionName", "sku", "registerTime", "areaId"]
               and all(not f["textarea"] for f in transfer_fields)
               and all(k not in [f["key"] for f in transfer_fields] for k in ("lackNo", "countNo", "outboundOrderNo")),
               {"fields": transfer_fields})
    add_result(results, "ui.transfer.headers_original",
               headers == ["", "仓库名称", "库位名称", "标记缺货人", "缺货登记时间", "商品SKU", "拣货人", "缺货数量", "缺货单号", "出库计划", "操作"],
               {"headers": headers})
    add_result(results, "ui.transfer.contains_action_button",
               page.locator("#lackAbnormalTablePanel .row-action").filter(has_text="驳回调拨出库单").count() > 0,
               {"row_action_count": page.locator("#lackAbnormalTablePanel .row-action").count()})
    last_get = ui.last("/wms/lackAbnormal/list")
    add_result(results, "ui.transfer.list_uses_get_and_lackType_transfer",
               last_get is not None and last_get["method"] == "GET" and "lackType=TRANSFER" in last_get["url"],
               {"last_get": last_get})
    # UI sku query old behavior (comma split)
    ui.fill("sku", "B180123-BN5-S,MT220075-BK1-S")
    resp, payload, body = ui.click_search("/wms/lackAbnormal/list")
    add_result(results, "ui.transfer.sku_query_old_split",
               ok_code(payload) and total_of(payload) > 0,
               {"total": total_of(payload), "chips": ui.chips()})

    save_results("ui_partial_transfer", results, {"extra": extra, "screenshots": shots})
    # ================= ANNUAL UI =================
    ui.goto(ANNUAL_PATH, "/wms/annualInventoryCount/list")
    page.locator("#annual-count-list").wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(500)
    shots["annual_batches"] = ui.shot("ui_annual_batches")
    expand_btn = page.locator(".query-actions button:visible").filter(has_text="展开").first
    if expand_btn.count():
        expand_btn.click()
        page.wait_for_timeout(250)
    batch_fields_all = []
    for el in page.locator("[data-query-field-key]").all():
        key = el.get_attribute("data-query-field-key")
        batch_fields_all.append({"key": key, "visible": el.is_visible(),
                                 "textarea": el.locator("textarea").count() > 0})
    batch_fields = [f for f in batch_fields_all if f["visible"]]
    extra["annual_batch_fields"] = batch_fields
    extra["annual_batch_fields_all_dom"] = batch_fields_all
    expected_keys = ["title", "batchNo", "sourceNo", "year", "createBy", "method", "status"]
    visible_keys = [f["key"] for f in batch_fields]
    add_result(results, "ui.annual.batch.fields_order",
               visible_keys == expected_keys
               and next(f for f in batch_fields if f["key"] == "batchNo")["textarea"]
               and next(f for f in batch_fields if f["key"] == "sourceNo")["textarea"],
               {"fields_visible": batch_fields})
    last_b = ui.last("/wms/annualInventoryCount/list")
    batch_rows = ui.rows("#annual-count-list")
    add_result(results, "ui.annual.batch.default_no_hx",
               last_b is not None and last_b["total"] == 114 and len(batch_rows) == 20
               and all("YCP918824772761190412" not in r for r in batch_rows),
               {"last": last_b, "rows_preview": batch_rows[:2]})
    # multi batchNo query
    ui.fill("batchNo", "YCP918773324727848964\nYCP912698726819237892")
    resp, payload, body = ui.click_search("/wms/annualInventoryCount/list")
    add_result(results, "ui.annual.batch.batchNo_multiline",
               ok_code(payload) and total_of(payload) == 2 and body.get("batchNo") == "YCP918773324727848964\nYCP912698726819237892"
               and any("盘点批次号（多）：2 个" in c for c in ui.chips()),
               {"body": body, "total": total_of(payload), "chips": ui.chips()})
    # hx batchNo -> empty
    ui.fill("batchNo", "YCP918824772761190412")
    resp, payload, body = ui.click_search("/wms/annualInventoryCount/list")
    add_result(results, "ui.annual.batch.hx_batch_empty",
               ok_code(payload) and total_of(payload) == 0,
               {"total": total_of(payload), "rows": ui.rows("#annual-count-list")[:2]})
    # sourceNo validation 201
    ui.clear_cb()
    ui.fill("sourceNo", ",".join([f"BADS{i:04d}" for i in range(201)]))
    page.locator(".query-btn-primary:visible").last.click()
    msg = ui.wait_message("最多支持 200 个值")
    add_result(results, "ui.annual.batch.sourceNo_201_warning",
               msg is not None and "来源单号" in msg and ui.last("/wms/annualInventoryCount/list") is None,
               {"message": msg})
    resp, payload = ui.click_reset("/wms/annualInventoryCount/list")
    page.wait_for_timeout(300)

    # switch execution tab (panel is kept mounted by v-show; may not trigger a new request)
    ui.clear_cb()
    exec_tab = page.locator("[role=tab]:visible").filter(has_text="执行任务").first
    exec_tab.click()
    page.locator("#annual-execution-tasks").wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(700)
    shots["annual_execution"] = ui.shot("ui_annual_execution")
    last_tasks = ui.last("/wms/inventoryCount/workbench/tasks") or ui.last("/workbench/tasks")
    if last_tasks is None:
        resp, p_tasks, _ = ui.click_search("/wms/annualInventoryCount/workbench/tasks")
        payload = p_tasks
        last_tasks = ui.last("/workbench/tasks")
    else:
        payload = {"code": last_tasks.get("code"), "total": last_tasks.get("total"), "rows": []}
    exec_fields = []
    for el in page.locator("[data-query-field-key]:visible").all():
        key = el.get_attribute("data-query-field-key")
        if key not in [f["key"] for f in exec_fields]:
            exec_fields.append({"key": key, "textarea": el.locator("textarea").count() > 0})
    extra["annual_exec_fields"] = exec_fields
    exec_rows = ui.rows("#annual-execution-tasks")
    add_result(results, "ui.annual.exec.fields_batch_keys",
               all(k in [f["key"] for f in exec_fields] for k in ["taskNos", "batchNo", "sourceNo", "warehouseIds", "warehouseAreaName"])
               and all(f["textarea"] for f in exec_fields if f["key"] in ("taskNos", "batchNo", "sourceNo", "warehouseAreaName")),
               {"fields": exec_fields})
    add_result(results, "ui.annual.exec.default_no_hx",
               ok_code(payload) and total_of(payload) == 272 and len(exec_rows) == 20
               and all("YC918824772782161975" not in r for r in exec_rows),
               {"total": total_of(payload), "rows": len(exec_rows), "sample": exec_rows[:1]})
    # checkbox selection toggles export button text
    cb = page.locator("#annual-execution-tasks input.standard-checkbox[aria-label^='选择盘点单']").first
    if cb.count():
        cb.evaluate("el => el.click()")
        page.wait_for_timeout(300)
        sel_text = page.get_by_role("button", name="导出选中明细", exact=True).count()
        cb.evaluate("el => el.click()")
        page.wait_for_timeout(300)
        unsel_text = page.get_by_role("button", name="导出查询明细", exact=True).count()
        add_result(results, "ui.annual.exec.selection_button_text_toggle",
                   sel_text > 0 and unsel_text > 0, {"selected_btn": sel_text, "unselected_btn": unsel_text})
    else:
        add_result(results, "ui.annual.exec.selection_button_text_toggle", False, {"error": "checkbox not found"})
    # execution taskNos multi query
    ui.fill("taskNos", "YC918773356558422050\nYC914470594295320586")
    resp, payload, body = ui.click_search("/wms/annualInventoryCount/workbench/tasks")
    add_result(results, "ui.annual.exec.taskNos_multiline",
               ok_code(payload) and total_of(payload) == 2
               and all(x in " ".join(ui.rows("#annual-execution-tasks")) for x in ("YC918773356558422050", "YC914470594295320586"))
               and any("盘点单号（多）：2 个" in c for c in ui.chips()),
               {"body": body, "total": total_of(payload), "chips": ui.chips()})
    # execution sku query
    ui.fill("taskNos", "")
    ui.fill("skus", "MT240027-BK1-XL")
    resp, payload, body = ui.click_search("/wms/annualInventoryCount/workbench/tasks")
    add_result(results, "ui.annual.exec.sku_query",
               ok_code(payload) and total_of(payload) == 1
               and "YC918773356558422050" in " ".join(ui.rows("#annual-execution-tasks")),
               {"body": body, "total": total_of(payload), "chips": ui.chips()})
    # hx taskNos -> empty
    ui.fill("skus", "")
    ui.fill("taskNos", "YC918824772782161975")
    resp, payload, body = ui.click_search("/wms/annualInventoryCount/workbench/tasks")
    add_result(results, "ui.annual.exec.hx_task_empty",
               ok_code(payload) and total_of(payload) == 0,
               {"total": total_of(payload), "rows": ui.rows("#annual-execution-tasks")[:2]})
    resp, payload = ui.click_reset("/wms/annualInventoryCount/workbench/tasks")
    add_result(results, "ui.annual.exec.reset",
               ok_code(payload) and total_of(payload) == 272,
               {"total": total_of(payload)})

    path, summary = save_results("ui", results, {"extra": extra, "screenshots": shots})
    print("RESULT_FILE", path)
    print("SUMMARY", summary["total"], summary["passed"], summary["failed"])
    for f in summary["failures"]:
        print("FAIL", f["name"], json.dumps(f["detail"], ensure_ascii=False)[:900])
    return {"file": path, "passed": summary["passed"], "failed": summary["failed"], "total": summary["total"]}
