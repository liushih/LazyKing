"""T-18045 第二轮 UI 数据准备（用系统 Python 运行，依赖 openpyxl/requests）。"""

from __future__ import annotations

import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import t18045_round2_ui_steps as steps


class _Ctx:
    pass


if __name__ == "__main__":
    print(steps.prepare_state(_Ctx()), flush=True)
