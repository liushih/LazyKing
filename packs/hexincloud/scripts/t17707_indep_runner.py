"""T-17707 independent test phase dispatcher."""
import importlib
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(__file__))

PHASES = {
    "probe": "t17707_indep_probe",
    "daily_lack": "t17707_indep_daily_lack",
    "annual": "t17707_indep_annual",
    "ui": "t17707_indep_ui",
    "reference": "t17707_indep_reference",
    "export": "t17707_indep_export",
    "perf": "t17707_indep_perf",
}


def run(ctx):
    phase = str(ctx.vars.get("phase") or "probe").strip()
    if phase not in PHASES:
        raise ValueError(f"unknown phase: {phase}")
    mod = importlib.import_module(PHASES[phase])
    try:
        return mod.run(ctx)
    except Exception as exc:
        tb = traceback.format_exc()
        print("PHASE_EXCEPTION", phase, repr(exc))
        print(tb)
        raise
