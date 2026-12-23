"""T-17648 演示：核单大屏扫描认领、称重推送封箱，并核对出库状态。"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("HEXIN_DB_PREFIX", "DEV")

from probe_step import fetch_all  # noqa: E402


def _open_screen(ctx) -> None:
    page = ctx.page
    ctx.watch.pace("打开核单称重大屏")
    page.goto(str(ctx.vars["BASE_URL"]) + "/ops/checkTaskScreen")
    page.wait_for_load_state("domcontentloaded")
    page.locator("body:has-text('核单称重任务')").wait_for(state="visible", timeout=60000)


def _scan(ctx) -> None:
    page = ctx.page
    pkg_no = str(ctx.vars["pkg_no"])
    _open_screen(ctx)
    ctx.watch.pace("切换「按包裹」模式")
    ctx.watch.click(page.get_by_role("button", name="按包裹", exact=True))
    scan = page.locator("input.scan-input").first
    scan.wait_for(state="visible", timeout=30000)
    ctx.watch.fill(scan, pkg_no)
    with page.expect_response(lambda r: "/checkTask/" in r.url, timeout=60000) as info:
        ctx.watch.click(page.get_by_role("button", name="确认扫描", exact=True))
    payload = info.value.json()
    print(f"[scan] {payload}", flush=True)
    if payload.get("code") not in (0, 200):
        raise RuntimeError(f"扫描包裹失败：{payload}")
    page.locator("input.weight-input").first.wait_for(state="visible", timeout=30000)
    ctx.watch.pace(f"扫描成功：{pkg_no} 已由当前用户占用")


def scan_only(ctx) -> None:
    _scan(ctx)


def _confirm_weight(ctx, weight_input, weight: str):
    page = ctx.page
    payload = None
    try:
        with page.expect_response(lambda r: "/checkTask/" in r.url, timeout=60000) as info:
            ctx.watch.click(page.get_by_role("button", name="确认手动重量", exact=True))
        payload = info.value.json()
    except Exception:
        box = page.locator(".el-message-box:visible")
        if box.count():
            with page.expect_response(lambda r: "/checkTask/" in r.url, timeout=60000) as info:
                ctx.watch.click(
                    page.locator(".el-message-box:visible .el-message-box__btns .el-button--primary"))
            payload = info.value.json()
        else:
            with page.expect_response(lambda r: "/checkTask/" in r.url, timeout=60000) as info:
                weight_input.press("Enter")
            payload = info.value.json()
    print(f"[weight] {payload}", flush=True)
    if payload is not None and payload.get("code") not in (0, 200):
        raise RuntimeError(f"确认重量失败：{payload}")
    return payload


def scan_and_weight(ctx) -> None:
    page = ctx.page
    out_no = str(ctx.vars["out_no"])
    weight = str(ctx.vars.get("weight") or "1")
    _scan(ctx)
    weight_input = page.locator("input.weight-input").first
    ctx.watch.pace(f"输入核单重量 {weight} kg")
    ctx.watch.fill(weight_input, weight)
    page.wait_for_timeout(300)
    _confirm_weight(ctx, weight_input, weight)
    deadline = time.monotonic() + 40
    rows = []
    while time.monotonic() < deadline:
        rows = fetch_all(
            "hexin_wms",
            "select out_status, pack_sub_status from wms_order_out where out_no=%s and del_flag='0'",
            (out_no,))
        if rows and rows[0][0] == "PACKING_OUT" and rows[0][1] == "WAIT_PUSH_SEAL":
            ctx.watch.pace("核单完成 → 待推送封箱")
            return
        time.sleep(1)
    raise RuntimeError(f"核单后未进入待推送封箱：{rows}")


def assert_status(ctx) -> None:
    out_no = str(ctx.vars["out_no"])
    want_status = str(ctx.vars["expected_status"])
    want_pack = str(ctx.vars.get("expected_pack") or "")
    rows = fetch_all(
        "hexin_wms",
        "select out_status, pack_sub_status from wms_order_out where out_no=%s and del_flag='0'",
        (out_no,))
    if not rows:
        raise AssertionError(f"未找到出库单 {out_no}")
    status, pack = rows[0]
    print(f"[status] {out_no} out_status={status} pack_sub_status={pack}", flush=True)
    if status != want_status or (want_pack and pack != want_pack):
        raise AssertionError(
            f"{out_no} 状态 {status}/{pack}，期望 {want_status}/{want_pack or '*'}")
