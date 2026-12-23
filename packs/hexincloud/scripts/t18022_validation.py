"""T-18022 浏览器实操：弹窗结构、表单校验、附件校验与重置。"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
import t18022_explore as ex  # noqa: E402
import t18022_actions as ac  # noqa: E402

import sys as _sys
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))
from _project_paths import workspace_dir

OUT_DIR = workspace_dir() / "browser" / "probes" / "t18022"
DIALOG = '[data-testid="batch-inner-processing-dialog"]'
ATT_DIR = OUT_DIR / "attachments"


def _write(name: str, data) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _open(ctx) -> None:
    ex.search_order(ctx)
    ex.select_rows(ctx)
    ex.open_batch_menu(ctx)
    ex.click_batch_inner(ctx)
    ctx.page.locator(DIALOG).wait_for(state="visible", timeout=20000)


def _errors(page) -> list[str]:
    return [t.strip() for t in page.locator(f"{DIALOG} .modal-field-error:visible").all_inner_texts() if t.strip()]


def _click_submit(page) -> None:
    page.locator(f'{DIALOG} [data-testid="batch-submit-audit"]').click()
    page.wait_for_timeout(600)


def _pane(dlg, title: str):
    return dlg.locator(".erp-modal-split__pane").filter(has_text=title).first


def _set_qc(page, pane, option: str) -> None:
    pane.locator(".qc-switch").first.click()
    page.wait_for_timeout(300)
    page.locator(".el-select-dropdown:visible .el-select-dropdown__item").filter(
        has_text=re.compile(f"^{re.escape(option)}$")
    ).first.click()
    page.wait_for_timeout(400)


def structure_and_required(ctx) -> None:
    page = ctx.page
    dlg = page.locator(DIALOG)
    text = dlg.inner_text()
    labels = dlg.locator(".filter-label-text").all_inner_texts()
    method_input = ac._field(dlg, "加工方式").locator("input").first
    data = {
        "labels": labels,
        "text_head": text[:1200],
        "method_value": method_input.input_value(),
        "method_readonly": method_input.get_attribute("readonly") is not None,
        "has_factory_word": "工厂" in text,
        "has_outsource_word": "委外" in text,
        "has_draft_word": "草稿" in text,
        "buttons": dlg.locator("button").all_inner_texts(),
        "create_request_count": 0,
    }
    create_reqs = []
    page.on("request", lambda r: create_reqs.append(r.url) if r.method == "POST" and "/oms/order/processingPlan" in r.url and "batchLog" not in r.url else None)

    _click_submit(page)
    data["errors_empty_submit"] = _errors(page)

    ac._pick_select(page, dlg, "客户品牌", "是")
    page.wait_for_timeout(300)
    brand_input = ac._field(dlg, "品牌文字").locator("input").first
    remark_input = ac._field(dlg, "加工备注").locator("input").first
    data["brand_maxlength"] = brand_input.get_attribute("maxlength")
    data["remark_maxlength"] = remark_input.get_attribute("maxlength")
    _click_submit(page)
    data["errors_brand_empty"] = _errors(page)
    ac._pick_select(page, dlg, "客户品牌", "否")
    page.wait_for_timeout(300)
    data["brand_visible_after_no"] = ac._field(dlg, "品牌文字").count() > 0
    data["create_request_count"] = len(create_reqs)
    _write("validation_structure.json", data)

    errs = " ".join(data["errors_empty_submit"])
    assert "请选择仓库" in errs and "请选择加工类型" in errs, f"必填校验不符: {data['errors_empty_submit']}"
    assert "请填写客户品牌文字" in " ".join(data["errors_brand_empty"]), f"品牌必填不符: {data['errors_brand_empty']}"
    assert data["method_readonly"] and data["method_value"] == "库内加工", "加工方式不是只读库内加工"
    assert not data["has_factory_word"] and not data["has_outsource_word"] and not data["has_draft_word"], "弹窗出现工厂/委外/草稿"
    assert data["create_request_count"] == 0, "校验未通过仍发起了创建请求"


def qc_and_attachment(ctx) -> None:
    page = ctx.page
    dlg = page.locator(DIALOG)
    before = _pane(dlg, "加工前质检")
    after = _pane(dlg, "加工后质检")
    data = {}
    _set_qc(page, before, "需要")
    data["before_default_text"] = before.inner_text()
    ac._pick_select(page, before, "质检方式", "抽检")
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    rate_input = ac._field(before, "抽检比例").locator("input").first
    remark = ac._field(before, "质检备注").locator("input").first
    data["qc_remark_maxlength"] = remark.get_attribute("maxlength")
    for val in ("0", "101", "1.5", "100", "1"):
        rate_input.fill(val)
        _click_submit(page)
        errs = _errors(page)
        data[f"errors_rate_{val}"] = [e for e in errs if "抽检比例" in e]
    # 后检：默认全检 + 类型
    _set_qc(page, after, "需要")
    data["after_default_text"] = after.inner_text()
    ac._pick_select(page, after, "质检类型", "LOGO质检")
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    data["after_selected_type_text"] = after.inner_text()
    _set_qc(page, after, "不需要")
    data["after_after_no"] = after.inner_text()

    # 附件校验
    ATT_DIR.mkdir(parents=True, exist_ok=True)
    txt = ATT_DIR / "T18022-invalid.txt"
    txt.write_text("not allowed", encoding="utf-8")
    inp = dlg.locator('input[type="file"]').first
    msgs = []
    inp.set_input_files(str(txt))
    page.wait_for_timeout(800)
    msgs += page.locator(".el-message").all_inner_texts()
    inp.set_input_files(str(ATT_DIR / "T18022-big.pdf"))
    page.wait_for_timeout(800)
    msgs += page.locator(".el-message").all_inner_texts()
    data["attachment_messages"] = msgs
    # 上传 10 个合法 png，验证上限与按钮禁用
    png = ATT_DIR / "T18022-attach.png"
    for i in range(10):
        inp.set_input_files(str(png))
        page.wait_for_timeout(900)
    text10 = dlg.inner_text()
    data["attachment_10_text_tail"] = text10[text10.find("加工附件"):][:500]
    upload_btn = dlg.locator("button", has_text="上传附件").first
    data["upload_btn_disabled_at_10"] = upload_btn.is_disabled()
    inp.set_input_files(str(png))
    page.wait_for_timeout(800)
    data["messages_at_11"] = page.locator(".el-message").all_inner_texts()
    # 删除 1 个，计数降为 9
    dlg.locator(".plan-file button", has_text="删除").first.click()
    page.wait_for_timeout(500)
    tail = dlg.inner_text()
    data["attachment_after_delete"] = tail[tail.find("加工附件"):][:250]
    _write("validation_qc_attachment.json", data)

    errs0 = data["errors_rate_0"]
    errs101 = data["errors_rate_101"]
    assert "抽检比例必须是1到100的整数" in " ".join(errs0), f"0 未拦截: {errs0}"
    assert "抽检比例必须是1到100的整数" in " ".join(errs101), f"101 未拦截: {errs101}"
    assert not data["errors_rate_100"] and not data["errors_rate_1"], f"合法比例被拦截: {data}"
    assert data["qc_remark_maxlength"] == "150", f"质检备注 maxlength 非 150: {data['qc_remark_maxlength']}"
    assert "附件只支持图片、PDF、Excel" in " ".join(msgs), f"非法类型未拦截: {msgs}"
    assert "单个附件不能超过20MB" in " ".join(msgs), f"超大小未拦截: {msgs}"
    assert "10/10" in text10, "附件未达到 10/10"
    assert data["upload_btn_disabled_at_10"] is True, "10 个附件时上传按钮未禁用"
    assert "9/10" in data["attachment_after_delete"], "删除附件后计数未变为 9/10"


def close_and_reopen(ctx) -> None:
    page = ctx.page
    dlg = page.locator(DIALOG)
    dlg.locator("button", has_text="取消").first.click()
    page.wait_for_timeout(800)
    closed = page.locator(DIALOG).count()
    # 选择仍在，直接重新打开
    btn = page.locator(".toolbar-batch-dropdown .toolbar-action-btn, .toolbar-batch-dropdown button").first
    btn.click()
    page.wait_for_timeout(400)
    page.locator('[data-testid="batch-create-inner"]:visible').first.click()
    page.locator(DIALOG).wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(1000)
    text = page.locator(DIALOG).inner_text()
    warehouse_text = ac._field(page.locator(DIALOG), "仓库").inner_text()
    data = {
        "closed_after_cancel": closed == 0,
        "warehouse_text": warehouse_text,
        "tail": text[text.find("质检要求"):][:300],
        "attachment_section": text[text.find("加工附件"):text.find("加工附件") + 80],
        "brand_section": text[text.find("客户品牌"):text.find("客户品牌") + 40],
    }
    _write("validation_reopen.json", data)
    assert closed == 0, "取消未关闭弹窗"
    assert "请选择仓库" in warehouse_text, f"重开后仓库未重置: {warehouse_text}"
    assert "0/10" in data["attachment_section"], f"重开后附件未重置: {data['attachment_section']}"


def run(ctx) -> None:
    scenario = str(ctx.vars.get("scenario") or "")
    if scenario == "structure":
        _open(ctx)
        structure_and_required(ctx)
        qc_and_attachment(ctx)
        close_and_reopen(ctx)
    else:
        raise AssertionError(f"未知 scenario: {scenario}")
