"""T-16603 包裹质检导出内容核对。下载列表/明细 xlsx 后核对表头与数据行。"""

from __future__ import annotations

import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}

EXPECTED_LIST_HEADER = [
    "质检单号", "SPU", "状态", "来源", "检验类型", "关联单号", "质检员", "业务员", "推送人",
    "订单数量", "仓库", "疵品数量", "复核数", "疵品率", "调入仓", "查货时间", "完成时间", "备注",
    "效率", "疵品处理", "业务确认", "抽检比例", "调拨单号", "创建时间", "执行完成时间",
]

EXPECTED_DETAIL_HEADER = [
    "质检单号", "质检类型", "关联单号", "检验类型", "质检执行", "SKU", "订单数量", "需检数",
    "实际质检数量", "发货仓库", "状态", "质检员", "疵品数", "完成时间", "执行完成时间",
    "质检部备注", "业务备注", "采购单总数", "供应商", "调拨时间",
]


def read_xlsx(path: Path) -> list[list[str]]:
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


def _download(page, action, prefix: str, data_home: str) -> Path:
    downloads: list = []
    page.on("download", lambda item: downloads.append(item))
    action()
    for _ in range(150):
        if downloads:
            break
        page.wait_for_timeout(200)
    if not downloads:
        raise AssertionError(f"{prefix} 没有产生下载文件")
    download = downloads[0]
    target = Path(data_home) / "artifacts" / f"{prefix}-{download.suggested_filename}"
    target.parent.mkdir(parents=True, exist_ok=True)
    download.save_as(target)
    return target


def _open_list(page, base: str) -> None:
    page.goto(f"{base}/purchase/qc/packageQc")
    page.locator(".package-qc-table tbody tr").first.wait_for(state="visible", timeout=30000)


def export_list_check(ctx) -> None:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    _open_list(page, base)

    target = _download(page, lambda: page.get_by_role("button", name="导出", exact=True).click(),
                       "package-qc-export", ctx.workspace_dir)

    rows = read_xlsx(target)
    if not rows:
        raise AssertionError(f"导出文件为空：{target}")
    if rows[0] != EXPECTED_LIST_HEADER:
        raise AssertionError(f"列表导出表头不符：{rows[0]}")
    data = [row for row in rows[1:] if any(cell.strip() for cell in row)]
    if not data:
        raise AssertionError("列表导出只有表头，没有数据行")
    for index, row in enumerate(data, 2):
        qc_no = row[0].strip() if row else ""
        status = row[2].strip() if len(row) > 2 else ""
        if not qc_no.startswith("QA"):
            raise AssertionError(f"第 {index} 行质检单号异常：{qc_no!r}")
        if not status:
            raise AssertionError(f"第 {index} 行状态为空：{qc_no}")


def export_detail_check(ctx) -> None:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    qc_no = ctx.vars.get("qc_no", "QA261112001015")
    _open_list(page, base)

    row = page.locator(".package-qc-table tbody tr", has_text=qc_no).first
    row.locator("input[type=checkbox]").first.check()

    target = _download(page, lambda: page.get_by_role("button", name="明细导出", exact=True).click(),
                       "package-qc-detail-export", ctx.workspace_dir)

    rows = read_xlsx(target)
    if not rows:
        raise AssertionError(f"明细导出文件为空：{target}")
    if rows[0] != EXPECTED_DETAIL_HEADER:
        raise AssertionError(f"明细导出表头不符：{rows[0]}")
    data = [row for row in rows[1:] if any(cell.strip() for cell in row)]
    if not data:
        raise AssertionError(f"明细导出只有表头：{qc_no}")
    for index, item in enumerate(data, 2):
        if (item[0].strip() if item else "") != qc_no:
            raise AssertionError(f"第 {index} 行质检单号不是 {qc_no}：{item[:1]}")
