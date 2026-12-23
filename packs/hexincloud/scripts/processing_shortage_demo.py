"""缺货演示：复用已验证的拣货列表筛选（切「全部」页签 + 展开 + 按出库单号搜索）。"""

from __future__ import annotations

import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from processing_demo import _filter_picking


def filter_pick_row(ctx) -> None:
    page = ctx.page
    out_no = ctx.vars["out_no"]
    row = _filter_picking(page, out_no, "请输入出库单号", "全部")
    row.wait_for(state="visible", timeout=30000)
