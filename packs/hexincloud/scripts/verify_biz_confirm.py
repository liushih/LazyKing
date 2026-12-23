"""业务确认复放的现场采集：抓 toast、弹窗状态、截图，落到 data_home 便于外部读取。"""

from __future__ import annotations

import json
import time
from pathlib import Path


def _log(ctx, message, *args):
    logger = getattr(ctx, "logger", None)
    if logger is not None:
        logger.info(message, *args)


def open_qc_detail(ctx):
    """用列表页「质检单号」过滤拿到 id，然后同页打开详情（详情按钮会开新页签，这里直接 goto）。"""
    page = ctx.page
    base = str(ctx.vars.get("BASE_URL") or "").rstrip("/")
    qc_no = str(ctx.vars.get("qc_no") or "").strip()
    if not base or not qc_no:
        raise RuntimeError("缺少 BASE_URL 或 qc_no")

    field = page.locator('[data-query-field-key="qcOrderNo"] input.filter-control').first
    field.wait_for(state="visible", timeout=20000)

    data = page.evaluate(
        """async (args) => {
            const [qc, clientId] = args;
            const token = localStorage.getItem('Admin-Token') || '';
            const url = `/dev-api/oms/packageQc/list?qcOrderNo=${encodeURIComponent(qc)}`
                + '&pageNum=1&pageSize=20';
            const resp = await fetch(url, {
                headers: {
                    clientid: clientId,
                    'content-language': 'zh_CN',
                    ...(token ? {Authorization: 'Bearer ' + token} : {}),
                },
            });
            return await resp.json();
        }""",
        [qc_no, str(ctx.vars.get("HEXIN_CLIENT_ID") or "e5cd7e4891bf95d1d19206ce24a7b32e")],
    )
    rows = data.get("rows") or []
    row = next((r for r in rows if str(r.get("qcOrderNo")) == qc_no), None)
    if row is None:
        raise RuntimeError(
            f"test 环境按 {qc_no} 查不到质检单（rows={len(rows)}, code={data.get('code')}, "
            f"msg={data.get('msg')}, total={data.get('total')}）"
        )

    _log(ctx,
        "qc row: id=%s status=%s bizConfirm=%s", row.get("id"), row.get("status"), row.get("bizConfirm")
    )
    out_dir = Path(getattr(ctx, "data_home", "") or ".") / "verify"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "qc_row.json").write_text(
        json.dumps(row, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    page.goto(f"{base}/purchase/packageQcChild/detail?id={row.get('id')}&qcOrderNo={qc_no}")
    return {"qc_id": str(row.get("id")), "qc_status": row.get("status")}


LABELS = {
    "ship_none": "全部不发",
    "ship_qualified": "只发合格品",
    "ship_all": "全部发货",
}


def choose_mode(ctx):
    """按 ASCII 变量值在下拉里点对应的中文选项，避免命令行传中文。"""
    mode = (ctx.vars.get("mode") or "").strip()
    label = LABELS.get(mode)
    if not label:
        raise RuntimeError(f"未知确认方式: {mode!r}，可选 {sorted(LABELS)}")
    page = ctx.page
    page.wait_for_selector(".el-select-dropdown__item:visible", timeout=10000)
    options = page.locator(".el-select-dropdown__item:visible")
    texts = []
    for i in range(options.count()):
        option = options.nth(i)
        try:
            text = option.inner_text().strip()
        except Exception:
            continue
        texts.append(text)
        if text == label:
            ctx.watch.click(option)
            _log(ctx, "选择确认方式: %s", label)
            return {"mode_label": label}
    raise RuntimeError(f"下拉里没有 {label}，实际选项: {texts}")


def capture_toast(ctx):
    page = ctx.page
    try:
        page.wait_for_selector(".el-message", timeout=20000, state="visible")
    except Exception:
        pass

    toasts = []
    for loc in page.locator(".el-message").all():
        try:
            if loc.is_visible():
                text = loc.inner_text().strip()
                if text and text not in toasts:
                    toasts.append(text)
        except Exception:
            continue

    dialog_visible = False
    dialog_text = ""
    try:
        dialog = page.locator("section.standard-modal:visible").first
        dialog_visible = dialog.is_visible()
        if dialog_visible:
            dialog_text = dialog.inner_text()[:2000]
    except Exception:
        pass

    result = {
        "url": page.url,
        "toasts": toasts,
        "dialog_visible": dialog_visible,
        "dialog_text": dialog_text,
        "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    out_dir = Path(ctx.workspace_dir) / "verify"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "biz_confirm_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    try:
        page.screenshot(path=str(out_dir / "biz_confirm_after_submit.png"), full_page=True)
    except Exception:
        pass

    _log(ctx, "biz-confirm result: %s", json.dumps(result, ensure_ascii=False))
    return {"toasts": toasts}

def scan_biz_confirm_rows(ctx):
    """按状态 pkg_biz_confirm 拉列表，落盘候选单，供挑选复放。"""
    page = ctx.page
    data = page.evaluate(
        """async (clientId) => {
            const token = localStorage.getItem('Admin-Token') || '';
            const url = '/dev-api/oms/packageQc/list?statuses=pkg_biz_confirm&pageNum=1&pageSize=100';
            const resp = await fetch(url, {
                headers: {
                    clientid: clientId,
                    'content-language': 'zh_CN',
                    ...(token ? {Authorization: 'Bearer ' + token} : {}),
                },
            });
            return await resp.json();
        }""",
        str(ctx.vars.get("HEXIN_CLIENT_ID") or "e5cd7e4891bf95d1d19206ce24a7b32e"),
    )
    rows = data.get("rows") or []
    slim = [
        {k: r.get(k) for k in ("id", "qcOrderNo", "status", "bizConfirm", "outboundType",
                               "outboundNo", "orderQty", "reviewDefectiveQty", "warehouseId",
                               "relatedDefectConfirmNo", "createTime")}
        for r in rows
    ]
    out_dir = Path(getattr(ctx, "data_home", "") or ".") / "verify"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "biz_confirm_rows.json").write_text(
        json.dumps(slim, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    _log(ctx, "biz confirm rows: %s", len(slim))
    return {"biz_rows": len(slim)}
