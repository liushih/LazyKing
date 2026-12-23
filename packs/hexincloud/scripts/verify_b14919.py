"""B-14919 测试环境验证：重组工单公共导入模板下载，核对说明行与必填星号，并生成标注证据截图。"""

from __future__ import annotations

import json
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image, ImageDraw, ImageFont

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

EXPECTED_INSTRUCTIONS = (
    "1.标注*为必填\n"
    "2.一个重组工单号的重组类型、领用仓库、完工仓库、优先级只填写一行即可，若填写多行，以第一行为准，"
    "若领用仓库/完工仓库涉及WMS海外仓，领用第三方仓SKU与完工第三方仓SKU必填\n"
    "3.退料、完工默认不质检\n"
    "4.excel的重组工单号当本次导入的分组号，用来把多行合成一张单，不作为正式工单号"
)
EXPECTED_HEADERS = [
    "*重组工单号", "*重组类型", "*领用仓库", "*完工仓库", "*领用SKU", "领用第三方仓SKU",
    "*领用每批配比", "*领用计划数量", "*完工SKU", "完工第三方仓SKU", "*完工每批配比",
    "*完工计划数量", "库内重组工单备注", "退料是否需质检", "完工是否需质检", "*优先级",
]
EXPECTED_REQUIRED = [h for h in EXPECTED_HEADERS if h.startswith("*")]


def _font(size: int, bold: bool = False):
    candidates = [
        "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
    ]
    for p in candidates:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _annotate(src: Path, dst: Path, boxes: list[dict]) -> None:
    img = Image.open(src).convert("RGB")
    dr = ImageDraw.Draw(img)
    font = _font(18, True)
    for b in boxes:
        x0, y0, x1, y1 = [int(v) for v in b["bbox"]]
        color = b.get("color", "#e02020")
        pad = 5
        dr.rectangle([x0 - pad, y0 - pad, x1 + pad, y1 + pad], outline=color, width=4)
        label = b["label"]
        tw = int(dr.textlength(label, font=font))
        lx = max(8, min(x0 - pad, img.width - tw - 24))
        ly = y0 - pad - 36
        if ly < 6:
            ly = y1 + pad + 6
        dr.rounded_rectangle([lx, ly, lx + tw + 16, ly + 30], radius=6, fill=color)
        dr.text((lx + 8, ly + 4), label, font=font, fill="white")
    img.save(dst)


def _read_xlsx(path: Path) -> dict:
    with zipfile.ZipFile(path) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", NS):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        relmap = {r.get("Id"): r.get("Target") for r in rels}
        sheets: list[tuple[str, str]] = []
        for sh in wb.findall("m:sheets/m:sheet", NS):
            target = relmap[sh.get(f"{{{REL_NS}}}id")].lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            sheets.append((sh.get("name"), target))
        sheet_name, sheet_path = sheets[0]
        root = ET.fromstring(z.read(sheet_path))
        rows: dict[int, dict[str, dict]] = {}
        for row in root.findall(".//m:sheetData/m:row", NS):
            rnum = int(row.get("r"))
            cells = {}
            for c in row.findall("m:c", NS):
                ref = c.get("r")
                col = "".join(ch for ch in ref if ch.isalpha())
                t = c.get("t")
                v = c.find("m:v", NS)
                if t == "s":
                    val = shared[int(v.text)] if v is not None and v.text is not None else ""
                elif t == "inlineStr":
                    val = "".join(x.text or "" for x in c.iter(f"{{{NS['m']}}}t"))
                else:
                    val = v.text if v is not None and v.text is not None else ""
                cells[col] = {"value": val, "style": c.get("s")}
            rows[rnum] = cells
        styles = ET.fromstring(z.read("xl/styles.xml"))
        fonts = styles.find("m:fonts", NS).findall("m:font", NS)
        xfs = styles.find("m:cellXfs", NS).findall("m:xf", NS)

        def is_red(style_idx: str | None) -> bool:
            if style_idx is None:
                return False
            try:
                font_id = int(xfs[int(style_idx)].get("fontId", "0"))
                color = fonts[font_id].find("m:color", NS)
                if color is None:
                    return False
                rgb = (color.get("rgb") or "").upper()
                # POI 的 Font.COLOR_RED 写出为 indexed=10（调色板标准红）
                return rgb.endswith("FF0000") or color.get("indexed") == "10"
            except (IndexError, ValueError):
                return False

        headers = []
        header_red = []
        for i in range(len(EXPECTED_HEADERS)):
            col = chr(ord("A") + i)
            cell = rows.get(2, {}).get(col)
            headers.append(cell["value"] if cell else "")
            header_red.append(is_red(cell["style"]) if cell else False)
        return {
            "sheet_names": [s[0] for s in sheets],
            "first_sheet": sheet_name,
            "instructions": rows.get(1, {}).get("A", {}).get("value", ""),
            "headers": headers,
            "header_red": header_red,
            "row_count": len(rows),
        }


def open_import_and_download(ctx):
    page = ctx.page
    evidence_dir = Path(ctx.vars.get("evidence_dir") or (Path(ctx.workspace_dir) / "browser" / "evidence" / "B-14919-template"))
    evidence_dir.mkdir(parents=True, exist_ok=True)

    import_btn = page.get_by_role("button", name="导入", exact=True).first
    import_btn.wait_for(state="visible", timeout=30000)
    page.wait_for_timeout(600)

    raw1 = evidence_dir / "01-entry-raw.png"
    page.screenshot(path=str(raw1), full_page=True)
    box = import_btn.bounding_box()
    _annotate(raw1, evidence_dir / "01-entry-annotated.png", [{
        "bbox": [box["x"], box["y"], box["x"] + box["width"], box["y"] + box["height"]],
        "label": "入口：仓储-重组工单列表-导入",
        "color": "#e02020",
    }])

    ctx.watch.click(import_btn)
    download_btn = page.get_by_role("button", name="下载模板", exact=True).first
    download_btn.wait_for(state="visible", timeout=30000)
    active_biz = page.locator(".import-biz-list .view-option.active", has_text="重组工单").first
    active_biz.wait_for(state="visible", timeout=30000)
    active_biz.scroll_into_view_if_needed()
    page.wait_for_timeout(600)

    raw2 = evidence_dir / "02-import-center-raw.png"
    page.screenshot(path=str(raw2), full_page=True)
    bbox_biz = active_biz.bounding_box()
    bbox_dl = download_btn.bounding_box()
    _annotate(raw2, evidence_dir / "02-import-center-annotated.png", [
        {
            "bbox": [bbox_biz["x"], bbox_biz["y"], bbox_biz["x"] + bbox_biz["width"], bbox_biz["y"] + bbox_biz["height"]],
            "label": "默认业务：重组工单（已选中）",
            "color": "#e02020",
        },
        {
            "bbox": [bbox_dl["x"], bbox_dl["y"], bbox_dl["x"] + bbox_dl["width"], bbox_dl["y"] + bbox_dl["height"]],
            "label": "点击下载模板",
            "color": "#d97706",
        },
    ])

    with page.expect_download(timeout=60000) as dl_info:
        ctx.watch.click(download_btn)
    download = dl_info.value
    suggested = download.suggested_filename
    xlsx_path = evidence_dir / "B-14919-live_template.xlsx"
    download.save_as(xlsx_path)

    parsed = _read_xlsx(xlsx_path)
    instructions_ok = parsed["instructions"] == EXPECTED_INSTRUCTIONS
    headers_ok = parsed["headers"] == EXPECTED_HEADERS
    required_flags = [h.startswith("*") for h in parsed["headers"]]
    red_ok = all(red == req for red, req in zip(parsed["header_red"], required_flags))
    required_count = sum(1 for h in parsed["headers"] if h.startswith("*"))
    check = {
        "url": page.url,
        "suggested_filename": suggested,
        "saved_xlsx": str(xlsx_path),
        "sheet_names": parsed["sheet_names"],
        "first_sheet": parsed["first_sheet"],
        "instructions": parsed["instructions"],
        "instructions_ok": instructions_ok,
        "headers": parsed["headers"],
        "headers_ok": headers_ok,
        "required_count": required_count,
        "expected_required_count": len(EXPECTED_REQUIRED),
        "required_stars_red_ok": red_ok,
        "header_red": parsed["header_red"],
    }
    (evidence_dir / "B-14919-template-check.json").write_text(
        json.dumps(check, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("B14919_CHECK", json.dumps(check, ensure_ascii=False))
    errors = []
    if parsed["first_sheet"] != "导入模板":
        errors.append(f"首工作表不是导入模板: {parsed['first_sheet']}")
    if not instructions_ok:
        errors.append(f"第1行说明不一致: {parsed['instructions']!r}")
    if not headers_ok:
        errors.append(f"第2行表头不一致: {parsed['headers']!r}")
    if required_count != 11:
        errors.append(f"必填星号数量不是11: {required_count}")
    if not red_ok:
        errors.append(f"必填列红色字体与星号不一致: {list(zip(parsed['headers'], parsed['header_red']))}")
    if errors:
        raise AssertionError("; ".join(errors))
    return {
        "check": check,
        "evidence_dir": str(evidence_dir),
    }


def _wrap_text(draw, text, font, max_width):
    lines = []
    for part in text.split("\n"):
        if not part:
            lines.append("")
            continue
        cur = ""
        for ch in part:
            if draw.textlength(cur + ch, font=font) <= max_width:
                cur += ch
            else:
                lines.append(cur)
                cur = ch
        if cur:
            lines.append(cur)
    return lines


def build_evidence(ctx):
    evidence_dir = Path(ctx.vars.get("evidence_dir") or (Path(ctx.workspace_dir) / "browser" / "evidence" / "B-14919-template"))
    check = json.loads((evidence_dir / "B-14919-template-check.json").read_text(encoding="utf-8"))

    W = 1900
    margin = 70
    inst_font = _font(20)
    head_font = _font(20, True)
    title_font = _font(34, True)
    sub_font = _font(18)
    cell_font_req = _font(14, True)
    cell_font_norm = _font(14)
    label_font = _font(18, True)

    inst_lines = check["instructions"].split("\n")
    probe = Image.new("RGB", (10, 10))
    pd = ImageDraw.Draw(probe)
    wrapped = []
    for idx, line in enumerate(inst_lines):
        chunks = _wrap_text(pd, f"{line}", inst_font, W - 2 * margin - 70)
        for j, c in enumerate(chunks):
            wrapped.append((c, idx == 0 and j == 0))
    inst_height = 80 + len(wrapped) * 34

    cols = len(check["headers"])
    table_w = W - 2 * margin
    col_w = table_w / cols
    header_h = 58
    data_h = 74

    H = 60 + 120 + inst_height + 100 + header_h + data_h + 190
    img = Image.new("RGB", (W, H), "#f4f6f9")
    dr = ImageDraw.Draw(img)

    y = 44
    dr.text((margin, y), "B-14919 测试环境下载模板核对（公共导入 · 业务编码 WMS_REORGANIZATION）", font=title_font, fill="#111827")
    y += 56
    dr.text((margin, y), "测试环境：http://192.168.66.12    路径：仓储 → 重组工单 → 导入 → 公共导入    下载文件：B-14919-live_template.xlsx", font=sub_font, fill="#4b5563")
    y += 54

    # 第 1 行说明
    inst_top = y
    dr.rounded_rectangle([margin, inst_top, W - margin, inst_top + inst_height], radius=10, fill="#fffbe8", outline="#d97706", width=3)
    tag = "第1行：填写说明（4条）"
    tw = int(dr.textlength(tag, font=label_font))
    dr.rounded_rectangle([margin, inst_top - 20, margin + tw + 24, inst_top + 12], radius=6, fill="#d97706")
    dr.text((margin + 12, inst_top - 17), tag, font=label_font, fill="white")
    ty = inst_top + 28
    start_idx = 0
    for text, _ in wrapped:
        color = "#111827"
        if "*" in text:
            # 高亮必填说明里的 *
            color = "#c00000"
        dr.text((margin + 30, ty), text, font=inst_font, fill=color)
        ty += 34
        start_idx += 1
    # 右侧标注 与产品附件一致
    ok1 = "与产品附件一致"
    ok1_w = int(dr.textlength(ok1, font=label_font))
    dr.rounded_rectangle([W - margin - ok1_w - 40, inst_top + inst_height - 50, W - margin - 16, inst_top + inst_height - 14], radius=6, fill="#15803d")
    dr.text((W - margin - ok1_w - 28, inst_top + inst_height - 47), ok1, font=label_font, fill="white")
    y = inst_top + inst_height + 74

    # 第 2 行表头
    table_top = y
    dr.rounded_rectangle([margin, table_top, W - margin, table_top + header_h + data_h], radius=8, fill="white", outline="#9ca3af", width=2)
    for i, header in enumerate(check["headers"]):
        x0 = margin + i * col_w
        x1 = x0 + col_w
        req = header.startswith("*")
        bg = "#fff1f1" if req else "#ffffff"
        dr.rectangle([x0, table_top, x1, table_top + header_h], fill=bg, outline="#9ca3af", width=1)
        font = cell_font_req if req else cell_font_norm
        color = "#c00000" if req else "#111827"
        tw = dr.textlength(header, font=font)
        dr.text((x0 + (col_w - tw) / 2, table_top + (header_h - 20) / 2), header, font=font, fill=color)
        # 数据行留空
        dr.rectangle([x0, table_top + header_h, x1, table_top + header_h + data_h], fill="#ffffff", outline="#d1d5db", width=1)
    # 标注行序号
    tag2 = "第2行：16列表头（11个必填列前置 * 且标红）"
    tw2 = int(dr.textlength(tag2, font=label_font))
    dr.rounded_rectangle([margin, table_top - 44, margin + tw2 + 24, table_top - 12], radius=6, fill="#e02020")
    dr.text((margin + 12, table_top - 41), tag2, font=label_font, fill="white")
    ok2 = "与产品附件一致"
    ok2_w = int(dr.textlength(ok2, font=label_font))
    dr.rounded_rectangle([W - margin - ok2_w - 40, table_top - 44, W - margin - 16, table_top - 12], radius=6, fill="#15803d")
    dr.text((W - margin - ok2_w - 28, table_top - 41), ok2, font=label_font, fill="white")
    y = table_top + header_h + data_h + 50

    # 底部核对结论
    conclusion = [
        f"说明行一致：{'通过' if check['instructions_ok'] else '失败'}（第1行 4 条填写说明与产品附件《库内重组数据导入_(1).xlsx》逐字一致）",
        f"表头一致：{'通过' if check['headers_ok'] else '失败'}（第2行 16 列文案与顺序完全一致）",
        f"必填星号：{'通过' if check['required_count'] == check['expected_required_count'] else '失败'}（{check['required_count']}/16 列为必填，均带 * 且红色字体；非必填列无 *）",
    ]
    for line in conclusion:
        dr.text((margin, y), line, font=sub_font, fill="#111827")
        y += 30

    out = evidence_dir / "03-template-content-annotated.png"
    img.save(out)
    print("B14919_EVIDENCE", str(out))
    return {"evidence_dir": str(evidence_dir)}
