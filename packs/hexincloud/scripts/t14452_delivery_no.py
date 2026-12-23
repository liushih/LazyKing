"""14452 回归：可提货行提货单号统一显示「未生成正式提货单」（页面 + 导出）。"""

from __future__ import annotations

import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

NOT_FORMAL = "未生成正式提货单"
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
PLACEHOLDER = re.compile(r"^\d{15,}$")


def _header_index(page, name: str) -> int:
    headers = [th.inner_text().strip() for th in page.locator("#deliveryOrderTablePanel thead th").all()]
    for index, text in enumerate(headers):
        if text == name:
            return index
    raise AssertionError(f"表头里没有「{name}」列：{headers}")


def filter_pickable(ctx):
    """提货单状态选「可提货」。"""
    page = ctx.page
    field = page.locator('label[data-query-field-key="deliveryStatus"]').first
    field.locator(".el-select").first.click()
    option = page.locator(".el-select-dropdown__item:visible", has_text="可提货").last
    option.wait_for(state="visible", timeout=10000)
    option.click()
    return {}


def assert_page_rows(ctx):
    """页面行断言：状态=可提货，提货单号一律「未生成正式提货单」，不出现占位主键。"""
    page = ctx.page
    page.locator("#deliveryOrderTablePanel tbody tr").first.wait_for(state="visible", timeout=60000)
    status_idx = _header_index(page, "状态")
    no_idx = _header_index(page, "提货单号")

    rows = page.locator("#deliveryOrderTablePanel tbody tr").all()
    if not rows:
        raise AssertionError("可提货筛选后列表为空，无法验证")
    checked = 0
    for index, tr in enumerate(rows, 1):
        cells = tr.locator("td")
        status = cells.nth(status_idx).inner_text().strip()
        no_text = cells.nth(no_idx).inner_text().strip().splitlines()[0].strip() if cells.nth(no_idx).inner_text().strip() else ""
        if status != "可提货":
            raise AssertionError(f"第 {index} 行状态不是可提货：{status!r}")
        if no_text != NOT_FORMAL:
            raise AssertionError(f"第 {index} 行提货单号应为「{NOT_FORMAL}」，实际 {no_text!r}")
        checked += 1
    print(f"页面检查 {checked} 行：状态=可提货，提货单号均为「{NOT_FORMAL}」")
    return {"rows": str(checked)}


def _read_xlsx(path: Path) -> list[list[str]]:
    with zipfile.ZipFile(path) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", NS):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
        sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
        rows: list[list[str]] = []
        for row in sheet.findall(".//m:sheetData/m:row", NS):
            values: list[str] = []
            for cell in row.findall("m:c", NS):
                kind = cell.get("t")
                raw = cell.find("m:v", NS)
                inline = cell.find("m:is", NS)
                if kind == "s" and raw is not None:
                    values.append(shared[int(raw.text)])
                elif kind == "inlineStr" and inline is not None:
                    values.append("".join(t.text or "" for t in inline.iter(f"{{{NS['m']}}}t")))
                else:
                    values.append(raw.text if raw is not None else "")
            rows.append(values)
        return rows


def download_and_check(ctx):
    """等导出任务可下载，落盘后核对提货单号列。"""
    page = ctx.page
    dialog = page.locator(".user-task-progress-dialog")
    dialog.wait_for(state="visible", timeout=30000)
    button = dialog.locator("button", has_text=re.compile("下载文件|重新下载")).first
    button.wait_for(state="visible", timeout=180000)
    with page.expect_download(timeout=60000) as info:
        button.click()
    download = info.value
    target = Path(ctx.workspace_dir) / "artifacts" / f"t14452-导出-{download.suggested_filename}"
    target.parent.mkdir(parents=True, exist_ok=True)
    download.save_as(target)

    rows = _read_xlsx(target)
    if not rows:
        raise AssertionError(f"导出文件为空：{target}")
    header = [str(cell).strip() for cell in rows[0]]
    if "提货单号" not in header:
        raise AssertionError(f"导出表头缺少「提货单号」：{header}")
    col = header.index("提货单号")
    data = [row for row in rows[1:] if any(str(cell).strip() for cell in row)]
    if not data:
        raise AssertionError("导出只有表头，没有数据行")

    bad = []
    for index, row in enumerate(data, 2):
        value = str(row[col]).strip() if col < len(row) else ""
        if PLACEHOLDER.match(value) or value == "" or value != NOT_FORMAL:
            bad.append((index, value))
    if bad:
        raise AssertionError(f"导出提货单号列有 {len(bad)} 行不符（应为「{NOT_FORMAL}」），示例：{bad[:5]}")
    print(f"导出检查 {len(data)} 行：提货单号列均为「{NOT_FORMAL}」 -> {target}")
    return {"rows": str(len(data)), "file": str(target)}


def official_fill_out_no(ctx):
    """官方仓调拨出库：按出库单号筛选。"""
    page = ctx.page
    out_no = ctx.vars["official_out_no"]
    field = page.locator('label[data-query-field-key="outNo"]').first
    if not field.locator("input").first.is_visible():
        page.get_by_role("button", name="展开", exact=True, last=True).click()
    field.locator("input").first.fill(out_no)
    return {}


def official_assert_row(ctx):
    """官方仓调拨出库：命中行的「提货单」列显示「未生成正式提货单」。"""
    page = ctx.page
    out_no = ctx.vars["official_out_no"]
    panel = page.locator("#officialTransferOutboundTablePanel")
    panel.locator("tbody tr").first.wait_for(state="visible", timeout=60000)
    headers = [th.inner_text().strip() for th in panel.locator("thead th").all()]
    if "提货单" not in headers:
        raise AssertionError(f"表头缺少「提货单」列：{headers}")
    col = headers.index("提货单")
    row = panel.locator("tbody tr", has_text=out_no).first
    row.wait_for(state="visible", timeout=30000)
    text = row.locator("td").nth(col).inner_text().strip()
    if NOT_FORMAL not in text:
        raise AssertionError(f"{out_no} 提货单列应含「{NOT_FORMAL}」，实际 {text!r}")
    if any(PLACEHOLDER.match(line.strip()) for line in text.splitlines()):
        raise AssertionError(f"{out_no} 提货单列露出占位主键：{text!r}")
    print(f"官方仓调拨出库 {out_no}：提货单列 =「{text.replace(chr(10), ' / ')}」")
    return {}


def official_download_and_check(ctx):
    """官方仓调拨出库导出：核对提货单列。"""
    page = ctx.page
    dialog = page.locator(".user-task-progress-dialog")
    dialog.wait_for(state="visible", timeout=30000)
    button = dialog.locator("button", has_text=re.compile("下载文件|重新下载")).first
    button.wait_for(state="visible", timeout=180000)
    with page.expect_download(timeout=60000) as info:
        button.click()
    download = info.value
    target = Path(ctx.workspace_dir) / "artifacts" / f"t14452-官方导出-{download.suggested_filename}"
    target.parent.mkdir(parents=True, exist_ok=True)
    download.save_as(target)

    rows = _read_xlsx(target)
    if not rows:
        raise AssertionError(f"导出文件为空：{target}")
    header = [str(cell).strip() for cell in rows[0]]
    if "提货单" not in header:
        raise AssertionError(f"导出表头缺少「提货单」：{header}")
    col = header.index("提货单")
    data = [row for row in rows[1:] if any(str(cell).strip() for cell in row)]
    if not data:
        raise AssertionError("导出只有表头，没有数据行")
    values = [str(row[col]).strip() if col < len(row) else "" for row in data]
    bad = [
        (i, v)
        for i, v in enumerate(values, 2)
        if NOT_FORMAL not in v or any(PLACEHOLDER.match(line.strip()) for line in v.splitlines())
    ]
    if bad:
        raise AssertionError(f"导出提货单列有 {len(bad)} 行不符，示例：{bad[:5]}")
    print(f"官方导出检查 {len(data)} 行：提货单列均为「{NOT_FORMAL}」 -> {target}")
    return {"rows": str(len(data)), "file": str(target)}


def b2d_filter_pickable(ctx):
    """B2D 出库待发货：提货单状态选「可提货」。"""
    page = ctx.page
    field = page.locator('label[data-query-field-key="deliveryStatus"]').first
    if not field.is_visible():
        page.get_by_role("button", name="展开", exact=True).last.click()
        field.wait_for(state="visible", timeout=10000)
    field.locator(".el-select").first.click()
    option = page.locator(".el-select-dropdown__item:visible", has_text="可提货").last
    option.wait_for(state="visible", timeout=10000)
    option.click()
    return {}


def b2d_assert_delivery_line(ctx):
    """B2D 待发货行：单号列的「提货：」行显示「未生成正式提货单」，不出现占位主键。"""
    page = ctx.page
    table = page.locator("table.picking-plan-table")
    table.locator("tbody tr").first.wait_for(state="visible", timeout=60000)
    headers = [th.inner_text().strip() for th in table.locator("thead th").all()]
    if "单号" not in headers:
        raise AssertionError(f"表头缺少「单号」列：{headers}")
    doc_col = headers.index("单号")
    rows = table.locator("tbody tr").all()
    if not rows:
        raise AssertionError("待发货筛选后列表为空，无法验证")
    checked = 0
    for index, tr in enumerate(rows, 1):
        text = tr.inner_text()
        if "可提货" not in text:
            continue
        cell = tr.locator("td").nth(doc_col).inner_text()
        m = re.search(r"(?m)^提货\s*$\n([^\n]+)", cell)
        if not m:
            raise AssertionError(f"第 {index} 行单号列没有提货行：{cell!r}")
        value = m.group(1).strip()
        if value != NOT_FORMAL:
            raise AssertionError(f"第 {index} 行提货行应为「{NOT_FORMAL}」，实际 {value!r}")
        checked += 1
    if checked == 0:
        raise AssertionError("没有命中可提货行，无法验证")
    print(f"B2D 待发货检查 {checked} 行：提货行均为「{NOT_FORMAL}」")
    return {"rows": str(checked)}
