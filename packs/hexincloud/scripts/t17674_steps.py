"""T-17674 物流方式归属 / 第三方快递账号 页面对话与断言。"""

from __future__ import annotations


def _remark_inputs(page):
    row = page.locator(".lm-form-row--remark")
    row.wait_for(state="visible", timeout=20000)
    fields = row.locator(".lm-field")
    if fields.count() < 2:
        raise AssertionError(f"备注行字段数量不足：{fields.count()}")
    return row, fields.nth(0).locator("input"), fields.nth(1).locator("input")


def check_remark_form(ctx):
    """编辑页：两个备注字段可见、maxlength=64、超长输入截断并出现提示，最后写入测试值。"""
    page = ctx.page
    row, aff, acct = _remark_inputs(page)

    text = row.inner_text()
    for label in ("物流方式归属", "第三方快递账号"):
        if label not in text:
            raise AssertionError(f"备注行缺少字段标签：{label}；实际：{text!r}")

    for name, el in (("物流方式归属", aff), ("第三方快递账号", acct)):
        ml = el.get_attribute("maxlength")
        if ml != "64":
            raise AssertionError(f"{name} maxlength 应为 64，实际 {ml}")

    for name, el in (("物流方式归属", aff), ("第三方快递账号", acct)):
        ctx.watch.click(el)
        el.fill("")
        el.press_sequentially("A" * 70)
        value = el.input_value()
        if len(value) != 64:
            raise AssertionError(f"{name} 连续输入 70 个字符后长度为 {len(value)}，应为 64")
        hint = page.locator(".lm-form-row--remark .wms-length-limit-hint", has_text="输入达到上限")
        hint.first.wait_for(state="visible", timeout=3000)

    ctx.watch.fill(aff, ctx.vars["affiliation"])
    ctx.watch.fill(acct, ctx.vars["account"])
    if aff.input_value() != ctx.vars["affiliation"] or acct.input_value() != ctx.vars["account"]:
        raise AssertionError("备注字段写入测试值失败")
    return {}


def check_detail(ctx):
    """详情页只读：两个备注字段显示测试值，且不可再编辑。"""
    page = ctx.page
    page.locator("[data-testid='logistics-type-edit-page']").wait_for(state="visible", timeout=20000)
    row = page.locator(".lm-form-row--remark")
    row.wait_for(state="visible", timeout=20000)
    text = row.inner_text()
    for label in ("物流方式归属", "第三方快递账号"):
        if label not in text:
            raise AssertionError(f"详情备注行缺少字段标签：{label}")
    for name, value in (("物流方式归属", ctx.vars["affiliation"]), ("第三方快递账号", ctx.vars["account"])):
        if value not in text:
            raise AssertionError(f"详情页{name}未回显：{value}；实际：{text!r}")
    inputs = row.locator("input")
    if inputs.count() != 0:
        raise AssertionError(f"详情页备注行仍渲染了 {inputs.count()} 个输入框")
    return {}


def check_list_row(ctx):
    """列表断言目标行同时展示两个备注值。"""
    page = ctx.page
    table = page.locator(".logistics-type-table")
    table.wait_for(state="visible", timeout=20000)
    row = table.locator("tbody tr", has_text=ctx.vars["affiliation"]).first
    row.wait_for(state="visible", timeout=20000)
    text = row.inner_text()
    if ctx.vars["account"] not in text:
        raise AssertionError(f"列表行未展示第三方快递账号：{ctx.vars['account']}；实际：{text!r}")
    return {}


def check_header_cells(ctx):
    """新列是否真实渲染在表头（列名 + 有单元格）。"""
    page = ctx.page
    table = page.locator(".logistics-type-table")
    table.wait_for(state="visible", timeout=20000)
    headers = table.locator("thead th").all_inner_texts()
    for title in ("物流方式归属", "第三方快递账号"):
        if title not in headers:
            raise AssertionError(f"表头缺少列：{title}；实际表头：{headers}")
    first_row = table.locator("tbody tr").first
    first_row.wait_for(state="visible", timeout=20000)
    header_count = table.locator("thead th").count()
    cell_count = first_row.locator("td").count()
    if header_count != cell_count:
        raise AssertionError(f"表头 {header_count} 列与行单元格 {cell_count} 不一致")
    return {}


def capture_export_download(ctx):
    """点导出结果里的下载按钮，记录 Playwright 实际落盘路径/文件名，并读取 xlsx 表头。"""
    import json
    import re
    import zipfile
    import xml.etree.ElementTree as ET
    from pathlib import Path

    page = ctx.page
    dialog = page.locator(".user-task-progress-dialog")
    dialog.wait_for(state="visible", timeout=30000)
    button = dialog.locator("button", has_text=re.compile("下载文件|重新下载")).first
    button.wait_for(state="visible", timeout=180000)
    with page.expect_download(timeout=60000) as info:
        button.click()
    download = info.value
    path = Path(download.path())
    result = {
        "suggested_filename": download.suggested_filename,
        "saved_path": str(path),
        "saved_name": path.name,
        "size": path.stat().st_size,
    }
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
        sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        rows = []
        for row in sheet.findall(".//m:sheetData/m:row", ns)[:2]:
            values = []
            for cell in row.findall("m:c", ns):
                raw = cell.find("m:v", ns)
                inline = cell.find("m:is", ns)
                if cell.get("t") == "s" and raw is not None:
                    values.append(shared[int(raw.text)])
                elif cell.get("t") == "inlineStr" and inline is not None:
                    values.append("".join(t.text or "" for t in inline.iter(f"{{{ns['m']}}}t")))
                else:
                    values.append(raw.text if raw is not None else "")
            rows.append(values)
        result["rows"] = rows
    out = Path(ctx.workspace_dir) / "browser" / "probes" / "t17674-download.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return {}


def dump_styles(ctx):
    """调试：对比备注行与标准行的布局、输入控件样式。"""
    page = ctx.page
    js = """el => {
        const cs = getComputedStyle(el);
        const r = el.getBoundingClientRect();
        return {
            w: Math.round(r.width), h: Math.round(r.height),
            mb: cs.marginBottom, gap: cs.gap, grid: cs.gridTemplateColumns,
            bg: cs.backgroundColor, radius: cs.borderRadius,
            shadow: cs.boxShadow, border: cs.border,
            fs: cs.fontSize, pad: cs.padding
        };
    }"""
    tree_js = """el => {
        const out = [];
        const walk = (n, d) => {
            if (!n || d > 3 || out.length > 14) return;
            const cs = getComputedStyle(n);
            const r = n.getBoundingClientRect();
            out.push({tag: n.tagName, cls: String(n.className).slice(0, 80),
                      w: Math.round(r.width), h: Math.round(r.height),
                      radius: cs.borderRadius, shadow: cs.boxShadow,
                      bg: cs.backgroundColor});
            for (const c of n.children) walk(c, d + 1);
        };
        walk(el, 0);
        return out;
    }"""

    def show(name, loc):
        print(f"[style] {name}: {loc.evaluate(js)}")

    def tree(name, loc):
        print(f"[tree] {name}: {loc.evaluate(tree_js)}")

    remark = page.locator(".lm-form-row--remark")
    show("remark_row", remark)
    fields = remark.locator(".lm-field")
    for i in range(fields.count()):
        show(f"remark_field{i}", fields.nth(i))
    for i in range(remark.locator(".el-input__wrapper").count()):
        show(f"remark_input_wrapper{i}", remark.locator(".el-input__wrapper").nth(i))

    std_row = page.locator(".lm-form-row", has=page.locator(".filter-label", has_text="服务商名称")).first
    show("std_row", std_row)
    std_fields = std_row.locator(".lm-field")
    for i in range(min(3, std_fields.count())):
        show(f"std_field{i}", std_fields.nth(i))
    tree("std_field0_control", std_fields.nth(0))
    tree("remark_field0_control", fields.nth(0))
    return {}


def dump_row0(ctx):
    """调试：物流方式/物流分组所在行的字段、combo 分段与标签位置。"""
    from pathlib import Path

    page = ctx.page
    row = page.locator(".logistics-type-form .lm-form-row").first
    print("[row0 html]", row.evaluate("el => el.outerHTML.slice(0, 1600)"))
    data = row.evaluate("""el => {
        const rect = n => { const r = n.getBoundingClientRect(); return {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height)}; };
        const out = {};
        out.row = rect(el);
        out.fields = [...el.querySelectorAll(':scope > .lm-field')].map(f => ({
            cls: f.className,
            rect: rect(f),
            label: f.querySelector('.filter-label') ? {text: f.querySelector('.filter-label').innerText.trim(), rect: rect(f.querySelector('.filter-label'))} : null,
            combo: f.querySelector('.lm-combo') ? {
                rect: rect(f.querySelector('.lm-combo')),
                cs: (({border, borderRadius, height, boxShadow, background}) => ({border, borderRadius, height, boxShadow, background}))(getComputedStyle(f.querySelector('.lm-combo'))),
                source: f.querySelector('.lm-combo-source') ? {text: f.querySelector('.lm-combo-source').innerText.trim(), rect: rect(f.querySelector('.lm-combo-source'))} : null,
                name: f.querySelector('.lm-combo-name') ? rect(f.querySelector('.lm-combo-name')) : null,
            } : null,
            control: f.querySelector('.logistics-type-search-select-box') ? rect(f.querySelector('.logistics-type-search-select-box')) : null,
        }));
        return out;
    }""")
    print("[row0]", data)
    row.screenshot(path=str(Path(ctx.workspace_dir) / "browser" / "probes" / "t17674-row0.png"))
    return {}


def scan_form_layout(ctx):
    """扫描整张表单：逐行输出每个字段的标签、位置、宽度与控件位置/宽度，找对不齐的字段。"""
    page = ctx.page
    data = page.evaluate("""() => {
        const out = [];
        document.querySelectorAll('.logistics-type-form .lm-form-row').forEach((row, ri) => {
            const rr = row.getBoundingClientRect();
            const fields = [];
            row.querySelectorAll(':scope > .lm-field').forEach(f => {
                const fr = f.getBoundingClientRect();
                const label = f.querySelector('.filter-label');
                const ctrl = f.querySelector('.el-input__wrapper, .el-select__wrapper, .logistics-type-search-select-box, .el-textarea, .lm-length-limit > *, .lm-radio-row, .lm-chips, .lm-combo');
                const cr = ctrl ? ctrl.getBoundingClientRect() : null;
                fields.push({
                    label: label ? label.innerText.trim() : '',
                    lx: label ? Math.round(label.getBoundingClientRect().x) : null,
                    x: Math.round(fr.x), w: Math.round(fr.width), h: Math.round(fr.height),
                    ctrl: ctrl ? ctrl.className.split(' ')[0] : '',
                    cx: cr ? Math.round(cr.x) : null,
                    cw: cr ? Math.round(cr.width) : null,
                    cr: cr ? Math.round(cr.right) : null,
                    ch: cr ? Math.round(cr.height) : null,
                    span2: f.classList.contains('lm-field--span2')
                });
            });
            out.push({row: ri, cls: row.className, y: Math.round(rr.y), w: Math.round(rr.width), mb: getComputedStyle(row).marginBottom, fields});
        });
        return out;
    }""")
    for row in data:
        print(f"[row {row['row']}] cls={row['cls']!r} y={row['y']} mb={row['mb']} w={row['w']}")
        for f in row['fields']:
            print(f"    {f['label']!r:24} lx={f['lx']:4} x={f['x']:4} w={f['w']:4} h={f['h']:3} | ctrl={f['ctrl']:<30} cx={f['cx']} cw={f['cw']} right={f['cr']} ch={f['ch']} span2={f['span2']}")
    return {}


def scan_all_rows(ctx):
    """滚动整页并扫描所有卡片里的 lm-form-row，按卡片标题分组输出控件位置。"""
    page = ctx.page
    page.evaluate("""async () => {
        const box = document.querySelector('.logistics-type-page-body .page-scroll');
        if (!box) return;
        const step = box.clientHeight - 80;
        for (let y = 0; y <= box.scrollHeight; y += step) {
            box.scrollTop = y;
            await new Promise(r => setTimeout(r, 120));
        }
        box.scrollTop = 0;
        await new Promise(r => setTimeout(r, 200));
    }""")
    page.wait_for_timeout(500)
    data = page.evaluate("""() => {
        const out = [];
        document.querySelectorAll('.logistics-type-page-body .lm-form-row').forEach((row, ri) => {
            const card = row.closest('.detail-card');
            const title = card ? (card.querySelector('.detail-card-title')?.innerText.trim() || '') : '';
            const rr = row.getBoundingClientRect();
            const fields = [];
            row.querySelectorAll(':scope > .lm-field').forEach(f => {
                const label = f.querySelector('.filter-label');
                const ctrl = f.querySelector('.el-input__wrapper, .el-select__wrapper, .logistics-type-search-select-box, .el-textarea, .lm-length-limit > *, .lm-chips, .lm-combo');
                const cr = ctrl ? ctrl.getBoundingClientRect() : null;
                fields.push({
                    label: label ? label.innerText.trim() : '',
                    w: Math.round(f.getBoundingClientRect().width),
                    cls: ctrl ? ctrl.className.split(' ').slice(0,2).join(' ') : '',
                    cx: cr ? Math.round(cr.x) : null, cw: cr ? Math.round(cr.width) : null,
                    ch: cr ? Math.round(cr.height) : null,
                    radius: ctrl ? getComputedStyle(ctrl).borderRadius : ''
                });
            });
            out.push({ri, title, y: Math.round(rr.y), cls: row.className, fields});
        });
        return out;
    }""")
    cur = None
    for row in data:
        if row['title'] != cur:
            cur = row['title']
            print(f"== {cur or '(无标题)'}")
        print(f"  [row {row['ri']}] {row['cls']!r}")
        for f in row['fields']:
            print(f"      {f['label']!r:22} fw={f['w']:4} ctrl={f['cls']:<40} cx={f['cx']} cw={f['cw']} ch={f['ch']} r={f['radius']}")
    from pathlib import Path
    out = Path(ctx.workspace_dir) / "browser" / "probes" / "t17674-form-after-build.png"
    page.screenshot(path=str(out))
    print(f"[shot] {out}")
    return {}


def preview_layout_fix(ctx):
    """运行时模拟本次样式修改，截图并输出备注行各字段宽度。"""
    from pathlib import Path

    page = ctx.page
    page.evaluate("""() => {
        const field = document.querySelector('.lm-form-row--remark .lm-field');
        if (field) field.classList.remove('lm-field--span2');
        document.querySelectorAll('.lm-form-row--2').forEach(row => {
            if (row.innerText.includes('物流属性')) row.classList.remove('lm-form-row--2');
        });
        const style = document.createElement('style');
        style.textContent = `
.erp-standard-page .lm-form-row--remark { margin-bottom: 14px; }
.erp-standard-page .logistics-type-form .el-input.filter-control,
.erp-standard-page .logistics-type-form .el-select.filter-control { padding: 0; }
.erp-standard-page .logistics-type-form .lm-field .el-input__wrapper,
.erp-standard-page .logistics-type-form .lm-field .el-select__wrapper {
  min-height: 32px; padding-left: 8px; border-radius: 4px;
  box-shadow: 0 0 0 1px #dcdfe6 inset;
}`;
        document.head.appendChild(style);
    }""")
    page.wait_for_timeout(300)
    remark = page.locator(".lm-form-row--remark")
    fields = remark.locator(".lm-field")
    widths = [round(fields.nth(i).bounding_box()["width"]) for i in range(fields.count())]
    mb = remark.evaluate("el => getComputedStyle(el).marginBottom")
    print(f"[preview] remark widths={widths} margin-bottom={mb}")
    out = Path(ctx.workspace_dir) / "browser" / "probes" / "t17674-remark-fix-preview.png"
    page.screenshot(path=str(out))
    print(f"[preview] screenshot={out}")
    return {}
