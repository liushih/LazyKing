"""T-16613 包裹备注回归：核对包裹与出库单备注是否按勾选同步。"""

from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from _project_paths import ensure_toolkit_path, local_dir

ensure_toolkit_path()

from runtime.config import load_env  # noqa: E402
from runtime.db import connect, execute  # noqa: E402


def _query(database: str, sql: str, params: dict) -> list[tuple]:
    env = load_env(local_dir() / ".env")
    conn = connect(env, "DEV", database, read_only=True)
    try:
        rows, _ = execute(conn, sql, params)
        return rows
    finally:
        conn.close()


def _remarks() -> tuple[str, str]:
    pkg = _query(
        "hexin_oms",
        "select coalesce(package_remark, '') from oms_package where package_no = %(no)s and del_flag = '0'",
        {"no": "BO20261104001017"},
    )
    out = _query(
        "hexin_wms",
        "select coalesce(package_remark, '') from wms_order_out where out_no = %(no)s and del_flag = '0'",
        {"no": "WOS26110401001"},
    )
    if not pkg or not out:
        raise AssertionError(f"查不到包裹或出库单：package={pkg} outbound={out}")
    return str(pkg[0][0]), str(out[0][0])


def assert_only(ctx) -> None:
    package_remark, outbound_remark = _remarks()
    expect_pkg = ctx.vars["remark_only"]
    expect_out = ctx.vars["out_before"]
    if package_remark != expect_pkg or outbound_remark != expect_out:
        raise AssertionError(
            f"不勾选覆盖后不一致：包裹={package_remark!r} 期望 {expect_pkg!r}；出库单={outbound_remark!r} 期望 {expect_out!r}"
        )


def assert_cover_checked(ctx) -> None:
    checked = ctx.page.get_by_test_id("package-remark-cover-outbound").is_checked()
    if not checked:
        raise AssertionError("覆盖更新已关联的出库单默认未勾选")


def prepare_limit_text(_ctx) -> dict:
    return {"limit_text": "测" * 500}


def assert_capped(ctx) -> None:
    value = ctx.page.get_by_test_id("package-remark-content").input_value()
    if len(value) != 500:
        raise AssertionError(f"备注长度 {len(value)}，期望停在 500")


def assert_no_outbound(ctx) -> None:
    rows = _query(
        "hexin_oms",
        """
        select coalesce(p.package_remark, ''),
               count(d.id)
        from oms_package p
        left join oms_package_related_doc d
          on d.package_id = p.id and d.del_flag = '0' and d.related_source = 'outbound'
        where p.package_no = %(no)s and p.del_flag = '0'
        group by p.package_remark
        """,
        {"no": "BO20261104001016"},
    )
    if not rows:
        raise AssertionError("查不到待处理包裹 BO20261104001016")
    remark, docs = str(rows[0][0]), int(rows[0][1])
    expect = ctx.vars["remark_no_out"]
    if remark != expect or docs != 0:
        raise AssertionError(f"无出库单保存后不一致：备注={remark!r} 期望 {expect!r}；出库单数={docs}")


def assert_cover(ctx) -> None:
    package_remark, outbound_remark = _remarks()
    expect = ctx.vars["remark_cover"]
    if package_remark != expect or outbound_remark != expect:
        raise AssertionError(
            f"勾选覆盖后不一致：包裹={package_remark!r} 出库单={outbound_remark!r} 期望 {expect!r}"
        )
