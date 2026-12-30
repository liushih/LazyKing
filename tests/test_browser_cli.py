import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from runtime.browser.config import BrowserConfig, EnvConfig, FlowDef, VarDef
from runtime.browser.flow import FlowResult, StepResult
from scripts import browser as cli


@pytest.fixture
def cli_project(project, monkeypatch):
    monkeypatch.setattr(cli, "resolve_project", lambda explicit=None: project)
    return project


def fake_config():
    return BrowserConfig(
        project="demo",
        envs={"dev": EnvConfig("dev", "http://localhost", {"api": "http://localhost/api"})},
        default_env="dev", timeout_ms=1000, headless=True, profile=None, login=None,
    )


def fake_flow():
    return FlowDef("smoke", "", "dev", {"order_no": VarDef(True, None, "")}, [], Path("smoke.yaml"))


def test_help_runs_outside_pytest(tmp_path):
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run(
        [sys.executable, str(root / "scripts" / "browser.py"), "--help"],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert out.returncode == 0, out.stderr


def test_list_prints_flows(cli_project, capsys):
    assert cli.main(["list", "--project", "demo"]) == 0
    assert "smoke" in capsys.readouterr().out


def test_missing_flow_returns_3(cli_project):
    assert cli.main(["run", "--project", "demo", "--flow", "nope"]) == 3


def test_config_error_returns_2(cli_project):
    (cli_project.assets / "browser" / "browser.yaml").write_text("version: 1\n", encoding="utf-8")
    assert cli.main(["run", "--project", "demo", "--flow", "smoke"]) == 2


def test_doctor_missing_config_returns_2(cli_project):
    (cli_project.assets / "browser" / "browser.yaml").unlink()
    assert cli.main(["doctor", "--project", "demo"]) == 2


class _Session:
    page = object()


class _Collector:
    def attach(self, page):
        pass


def test_run_success_writes_report_and_returns_0(cli_project, monkeypatch, capsys):
    calls = {}
    monkeypatch.setattr(cli, "load_browser_config", lambda project: fake_config())
    monkeypatch.setattr(cli, "load_flow", lambda project, flow: fake_flow())
    monkeypatch.setattr(cli, "launch", lambda profile, tracing=False, **kw: _Session())
    monkeypatch.setattr(cli, "PageCollector", _Collector)
    monkeypatch.setattr(cli, "ensure_login", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        cli, "run_flow",
        lambda *args, **kwargs: FlowResult("smoke", "dev", "pass", "now", 1, "smoke.yaml", [StepResult("打开", "pass", 1)]),
    )
    monkeypatch.setattr(cli, "write_report", lambda project, result: calls.setdefault("report", Path("report.json")))
    monkeypatch.setattr(cli, "close", lambda *args, **kwargs: None)
    assert cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1"]) == 0
    assert "report" in calls


def test_run_prints_and_serializes_screenshots(cli_project, monkeypatch, capsys):
    shots = [{"path": "C:/tmp/01-shot.png", "title": "首页", "kind": "key"}]
    monkeypatch.setattr(cli, "load_browser_config", lambda project: fake_config())
    monkeypatch.setattr(cli, "load_flow", lambda project, flow: fake_flow())
    monkeypatch.setattr(cli, "launch", lambda profile, tracing=False, **kw: _Session())
    monkeypatch.setattr(cli, "PageCollector", _Collector)
    monkeypatch.setattr(cli, "ensure_login", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        cli, "run_flow",
        lambda *args, **kwargs: FlowResult(
            "smoke", "dev", "pass", "now", 1, "smoke.yaml",
            [StepResult("打开", "pass", 1)], screenshots=list(shots),
        ),
    )
    monkeypatch.setattr(cli, "write_report", lambda project, result: Path("report.json"))
    monkeypatch.setattr(cli, "close", lambda *args, **kwargs: None)

    assert cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1"]) == 0
    out = capsys.readouterr().out
    assert "[截图] 首页：C:/tmp/01-shot.png" in out

    assert cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["screenshots"] == shots


def test_run_failure_captures_diagnostics_and_returns_1(cli_project, monkeypatch, capsys):
    captured = {}
    monkeypatch.setattr(cli, "load_browser_config", lambda project: fake_config())
    monkeypatch.setattr(cli, "load_flow", lambda project, flow: fake_flow())
    monkeypatch.setattr(cli, "launch", lambda profile, tracing=False, **kw: _Session())
    monkeypatch.setattr(cli, "PageCollector", _Collector)
    monkeypatch.setattr(cli, "ensure_login", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        cli, "run_flow",
        lambda *args, **kwargs: FlowResult("smoke", "dev", "fail", "now", 1, "smoke.yaml", [StepResult("断言", "fail", 1, "x")]),
    )
    monkeypatch.setattr(cli, "capture", lambda *args, **kwargs: captured.setdefault("artifacts", Path("artifacts")))
    monkeypatch.setattr(cli, "write_report", lambda project, result: Path("report.json"))
    monkeypatch.setattr(cli, "close", lambda *args, **kwargs: None)
    assert cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1"]) == 1
    assert "artifacts" in captured


def _patch_resume(monkeypatch, saved, project):
    monkeypatch.setattr(cli, "resolve_project", lambda explicit=None: project)
    monkeypatch.setattr(cli, "load_browser_config", lambda project: fake_config())
    monkeypatch.setattr(cli, "load_flow", lambda project, flow: fake_flow())
    monkeypatch.setattr(cli, "launch", lambda profile, tracing=False, **kw: _Session())
    monkeypatch.setattr(cli, "PageCollector", _Collector)
    monkeypatch.setattr(cli, "ensure_login", lambda *args, **kwargs: True)
    monkeypatch.setattr(cli, "flow_fingerprint", lambda path: "fh")
    monkeypatch.setattr(cli, "seed_fingerprint", lambda values: "sh")
    monkeypatch.setattr(cli, "state_path", lambda *args: Path("state.json"))
    monkeypatch.setattr(cli, "load_state", lambda *args, **kwargs: saved)
    monkeypatch.setattr(cli, "clear_state", lambda path: None)
    monkeypatch.setattr(cli, "write_report", lambda project, result: Path("report.json"))
    monkeypatch.setattr(cli, "close", lambda *args, **kwargs: None)


def test_run_resume_skips_saved_steps_and_passes_them_as_carried(monkeypatch, project):
    seen = {}
    _patch_resume(monkeypatch, {"completed": 2, "produced": {"out_no": "WO9"}}, project)
    monkeypatch.setattr(
        cli, "run_flow",
        lambda *args, **kwargs: (
            seen.update(
                variables=args[3],
                skip=kwargs.get("skip_steps"),
                carried=kwargs.get("carried"),
            )
            or FlowResult("smoke", "dev", "pass", "now", 1, "smoke.yaml", [StepResult("打开", "pass", 1)])
        ),
    )
    assert cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1", "--resume"]) == 0
    assert seen["skip"] == 2
    assert seen["carried"] == {"out_no": "WO9"}
    assert seen["variables"]["out_no"] == "WO9"


def test_run_resume_without_state_starts_from_scratch(monkeypatch, capsys, project):
    seen = {}
    _patch_resume(monkeypatch, None, project)
    monkeypatch.setattr(
        cli, "run_flow",
        lambda *args, **kwargs: (
            seen.update(skip=kwargs.get("skip_steps"), carried=kwargs.get("carried"))
            or FlowResult("smoke", "dev", "pass", "now", 1, "smoke.yaml", [StepResult("打开", "pass", 1)])
        ),
    )
    assert cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1", "--resume"]) == 0
    assert seen == {"skip": 0, "carried": None}
    assert "没有匹配的断点" in capsys.readouterr().out


def test_run_failure_saves_checkpoint_from_each_step(monkeypatch, project):
    saved = []
    _patch_resume(monkeypatch, None, project)
    monkeypatch.setattr(cli, "save_state", lambda path, **kwargs: saved.append(kwargs))

    def fake_run(*args, **kwargs):
        kwargs["checkpoint"](2, {"out_no": "WO9"})
        return FlowResult("smoke", "dev", "fail", "now", 1, "smoke.yaml", [StepResult("打开", "fail", 1)])

    monkeypatch.setattr(cli, "run_flow", fake_run)
    assert cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1"]) == 1
    assert saved[-1]["completed"] == 2
    assert saved[-1]["produced"] == {"out_no": "WO9"}
    assert saved[-1]["screenshots"] == []


def test_run_resume_carries_screenshots_from_state(monkeypatch, project):
    shots = [{"path": "C:/tmp/01.png", "title": "前置结果", "kind": "key"}]
    _patch_resume(monkeypatch, {"completed": 1, "produced": {}, "screenshots": shots}, project)
    seen = {}

    def fake_run(*args, **kwargs):
        seen["shots"] = kwargs["evidence"].shots
        return FlowResult(
            "smoke", "dev", "pass", "now", 1, "smoke.yaml",
            [StepResult("打开", "pass", 1)], screenshots=list(kwargs["evidence"].shots),
        )

    monkeypatch.setattr(cli, "run_flow", fake_run)
    assert cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1", "--resume"]) == 0
    assert seen["shots"] == shots


def test_undeclared_placeholder_is_config_error_before_launch(cli_project, monkeypatch):
    path = cli_project.assets / "browser" / "flows" / "smoke.yaml"
    path.write_text(
        path.read_text(encoding="utf-8") + "  - name: 断言\n    expect_url: {contains: \"${NOT_DEFINED}\"}\n",
        encoding="utf-8",
    )
    launched = []
    monkeypatch.setattr(cli, "launch", lambda *args, **kwargs: launched.append(1))
    assert cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1"]) == 2
    assert launched == []


def test_trace_dir_failure_still_closes_browser(cli_project, monkeypatch, tmp_path):
    closed = []
    monkeypatch.setattr(cli, "launch", lambda profile, tracing=False, **kw: _Session())
    monkeypatch.setattr(cli, "PageCollector", _Collector)
    monkeypatch.setattr(cli, "close", lambda *args, **kwargs: closed.append(1))
    monkeypatch.setattr(
        cli, "run_flow",
        lambda *args, **kwargs: FlowResult("smoke", "dev", "pass", "now", 1, "smoke.yaml", [StepResult("打开", "pass", 1)]),
    )
    monkeypatch.setattr(cli, "ensure_login", lambda *args, **kwargs: True)
    real_mkdir = Path.mkdir

    def failing_mkdir(self, *args, **kwargs):
        if "traces" in self.parts:
            raise OSError("denied")
        return real_mkdir(self, *args, **kwargs)

    monkeypatch.setattr(Path, "mkdir", failing_mkdir)
    code = cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1", "--trace"])
    assert closed == [1]
    assert code == 0


def _patch_pass_or_fail(monkeypatch, project, result="pass"):
    monkeypatch.setattr(cli, "resolve_project", lambda explicit=None: project)
    monkeypatch.setattr(cli, "load_browser_config", lambda project: fake_config())
    monkeypatch.setattr(cli, "load_flow", lambda project, flow: fake_flow())
    monkeypatch.setattr(cli, "launch", lambda profile, tracing=False, **kw: _Session())
    monkeypatch.setattr(cli, "PageCollector", _Collector)
    monkeypatch.setattr(cli, "ensure_login", lambda *args, **kwargs: True)
    monkeypatch.setattr(
        cli, "run_flow",
        lambda *args, **kwargs: FlowResult("smoke", "dev", result, "now", 1, "smoke.yaml", [StepResult("打开", result, 1)]),
    )
    monkeypatch.setattr(cli, "write_report", lambda project, res: Path("report.json"))


def test_trace_is_discarded_after_pass(monkeypatch, project):
    _patch_pass_or_fail(monkeypatch, project, result="pass")

    def fake_close(session, trace_path=None):
        assert trace_path is not None
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        trace_path.write_bytes(b"trace")

    monkeypatch.setattr(cli, "close", fake_close)
    code = cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1", "--trace"])
    assert code == 0
    assert list((project.workspace / "browser" / "traces").glob("*.zip")) == []


def test_trace_kept_only_inside_artifact_package_on_failure(monkeypatch, project):
    _patch_pass_or_fail(monkeypatch, project, result="fail")
    package = project.workspace / "browser" / "artifacts" / "pkg"

    def fake_capture(*args, **kwargs):
        package.mkdir(parents=True, exist_ok=True)
        return package

    def fake_close(session, trace_path=None):
        assert trace_path is not None
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        trace_path.write_bytes(b"trace")

    monkeypatch.setattr(cli, "capture", fake_capture)
    monkeypatch.setattr(cli, "close", fake_close)
    code = cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1", "--trace"])
    assert code == 1
    assert (package / "trace.zip").read_bytes() == b"trace"
    assert list((project.workspace / "browser" / "traces").glob("*.zip")) == []


def test_run_prunes_stale_artifacts_before_running(monkeypatch, project):
    _patch_pass_or_fail(monkeypatch, project, result="pass")
    monkeypatch.setattr(cli, "close", lambda *args, **kwargs: None)
    stale = project.workspace / "browser" / "artifacts" / "old" / "failure.png"
    stale.parent.mkdir(parents=True)
    stale.write_text("x", encoding="utf-8")
    stamp = time.time() - 8 * 86400
    os.utime(stale.parent, (stamp, stamp))

    code = cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1"])
    assert code == 0
    assert not stale.parent.exists()


def test_pass_run_removes_earlier_diagnostics_of_same_flow(monkeypatch, project):
    _patch_pass_or_fail(monkeypatch, project, result="pass")
    monkeypatch.setattr(cli, "close", lambda *args, **kwargs: None)
    same = project.workspace / "browser" / "artifacts" / "smoke-20260101-000000-000" / "failure.png"
    same.parent.mkdir(parents=True)
    same.write_text("x", encoding="utf-8")
    other = project.workspace / "browser" / "artifacts" / "other-20260101-000000-000" / "failure.png"
    other.parent.mkdir(parents=True)
    other.write_text("x", encoding="utf-8")

    code = cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1"])

    assert code == 0
    assert not same.parent.exists()
    assert other.parent.exists()


def test_clean_command_removes_runtime_artifacts_and_profile_cache(cli_project, capsys):
    workspace = cli_project.workspace
    old = workspace / "browser" / "artifacts" / "old" / "failure.png"
    old.parent.mkdir(parents=True)
    old.write_text("x", encoding="utf-8")
    stamp = time.time() - 8 * 86400
    os.utime(old.parent, (stamp, stamp))
    fresh = workspace / "browser" / "artifacts" / "fresh" / "failure.png"
    fresh.parent.mkdir(parents=True)
    fresh.write_text("x", encoding="utf-8")
    probe = workspace / "browser" / "probes" / "snap" / "page.png"
    probe.parent.mkdir(parents=True)
    probe.write_text("x", encoding="utf-8")
    cache = workspace / "browser" / "profiles" / "dev" / "Default" / "Cache" / "data_0"
    cache.parent.mkdir(parents=True)
    cache.write_text("x" * 1024, encoding="utf-8")

    assert cli.main(["clean", "--project", "demo"]) == 0

    assert not old.parent.exists()
    assert not fresh.parent.exists()
    assert not probe.parent.exists()
    assert not cache.parent.exists()
    assert "清理" in capsys.readouterr().out


def test_diagnose_shows_most_recent_across_flows(cli_project):
    import os

    root = cli_project.workspace / "browser" / "artifacts"
    old = root / "zzz-flow-1"
    new = root / "aaa-flow-2"
    old.mkdir(parents=True)
    new.mkdir(parents=True)
    (old / "diagnosis.md").write_text("OLD", encoding="utf-8")
    (new / "diagnosis.md").write_text("NEW", encoding="utf-8")
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))
    import io, contextlib

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert cli.main(["diagnose", "--project", "demo"]) == 0
    assert "NEW" in buf.getvalue() and "OLD" not in buf.getvalue()


def _patch_run(monkeypatch, project, session, launched, result="pass"):
    monkeypatch.setattr(cli, "resolve_project", lambda explicit=None: project)
    monkeypatch.setattr(cli, "load_browser_config", lambda project: fake_config())
    monkeypatch.setattr(cli, "load_flow", lambda project, flow: fake_flow())
    monkeypatch.setattr(cli, "launch", lambda **kw: launched.append(kw) or session)
    monkeypatch.setattr(cli, "PageCollector", _Collector)
    monkeypatch.setattr(cli, "ensure_login", lambda *args, **kwargs: True)
    steps = [StepResult("断言", result, 1)]
    monkeypatch.setattr(
        cli, "run_flow",
        lambda *a, **k: FlowResult("smoke", "dev", result, "now", 1, "smoke.yaml", steps),
    )
    monkeypatch.setattr(cli, "write_report", lambda project, res: Path("report.json"))
    monkeypatch.setattr(cli, "close", lambda *args, **kwargs: None)


def test_run_uses_resident_browser_by_default(monkeypatch, project):
    launched = []
    _patch_run(monkeypatch, project, _Session(), launched)
    assert cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1"]) == 0
    assert launched[0]["resident"] is True
    assert launched[0]["headless"] is True


def test_headed_runs_one_shot_visible_window(monkeypatch, project):
    launched = []
    _patch_run(monkeypatch, project, _Session(), launched)
    cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1", "--headed"])
    assert launched[0]["resident"] is False
    assert launched[0]["headless"] is False


def test_watch_runs_one_shot_headed_and_passes_controller(monkeypatch, project):
    launched = []
    _patch_run(monkeypatch, project, _Session(), launched)
    attached = []
    paced = []

    class FakeWatch:
        def __init__(self, page):
            self.page = page
            self.finished = []
            self.waited = 0

        def attach(self):
            attached.append(self.page)

        def hide(self):
            pass

        def finish(self, label):
            self.finished.append(label)

        def wait_close(self):
            self.waited += 1

    def fake_run_flow(*args, **kwargs):
        paced.append(kwargs.get("pacer"))
        return FlowResult(
            "smoke", "dev", "pass", "now", 1, "smoke.yaml", [StepResult("打开", "pass", 1)]
        )

    monkeypatch.setattr(cli, "WatchController", FakeWatch)
    monkeypatch.setattr(cli, "run_flow", fake_run_flow)

    code = cli.main(
        ["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1", "--watch"]
    )

    assert code == 0
    assert launched[0]["resident"] is False
    assert launched[0]["headless"] is False
    assert attached and isinstance(paced[0], FakeWatch)
    assert paced[0].finished == ["演示结束 · 通过"]
    assert paced[0].waited == 1


def test_watch_failure_keeps_browser_open_with_failure_state(monkeypatch, project):
    launched = []
    _patch_run(monkeypatch, project, _Session(), launched, result="fail")
    monkeypatch.setattr(cli, "capture", lambda *args, **kwargs: Path("artifacts"))
    watched = []

    class FakeWatch:
        def __init__(self, page):
            self.finished = []
            self.waited = 0

        def attach(self):
            pass

        def hide(self):
            pass

        def finish(self, label):
            self.finished.append(label)

        def wait_close(self):
            self.waited += 1

    monkeypatch.setattr(cli, "WatchController", lambda page: watched.append(FakeWatch(page)) or watched[-1])

    code = cli.main(
        ["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1", "--watch"]
    )

    assert code == 1
    assert watched[0].finished == ["演示结束 · 失败"]
    assert watched[0].waited == 1


def test_watch_wins_over_headless_flag(monkeypatch, project):
    launched = []
    _patch_run(monkeypatch, project, _Session(), launched)

    class FakeWatch:
        def __init__(self, page):
            pass

        def attach(self):
            pass

        def finish(self, label):
            pass

        def wait_close(self):
            pass

    monkeypatch.setattr(cli, "WatchController", FakeWatch)
    cli.main(
        [
            "run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1",
            "--watch", "--headless",
        ]
    )
    assert launched[0]["headless"] is False
    assert launched[0]["resident"] is False


def test_browser_closed_mid_run_is_env_error_without_diagnostics(monkeypatch, capsys, project):
    class Lost(_Session):
        disconnected = True

    launched = []
    _patch_run(monkeypatch, project, Lost(), launched, result="fail")
    monkeypatch.setattr(cli, "capture", lambda *a, **k: pytest.fail("浏览器已关闭，不应生成诊断包"))
    code = cli.main(["run", "--project", "demo", "--flow", "smoke", "--var", "order_no=A1"])
    assert code == 4
    assert "被关闭" in capsys.readouterr().out


def test_stop_without_resident_browser(cli_project, capsys):
    assert cli.main(["stop", "--project", "demo"]) == 0
    assert "没有运行中的常驻浏览器" in capsys.readouterr().out


def test_missing_browser_variables_ignores_login_steps_builtins(project):
    (project.local / "personal.yaml").write_text("USER: u\n", encoding="utf-8")
    assert cli._missing_browser_variables(project) == []


def test_missing_browser_variables_ignores_yaml_comments(project):
    browser_yaml = project.assets / "browser" / "browser.yaml"
    browser_yaml.write_text(
        "# 旧变量 ${OLD_VAR} 已废弃\n" + browser_yaml.read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    assert cli._missing_browser_variables(project) == []


def test_cli_run_writes_display_problems_to_diagnosis(cli_project, fixture_url, capsys):
    from runtime.browser.driver import find_chrome

    if not find_chrome():
        pytest.skip("系统 Chrome 不可用")

    (cli_project.assets / "browser" / "browser.yaml").write_text(
        "version: 1\nproject: demo\nenvs:\n  dev:\n    base_url: ${WEB}\n"
        "defaults:\n  env: dev\n  timeout_ms: 1200\n  headless: true\n  resident: false\n",
        encoding="utf-8",
    )
    (cli_project.assets / "browser" / "flows" / "display.yaml").write_text(
        """version: 1
flow: display
description: 显示检查
env: dev
steps:
  - name: 打开
    goto: ${BASE_URL}/display.html
  - name: 显示检查
    expect_display:
      locator: {testid: missing}
      fields: [客户名称]
    timeout: 800
""",
        encoding="utf-8",
    )
    (cli_project.local / ".env").write_text(f"WEB={fixture_url}\n", encoding="utf-8")

    assert cli.main(["run", "--project", "demo", "--flow", "display", "--env", "dev"]) == 1
    diagnosis = sorted((cli_project.workspace / "browser" / "artifacts").glob("*/diagnosis.md"))[-1]
    text = diagnosis.read_text(encoding="utf-8")
    assert "## 显示问题" in text and "客户名称" in text


def test_cli_run_writes_layout_problems_to_diagnosis(cli_project, fixture_url, capsys):
    from runtime.browser.driver import find_chrome

    if not find_chrome():
        pytest.skip("系统 Chrome 不可用")

    (cli_project.assets / "browser" / "browser.yaml").write_text(
        "version: 1\nproject: demo\nenvs:\n  dev:\n    base_url: ${WEB}\n"
        "defaults:\n  env: dev\n  timeout_ms: 1200\n  headless: true\n  resident: false\n",
        encoding="utf-8",
    )
    (cli_project.assets / "browser" / "flows" / "layout.yaml").write_text(
        """version: 1
flow: layout
description: 布局检查
env: dev
steps:
  - name: 打开
    goto: ${BASE_URL}/layout.html
  - name: 布局检查
    expect_layout:
      locator: {testid: overlap}
    timeout: 800
""",
        encoding="utf-8",
    )
    (cli_project.local / ".env").write_text(f"WEB={fixture_url}\n", encoding="utf-8")

    assert cli.main(["run", "--project", "demo", "--flow", "layout", "--env", "dev"]) == 1
    diagnosis = sorted((cli_project.workspace / "browser" / "artifacts").glob("*/diagnosis.md"))[-1]
    text = diagnosis.read_text(encoding="utf-8")
    assert "## 布局问题" in text and "控件重叠" in text and "主要操作" in text


def test_clean_all_covers_multiple_workspaces(tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    first = home / "projects" / "github.com" / "demo" / "repo" / "workspaces" / "ws1"
    second = home / "projects" / "other" / "workspaces" / "ws2"
    for workspace in (first, second):
        package = workspace / "browser" / "artifacts" / "smoke-1" / "failure.png"
        package.parent.mkdir(parents=True)
        package.write_text("x", encoding="utf-8")

    assert cli.main(["clean", "--all"]) == 0

    assert not list((first / "browser" / "artifacts").iterdir())
    assert not list((second / "browser" / "artifacts").iterdir())
    assert "诊断包 2" in capsys.readouterr().out
