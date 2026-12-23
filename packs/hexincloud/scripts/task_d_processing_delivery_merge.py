"""T4 加工出库提货单合并提货验收（task-d）。

覆盖真实作业链路：
  造两张同物流商/同仓库/同主体的待出库加工出库单（各自已生成提货单）
  → 提货单列表勾选、合并预览 → 合并为一张（保留 id 最小主单）
  → 未传附件时转已发货被拦截（页面门禁 + 接口拒绝）
  → 上传附件 → 转已发货成功
  → 校验提货单 SHIPPED、两张出库单进入 SEND、1:N 关系与附件落库。

页面函数与 processing_delivery_merge.py 同思路，额外加了合并预览接口断言、
附件门禁断言与数据库断言，避免只验证 UI 表现。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from probe_step import fetch_all  # noqa: E402


# ---------------------------------------------------------------- 造数落库


def save_out_a(ctx):
    """第一张加工出库单已转待出库并自动生成提货单：记录单号并落库断言。"""
    info = _remember_out(ctx, "out_no_a")
    return info


def save_out_b(ctx):
    """第二张加工出库单：同上。"""
    return _remember_out(ctx, "out_no_b")


def _remember_out(ctx, key: str) -> dict:
    out_no = str(ctx.vars["out_no"]).strip()
    rows = fetch_all(
        "hexin_wms",
        "select o.id, o.out_no, o.out_status, o.carrier_name, o.warehouse_id, o.company_id, "
        "       e.delivery_no, d.id, d.delivery_status "
        "from wms_order_out o "
        "join wms_processing_outbound_ext e on e.out_id=o.id and e.del_flag='0' "
        "left join wms_delivery_order d on d.delivery_no=e.delivery_no and d.del_flag='0' "
        "where o.del_flag='0' and o.out_no=%s",
        (out_no,),
    )
    if not rows:
        raise RuntimeError(f"{out_no} 查不到加工出库扩展记录")
    out_id, _no, out_status, carrier, warehouse_id, company_id, delivery_no, delivery_id, delivery_status = rows[0]
    if str(out_status).strip() != "WAIT_SEND":
        raise RuntimeError(f"{out_no} 未进入待出库，实际 {out_status}")
    if not delivery_no:
        raise RuntimeError(f"{out_no} 转待出库后没有生成提货单")
    if str(delivery_status).strip() != "WAIT_UPLOAD":
        raise RuntimeError(f"{out_no} 的提货单不是待上传，实际 {delivery_status}")
    return {
        key: out_no,
        f"out_id_{key[-1]}": str(out_id),
        f"delivery_no_{key[-1]}": str(delivery_no),
        f"delivery_id_{key[-1]}": str(delivery_id),
        f"out_status_{key[-1]}": str(out_status),
        f"carrier_{key[-1]}": "" if carrier is None else str(carrier),
        f"warehouse_{key[-1]}": str(warehouse_id),
        f"company_{key[-1]}": str(company_id),
    }


# ---------------------------------------------------------------- 提货单页面


def open_delivery_page(ctx):
    page = ctx.page
    _wait_idle(page)
    page.get_by_role("button", name="仓储").click()
    item = page.get_by_text("提货单管理", exact=True)
    item.wait_for(state="visible", timeout=10000)
    item.click()
    page.get_by_role("button", name="合并提货").wait_for(state="visible", timeout=20000)
    _wait_idle(page)


def select_pair(ctx):
    """勾选合并前需要两张单同时被选中。"""
    page = ctx.page
    _check_row(page, ctx.vars["out_no_a"])
    _check_row(page, ctx.vars["out_no_b"])
    checked = page.locator("table.delivery-order-table tbody tr input.standard-checkbox:checked").count()
    if checked < 2:
        raise RuntimeError(f"勾选后选中行数不足 2：{checked}")
    return {"selected": str(checked)}


def open_merge_preview(ctx):
    """点合并提货，等预览弹窗，并用预览接口核对两张单与主单。"""
    page = ctx.page
    _toolbar_enabled(page, "合并提货")
    with page.expect_response(
        lambda response: "/wms/deliveryOrder/processMerge/preview" in response.url,
        timeout=30000,
    ) as response_info:
        page.get_by_role("button", name="合并提货", exact=True).click()
    preview = response_info.value.json()
    if response_info.value.status != 200 or int(preview.get("code", -1)) != 200:
        raise RuntimeError(f"合并预览接口失败：{response_info.value.status} {str(preview)[:400]}")
    data = preview.get("data") or {}
    items = data.get("items") or []
    if len(items) != 2:
        raise RuntimeError(f"合并预览应含两张提货单，实际 {len(items)}：{json.dumps(data, ensure_ascii=False)[:500]}")
    expect_ids = {str(ctx.vars["delivery_id_a"]), str(ctx.vars["delivery_id_b"])}
    got_ids = {str(item.get("deliveryOrderId")) for item in items}
    if got_ids != expect_ids:
        raise RuntimeError(f"合并预览提货单 id 不一致：期望 {expect_ids}，实际 {got_ids}")
    expect_nos = {str(ctx.vars["delivery_no_a"]), str(ctx.vars["delivery_no_b"])}
    got_nos = {str(item.get("deliveryNo")) for item in items}
    if got_nos != expect_nos:
        raise RuntimeError(f"合并预览提货单号不一致：期望 {expect_nos}，实际 {got_nos}")
    if data.get("totalDocumentQty") is None or data.get("totalWeight") is None:
        raise RuntimeError(f"合并预览缺少合计件数/重量：{json.dumps(data, ensure_ascii=False)[:500]}")
    if str(data.get("warehouseId")) != str(ctx.vars["warehouse_a"]):
        raise RuntimeError(f"合并预览仓库不一致：{data.get('warehouseId')} != {ctx.vars['warehouse_a']}")
    if str(data.get("shippingCompanyId")) != str(ctx.vars["company_a"]):
        raise RuntimeError(f"合并预览主体不一致：{data.get('shippingCompanyId')} != {ctx.vars['company_a']}")

    dialog = page.locator(".el-dialog", has_text="合并提货预览")
    dialog.wait_for(state="visible", timeout=20000)
    text = dialog.inner_text()
    for out_no in (ctx.vars["out_no_a"], ctx.vars["out_no_b"]):
        if out_no not in text:
            raise RuntimeError(f"合并预览缺少出库单号 {out_no}：{text[:500]}")
    for label in ("物流商", "仓库", "发货主体", "合计件数", "合计重量", "确认合并"):
        if label not in text:
            raise RuntimeError(f"合并预览缺少「{label}」：{text[:600]}")

    min_id = min(int(ctx.vars["delivery_id_a"]), int(ctx.vars["delivery_id_b"]))
    survivor_item = next((item for item in items if int(item["deliveryOrderId"]) == min_id), None)
    if survivor_item is None:
        raise RuntimeError(f"预览里找不到主键最小的提货单 {min_id}")
    ctx.vars["expected_survivor_no"] = str(survivor_item["deliveryNo"])
    ctx.vars["expect_survivor_id"] = str(min_id)
    ctx.vars["preview_total_qty"] = str(data.get("totalDocumentQty"))
    ctx.vars["preview_total_weight"] = str(data.get("totalWeight"))
    _save_snapshot(ctx, "preview", {"api": data, "dialog_text": text})
    return {
        "preview_items": str(len(items)),
        "expected_survivor_no": str(survivor_item["deliveryNo"]),
    }


def confirm_merge(ctx):
    """确认合并，校验接口返回的幸存单号是主键最小的那张。"""
    page = ctx.page
    dialog = page.locator(".el-dialog", has_text="合并提货预览")
    with page.expect_response(
        lambda response: "/wms/deliveryOrder/processMerge" in response.url
        and "/preview" not in response.url
        and response.request.method == "POST",
        timeout=30000,
    ) as response_info:
        dialog.get_by_role("button", name="确认合并", exact=True).click()
    response = response_info.value
    body = response.json()
    if response.status != 200 or int(body.get("code", -1)) != 200:
        raise RuntimeError(f"合并接口失败：{response.status} {str(body)[:500]}")
    # 注意：后端 R.ok(String) 会命中 ok(String msg) 重载，单号落在 msg 而不是 data，
    # 前端 readApiData 取不到单号会退化成「合并成功」。两种形态都兼容，并记录问题。
    raw_data = body.get("data")
    msg = str(body.get("msg") or "")
    note = ""
    if raw_data:
        survivor_no = str(raw_data)
    elif msg.startswith("DO"):
        survivor_no = msg
        note = "后端 R.ok(String) 把幸存单号放在 msg，data 为空；UI 提示退化为「合并成功」"
    else:
        survivor_no = str(ctx.vars["expected_survivor_no"])
        note = f"接口 data/msg 都没有单号（msg={msg!r}），按预览主单继续校验"
    if survivor_no != str(ctx.vars["expected_survivor_no"]):
        raise RuntimeError(
            f"合并主单不是主键最小的一张：接口 {survivor_no}，期望 {ctx.vars['expected_survivor_no']}"
        )
    ctx.vars["merged_delivery_no"] = survivor_no
    ctx.vars["merge_api_note"] = note
    _save_snapshot(ctx, "merge-response", {"body": body, "note": note})
    dialog.wait_for(state="hidden", timeout=15000)
    _wait_idle(page)
    return {"merged_delivery_no": survivor_no, "merge_api_note": note}


def verify_merged_row(ctx):
    """合并后列表只剩一行；数据库确认 1 张提货单对应 2 张出库单。"""
    page = ctx.page
    _wait_idle(page)
    row_a = _row(page, ctx.vars["out_no_a"])
    row_b = _row(page, ctx.vars["out_no_b"])
    text_a = row_a.inner_text()
    text_b = row_b.inner_text()
    if ctx.vars["out_no_a"] not in text_a or ctx.vars["out_no_b"] not in text_b:
        raise RuntimeError("合并后两行文本未同时包含两张出库单号")
    no_a = _delivery_no_of(row_a)
    no_b = _delivery_no_of(row_b)
    if not no_a or no_a != no_b:
        raise RuntimeError(f"合并后仍是两个提货单号：{no_a} / {no_b}")
    if no_a != ctx.vars["merged_delivery_no"]:
        raise RuntimeError(f"列表提货单号 {no_a} 与合并返回 {ctx.vars['merged_delivery_no']} 不一致")

    survivor_id = _single_delivery_id(ctx)
    if str(survivor_id) != str(ctx.vars["expect_survivor_id"]):
        raise RuntimeError(f"幸存提货单 id {survivor_id} 不是主键最小 {ctx.vars['expect_survivor_id']}")
    out_ids = (ctx.vars["out_id_a"], ctx.vars["out_id_b"])
    ext_rows = fetch_all(
        "hexin_wms",
        "select out_id, delivery_no from wms_processing_outbound_ext "
        "where del_flag='0' and out_id in (%s, %s) order by out_id",
        out_ids,
    )
    if len(ext_rows) != 2:
        raise RuntimeError(f"合并后扩展表应有 2 行，实际 {len(ext_rows)}")
    for out_id, delivery_no in ext_rows:
        if str(delivery_no) != str(ctx.vars["merged_delivery_no"]):
            raise RuntimeError(f"出库单 {out_id} 未指向合并提货单号：{delivery_no}")
    status = _delivery_status(ctx)
    if status != "WAIT_UPLOAD":
        raise RuntimeError(f"合并后提货单状态应为 WAIT_UPLOAD，实际 {status}")
    _save_snapshot(ctx, "merged", {"ext": ext_rows, "row_a": text_a, "row_b": text_b, "status": status})
    return {
        "merged_delivery_no": str(ctx.vars["merged_delivery_no"]),
        "survivor_id": str(survivor_id),
        "ext_rows": str(len(ext_rows)),
    }


def verify_blocked_before_upload(ctx):
    """未传附件时转已发货必须被拦：页面按钮禁用/提示 + 接口拒绝。"""
    page = ctx.page
    delivery_id = _single_delivery_id(ctx)

    # 1) 页面门禁：WAIT_UPLOAD 行只露出「上传」，工具栏「转已发货」禁用
    row = _row(page, ctx.vars["out_no_a"])
    _check_row_only(page, ctx.vars["out_no_a"])
    row.get_by_role("button", name="上传", exact=True).wait_for(state="visible", timeout=10000)
    toolbar = page.get_by_role("button", name="转已发货", exact=True).last
    toolbar.wait_for(state="visible", timeout=10000)
    if toolbar.is_enabled():
        raise RuntimeError("未上传附件时工具栏「转已发货」仍然可用")
    # 悬浮出禁用原因（ErpDisabledTipWrap）
    trigger = page.locator(".erp-disabled-tip-trigger").filter(
        has=page.get_by_role("button", name="转已发货", exact=True)
    ).last
    tip_text = ""
    try:
        trigger.hover(timeout=5000)
        popper = page.locator(".el-popper:visible").filter(has_text="无法批量转发货").first
        popper.wait_for(state="visible", timeout=5000)
        tip_text = popper.inner_text(timeout=3000).strip()
    except Exception:
        tip_text = ""
    if "非已上传" not in tip_text:
        raise RuntimeError(f"未上传附件时没有看到禁用提示，实际：{tip_text!r}")

    # 2) 接口门禁：直接调 processShip，应被后端拒绝
    api = _call_process_ship(ctx, delivery_id)
    if int(api.get("code", -1)) == 200:
        raise RuntimeError(f"未上传附件时 processShip 竟然成功：{json.dumps(api, ensure_ascii=False)[:400]}")
    msg = str(api.get("msg") or "")
    if "已上传" not in msg:
        raise RuntimeError(f"processShip 拒绝提示不含「已上传」：{msg}")
    status = _delivery_status(ctx)
    if status != "WAIT_UPLOAD":
        raise RuntimeError(f"被拦后提货单状态不应变化，实际 {status}")
    _save_snapshot(ctx, "blocked-before-upload", {"tip": tip_text, "api": api, "status": status})
    return {"tip": tip_text, "api_code": str(api.get("code")), "api_msg": msg}


def upload_attachment(ctx):
    """对合并后的提货单上传附件，状态推进为已上传。"""
    page = ctx.page
    row = _row(page, ctx.vars["out_no_a"])
    row.get_by_role("button", name="上传", exact=True).click()
    dialog = page.locator(".delivery-order-upload-dialog")
    dialog.wait_for(state="visible", timeout=10000)
    with page.expect_response(
        lambda response: "/wms/deliveryOrder/uploadAttachment" in response.url,
        timeout=60000,
    ) as response_info:
        dialog.locator("input[type='file']").set_input_files(_png_path())
        dialog.get_by_role("button", name="确定", exact=True).click()
    payload = response_info.value.json()
    if response_info.value.status != 200 or int(payload.get("code", -1)) != 200:
        raise RuntimeError(f"附件上传失败：{response_info.value.status} {str(payload)[:400]}")
    page.get_by_text("附件上传成功", exact=False).last.wait_for(timeout=20000)
    _wait_idle(page)
    return {"oss_id": str((payload.get("data") or {}).get("ossId") or "")}


def verify_uploaded(ctx):
    """上传后 DB：状态 UPLOADED、两条扩展回写上传时间、sys_oss 有附件。"""
    page = ctx.page
    _wait_idle(page)
    status = _delivery_status(ctx)
    if status != "UPLOADED":
        raise RuntimeError(f"上传附件后提货单状态应为 UPLOADED，实际 {status}")
    delivery_id = _single_delivery_id(ctx)
    ext_rows = fetch_all(
        "hexin_wms",
        "select out_id, delivery_no, delivery_upload_time from wms_processing_outbound_ext "
        "where del_flag='0' and out_id in (%s, %s) order by out_id",
        (ctx.vars["out_id_a"], ctx.vars["out_id_b"]),
    )
    for out_id, delivery_no, upload_time in ext_rows:
        if str(delivery_no) != str(ctx.vars["merged_delivery_no"]):
            raise RuntimeError(f"上传后出库单 {out_id} 提货单号不一致：{delivery_no}")
        if upload_time is None:
            raise RuntimeError(f"上传后出库单 {out_id} 扩展上传时间未回写")
    files = fetch_all(
        "hexin_resource",
        "select oss_id, original_name, file_suffix from sys_oss "
        "where del_flag='0' and source_flag='WMS_DELIVERY_ORDER' and biz_id=%s order by oss_id desc",
        (delivery_id,),
    )
    if not files:
        raise RuntimeError("上传后 sys_oss 查不到提货单附件")
    # 上传成功后列表刷新，应重新出现「更多 → 转已发货」
    row = _row(page, ctx.vars["out_no_a"])
    row.get_by_role("button", name="更多", exact=True).wait_for(state="visible", timeout=20000)
    _save_snapshot(ctx, "uploaded", {
        "status": status, "ext": ext_rows, "files": files,
    })
    return {"status": status, "files": str(len(files)), "ext": str(len(ext_rows))}


def row_ship(ctx):
    """行内更多 → 转已发货 → 确认。"""
    page = ctx.page
    row = _row(page, ctx.vars["out_no_a"])
    row.get_by_role("button", name="更多").click()
    menu = page.locator(".row-action-menu")
    ship_item = menu.get_by_role("button", name="转已发货", exact=True)
    ship_item.wait_for(state="visible", timeout=10000)
    ship_item.click()
    page.get_by_text("确认转已发货", exact=False).wait_for(state="visible", timeout=10000)
    with page.expect_response(
        lambda response: "/wms/deliveryOrder/processShip" in response.url,
        timeout=120000,
    ) as response_info:
        page.locator(".el-message-box__btns .el-button--primary").click()
    response = response_info.value
    body = response.json()
    if response.status != 200 or int(body.get("code", -1)) != 200:
        raise RuntimeError(f"转已发货失败：{response.status} {str(body)[:800]}")
    page.locator(".el-message").filter(has_text="转已发货成功").wait_for(timeout=30000)
    _wait_idle(page)
    return {}


def verify_final(ctx):
    """最终断言：提货单 SHIPPED、两张出库单 SEND、加工单落库、1:N 关系不变。"""
    page = ctx.page
    _wait_idle(page)
    delivery_id = _single_delivery_id(ctx)
    status = _delivery_status(ctx)
    if status != "SHIPPED":
        raise RuntimeError(f"转已发货后提货单状态应为 SHIPPED，实际 {status}")
    out_rows = fetch_all(
        "hexin_wms",
        "select id, out_no, out_status from wms_order_out where del_flag='0' and out_no in (%s, %s) order by out_no",
        (ctx.vars["out_no_a"], ctx.vars["out_no_b"]),
    )
    if len(out_rows) != 2:
        raise RuntimeError(f"应查到两张出库单，实际 {len(out_rows)}")
    for out_id, out_no, out_status in out_rows:
        if str(out_status).strip() != "SEND":
            raise RuntimeError(f"{out_no} 转已发货后出库状态应为 SEND，实际 {out_status}")
    ext_rows = fetch_all(
        "hexin_wms",
        "select out_id, delivery_no from wms_processing_outbound_ext "
        "where del_flag='0' and out_id in (%s, %s) order by out_id",
        (ctx.vars["out_id_a"], ctx.vars["out_id_b"]),
    )
    if len(ext_rows) != 2 or len({str(r[1]) for r in ext_rows}) != 1:
        raise RuntimeError(f"1:N 关系异常：{ext_rows}")
    if str(ext_rows[0][1]) != str(ctx.vars["merged_delivery_no"]):
        raise RuntimeError(f"最终提货单号不一致：{ext_rows}")
    orders = fetch_all(
        "hexin_wms",
        "select order_no, status, out_id from wms_processing_order "
        "where del_flag='0' and out_id in (%s, %s) order by out_id",
        (ctx.vars["out_id_a"], ctx.vars["out_id_b"]),
    )
    if len(orders) != 2:
        raise RuntimeError(f"转已发货后应生成两张加工单，实际 {len(orders)}：{orders}")
    files = fetch_all(
        "hexin_resource",
        "select count(1) from sys_oss "
        "where del_flag='0' and source_flag='WMS_DELIVERY_ORDER' and biz_id=%s",
        (delivery_id,),
    )
    file_count = int(files[0][0]) if files else 0
    if file_count < 1:
        raise RuntimeError("最终提货单附件丢失")

    # UI 已发货页签能定位到合并后的提货单行
    with page.expect_response(lambda response: "/wms/deliveryOrder/list" in response.url, timeout=30000):
        page.locator("button.delivery-status-tab").filter(has_text="已发货").first.click()
    shipped_row = page.locator("table.delivery-order-table tbody tr").filter(
        has_text=ctx.vars["merged_delivery_no"]
    ).first
    shipped_row.wait_for(state="visible", timeout=30000)
    shipped_text = shipped_row.inner_text()
    _save_snapshot(ctx, "shipped", {
        "delivery_status": status,
        "delivery_id": delivery_id,
        "outbound": out_rows,
        "ext": ext_rows,
        "processing_orders": orders,
        "attachment_count": file_count,
        "shipped_row": shipped_text,
    })
    return {
        "delivery_status": status,
        "out_statuses": ",".join(str(r[2]) for r in out_rows),
        "processing_orders": str(len(orders)),
        "attachment_count": str(file_count),
    }


# ---------------------------------------------------------------- 内部工具


def _single_delivery_id(ctx) -> int:
    delivery_no = str(ctx.vars["merged_delivery_no"]).strip()
    rows = fetch_all(
        "hexin_wms",
        "select id from wms_delivery_order where del_flag='0' and delivery_no=%s",
        (delivery_no,),
    )
    if len(rows) != 1:
        raise RuntimeError(f"提货单号 {delivery_no} 应只对应 1 张提货单，实际 {len(rows)}")
    return int(rows[0][0])


def _delivery_status(ctx) -> str:
    delivery_no = str(ctx.vars["merged_delivery_no"]).strip()
    rows = fetch_all(
        "hexin_wms",
        "select delivery_status from wms_delivery_order where del_flag='0' and delivery_no=%s",
        (delivery_no,),
    )
    if len(rows) != 1:
        raise RuntimeError(f"提货单号 {delivery_no} 记录数异常：{len(rows)}")
    return str(rows[0][0])


def _call_process_ship(ctx, delivery_id: int) -> dict:
    """在页面上下文用登录 token 直接调 processShip，验证后端门禁。"""
    page = ctx.page
    base = str(ctx.vars["BASE_URL"]).rstrip("/")
    url = f"{base}/dev-api/wms/deliveryOrder/processShip?id={delivery_id}"
    return page.evaluate(
        """async ({ url }) => {
          const token = localStorage.getItem('Admin-Token') || '';
          const resp = await fetch(url, {
            method: 'POST',
            headers: {
              'Authorization': 'Bearer ' + token,
              'clientid': 'e5cd7e4891bf95d1d19206ce24a7b32e'
            }
          });
          let body;
          try { body = await resp.json(); } catch (e) { body = { code: resp.status, msg: String(e) }; }
          return { httpStatus: resp.status, ...body };
        }""",
        {"url": url},
    )


def _check_row(page, out_no):
    _row(page, out_no)
    box = _row(page, out_no).locator("input.standard-checkbox").first
    if not box.is_checked():
        box.click(force=True)


def _check_row_only(page, out_no):
    """只勾选指定行，清掉其它已选行，避免上一张单仍被选中。"""
    boxes = page.locator("table.delivery-order-table tbody tr input.standard-checkbox")
    for index in range(boxes.count()):
        item = boxes.nth(index)
        try:
            if item.is_checked():
                item.click(force=True)
        except Exception:
            continue
    _check_row(page, out_no)


def _row(page, out_no):
    row = page.locator("table.delivery-order-table tbody tr").filter(has_text=out_no).first
    row.wait_for(state="visible", timeout=30000)
    return row


def _delivery_no_of(row):
    for line in row.inner_text().split("\n"):
        text = line.strip()
        if text.startswith("DO"):
            return text
    return ""


def _toolbar_enabled(page, label):
    page.wait_for_function(
        """(name) => [...document.querySelectorAll('button')].some((item) => {
          if (!item.textContent || item.textContent.trim() !== name) return false;
          const visible = item.offsetParent !== null || item.getClientRects().length > 0;
          return visible && !item.disabled;
        })""",
        arg=label,
        timeout=15000,
    )


def _wait_idle(page):
    mask = page.locator(".loading-mask")
    if mask.count():
        mask.first.wait_for(state="hidden", timeout=20000)


def _png_path():
    import base64

    path = Path(__file__).with_name("_delivery_upload.png")
    if not path.exists():
        path.write_bytes(base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        ))
    return str(path)


def _save_snapshot(ctx, tag: str, data: dict) -> None:
    base = Path(ctx.workspace_dir) / "browser" / "probes" / "task-d-delivery-merge"
    base.mkdir(parents=True, exist_ok=True)
    (base / f"{tag}.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
