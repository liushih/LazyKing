"""T-18045 第二轮 test 环境补测（复用 gap_test，切换新鲜月份与未占用入库单）。"""

from __future__ import annotations

import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import t18045_gap_test as gap  # noqa: E402

gap.MONTH = "2028-01"
gap.MONTH_SEP = "2027-12"

def _patch_default_month(fn, old: str, new: str) -> None:
    if fn.__defaults__:
        fn.__defaults__ = tuple(new if value == old else value for value in fn.__defaults__)


_patch_default_month(gap.create_bill, "2026-10", gap.MONTH)
_patch_default_month(gap.import_err, "2026-10", gap.MONTH)

# 旧脚本 B1/B2 使用的入库单已关账占用，替换为未占用的手工计划/订单计划入库单；
# 非委外加工入库旧单当前 WMS 不再返回，替换为 processing 场景下非完工入库的 RK202612031001。
_IN_NO_MAP = {
    "RK202612071001": "RK202612031003",  # 手工计划
    "RK202612071002": "RK202612041001",  # 订单计划（含店铺代码/外部单号）
    "RK202612071004": "RK202612051003",
    "RK202612071005": "RK202612051002",
    "RK202612071007": "RK202612051001",
    "RK202612071008": "RK202612041009",
    "RK202612091002": "RK202612041008",
    "WRA26040301001": "RK202612031001",  # processing 非委外完工入库
}
_orig_cand = gap.cand


def _mapped_cand(in_no: str) -> dict:
    return _orig_cand(_IN_NO_MAP.get(in_no, in_no))


gap.cand = _mapped_cand
gap.REPORT.clear()
gap.main()
