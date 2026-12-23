"""T-18045 第二轮 test 环境全功能复测（复用 retest，使用独立新鲜状态与月份）。"""

from __future__ import annotations

import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from _project_paths import workspace_scripts_dir  # noqa: E402

import t18045_retest as rt  # noqa: E402

rt.STATE_FILE = workspace_scripts_dir() / "t18045_state_round2c.json"
rt.MONTH = "2027-08"
rt.OTHER_MONTH = "2027-09"

if __name__ == "__main__":
    try:
        rt.main()
    except Exception as exc:
        import traceback
        print(f"\n[FAILED] {type(exc).__name__}: {exc}", flush=True)
        traceback.print_exc()
        passed = sum(1 for _, ok, _ in rt.results if ok)
        print(f"PASS {passed}/{len(rt.results)}", flush=True)
        sys.exit(1)
