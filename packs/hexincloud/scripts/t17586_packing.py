"""T-17586 装箱大屏回归/演示辅助：自动挑一张未占用的 B2D 待封箱计划并开始装箱。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _project_paths import workspace_dir  # noqa: E402

os.environ.setdefault("HEXIN_DB_PREFIX", "TEST")

import hexin_client  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
from probe_step import fetch_all  # noqa: E402

hexin_client.BASE_URL = os.getenv("HEXIN_BASE_URL_TEST", hexin_client.BASE_URL).rstrip("/")


def _pick_plan(min_qty: int = 1) -> list[tuple[int, str, str]]:
    rows = fetch_all(
        "hexin_wms",
        """
        select p.id, p.outbound_order_no, p.picking_order_no
        from wms_picking_plan p
        join wms_order_out o on o.out_no = p.outbound_order_no
        where p.del_flag = '0'
          and p.shipping_mode = 'B2D'
          and p.packing_status = 'PENDING_BOX'
          and o.out_status = 'WAIT_CHECK'
          and p.cker_id is null
          and p.warehouse_id = 565
          and exists (select 1 from wms_picking_detail d
                      where d.picking_order_no = p.picking_order_no
                        and d.del_flag = '0' and d.picked_qty >= %s)
          and not exists (select 1 from wms_packing_item i
                          where i.plan_id = p.id and i.del_flag = '0')
        order by p.id desc
        limit 30
        """,
        (min_qty,),
    )
    if not rows:
        raise AssertionError(f"没有找到未占用的 B2D 待封箱拣货计划（单个 SKU 已拣 >= {min_qty}）")
    return [(int(r[0]), str(r[1]), str(r[2])) for r in rows]


def _start(ctx, min_qty: int) -> dict:
    candidates = _pick_plan(min_qty)
    client = HexinClient()
    client.login(force=True)
    started = None
    last_error = None
    for plan_id, out_no, picking_order_no in candidates:
        res = client.post("/wms/b2dPacking/start", {"planIds": [plan_id]})
        if res.ok:
            started = (plan_id, out_no, picking_order_no)
            break
        last_error = f"plan_id={plan_id} {res}"
        print(f"跳过不可装箱计划：{last_error}")
    if started is None:
        raise AssertionError(f"没有可开始装箱的计划：{last_error}")
    plan_id, out_no, picking_order_no = started
    detail = fetch_all(
        "hexin_wms",
        "select sku_code, sum(picked_qty) from ("
        "  select picking_sku as sku_code, picked_qty from wms_picking_detail"
        "  where picking_order_no = %s and del_flag = '0' and picked_qty > 0"
        ") t group by sku_code order by sum(picked_qty) desc",
        (picking_order_no,),
    )
    if not detail:
        raise AssertionError(f"拣货单 {picking_order_no} 没有已拣明细")
    sku_code, picked_qty = str(detail[0][0]), int(detail[0][1])
    workbench = client.post("/wms/b2dPacking/workbench", {"planIds": [plan_id]})
    if not workbench.ok:
        raise AssertionError(f"工作台加载失败：{workbench}")
    print(f"开始装箱：plan_id={plan_id} out_no={out_no} picking={picking_order_no} sku={sku_code} qty={picked_qty}")
    return {
        "plan_id": plan_id,
        "out_no": out_no,
        "picking_order_no": picking_order_no,
        "sku_code": sku_code,
        "picked_qty": picked_qty,
    }


def pick_and_start(ctx) -> dict:
    return _start(ctx, 1)


def pick_and_start_multi(ctx) -> dict:
    """原有规则回归用：挑单个 SKU 已拣 >= 2 的计划，才能只装 1 件留待装。"""
    return _start(ctx, 2)


_OUT_DIR = workspace_dir() / "artifacts" / "T-17586-演示截图"


def _shot(ctx, name: str) -> None:
    _OUT_DIR.mkdir(parents=True, exist_ok=True)
    ctx.page.screenshot(path=str(_OUT_DIR / f"{name}.png"))
    print(f"截图：{_OUT_DIR / (name + '.png')}")


def shot_screen(ctx) -> None:
    _shot(ctx, "01-装箱大屏")


def shot_created(ctx) -> None:
    _shot(ctx, "02-新建箱成功-未填箱规重量")


def shot_seal_blocked(ctx) -> None:
    _shot(ctx, "03-封箱拦截-缺箱规缺重量")


def shot_spec_dialog(ctx) -> None:
    _shot(ctx, "04-编辑箱-历史箱规弹窗")


def shot_completed(ctx) -> None:
    _shot(ctx, "05-补齐箱规重量后封箱成功")


def list_specs(ctx) -> dict:
    names = ctx.page.locator(".pts-spec-list .spec-item .name").all_inner_texts()
    print("可见箱规：", names)
    return {"spec_names": names}


def read_box_no(ctx) -> dict:
    box_no = ctx.page.locator(".box-card strong").last.inner_text().strip()
    print("箱号：", box_no)
    return {"box_no": box_no}


def create_personal_spec(ctx) -> dict:
    from datetime import datetime

    name = f"T17586回归箱规{datetime.now().strftime('%H%M%S')}"
    client = HexinClient()
    client.login(force=True)
    res = client.post(
        "/wms/b2dPacking/boxSpec",
        {"specName": name, "lengthCm": 31, "widthCm": 21, "heightCm": 11},
    )
    if not res.ok:
        raise AssertionError(f"创建个人箱规失败：{res}")
    print("创建箱规：", name)
    return {"spec_name": name}


def pick_spec_by_name(ctx) -> None:
    item = (
        ctx.page.locator(".pts-spec-list .spec-item")
        .filter(has_text=ctx.vars["spec_name"])
        .first
    )
    item.wait_for(state="visible", timeout=10000)
    ctx.watch.click(item.locator(".spec-item__main"))


def read_suffix(ctx) -> dict:
    import time

    page = ctx.page
    deadline = time.monotonic() + 10
    suffix = ""
    while time.monotonic() < deadline:
        suffix = page.locator(".pts-qty-input").input_value().strip()
        if suffix:
            break
        time.sleep(0.1)
    if not suffix:
        raise AssertionError("保存箱规后 10s 内箱号后缀仍为空，无法校验刷新后是否保持")
    print("箱号后缀：", suffix)
    return {"box_suffix": suffix}


def _poll(predicate, message: str, timeout: float = 10.0) -> None:
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.1)
    raise AssertionError(message)


def delete_spec_with_reference_tip(ctx) -> None:
    page = ctx.page
    spec_name = ctx.vars["spec_name"]
    box_no = ctx.vars["box_no"]
    item = page.locator(".pts-spec-list .spec-item").filter(has_text=spec_name).first
    item.wait_for(state="visible", timeout=10000)
    ctx.watch.click(item.get_by_text("删除", exact=True))

    box = page.locator(".el-message-box").last
    box.wait_for(state="visible", timeout=10000)
    text = box.inner_text()
    if "该箱规已被 1 个箱子引用" not in text or box_no not in text:
        raise AssertionError(f"删除箱规的引用提示不符合预期：{text!r}")
    print("删除提示：", " ".join(text.split()))

    confirm = box.locator(".el-message-box__btns .el-button--primary")
    # 大屏弹层遮罩 z-index 10001，确认框 overlay 需高于它才能点（见 PackingWorkbench 的 .pts-screen-shell .el-overlay.is-message-box）
    with page.expect_response(lambda r: "/wms/b2dPacking/workbench" in r.url, timeout=20000):
        with page.expect_response(
            lambda r: r.request.method == "DELETE" and "/wms/b2dPacking/boxSpec/" in r.url,
            timeout=15000,
        ) as deleted:
            ctx.watch.click(confirm)
    status = deleted.value.status
    if status != 200:
        raise AssertionError(f"删除箱规接口返回 {status}")


def assert_spec_delete_result(ctx) -> None:
    page = ctx.page
    expected_suffix = ctx.vars["box_suffix"]
    box_no = ctx.vars["box_no"]

    _poll(
        lambda: page.locator(".pts-spec-list .spec-item")
        .filter(has_text=ctx.vars["spec_name"])
        .count()
        == 0,
        f"箱规 {ctx.vars['spec_name']} 删除后仍出现在历史箱规列表",
    )
    _poll(
        lambda: page.locator(".pts-qty-input").input_value().strip() == expected_suffix,
        f"箱规删除刷新后箱号后缀被改写，期望 {expected_suffix}，实际 {page.locator('.pts-qty-input').input_value()!r}",
    )
    body = page.inner_text("body")
    if box_no not in body:
        raise AssertionError(f"箱规删除刷新后箱子 {box_no} 从已装箱列表消失")
    print(f"删除后校验通过：箱号后缀保持 {expected_suffix}，箱子 {box_no} 仍在列表")


def shot_spec_deleted(ctx) -> None:
    _shot(ctx, "06-箱规删除后-引用提示与后缀保持")
