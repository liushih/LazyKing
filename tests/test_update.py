import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from scripts import update
from scripts.update import (
    Version,
    cache_is_fresh,
    cache_path,
    is_newer,
    parse_version,
    read_cache,
    write_cache,
)


@pytest.fixture(autouse=True)
def data_home(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path))
    return tmp_path


def _write_plugin(root: Path, version="1.4.0", **extra):
    path = root / ".claude-plugin" / "plugin.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": version, **extra}), encoding="utf-8")


@pytest.fixture
def tools(tmp_path):
    root = tmp_path / "tools"
    _write_plugin(root)
    (root / "scripts").mkdir(parents=True)
    (root / "scripts" / "install.py").write_text("", encoding="utf-8")
    (root / "requirements.txt").write_text("", encoding="utf-8")
    return root


def _write_config(home, text):
    (home / "config.yaml").write_text(text, encoding="utf-8")


def _no_network(source):
    raise AssertionError("network")


def _completed(command, stdout="", returncode=0, stderr=""):
    return subprocess.CompletedProcess(command, returncode, stdout, stderr)


def test_parse_version_accepts_v_prefix():
    assert parse_version("v1.4.0") == Version(1, 4, 0)


def test_is_newer_compares_numerically():
    assert is_newer("1.9.0", "1.10.0") is True
    assert is_newer("1.10.0", "1.9.0") is False


def test_cache_round_trip(data_home):
    now = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)
    write_cache("1.5.0", "abc1234", now)
    assert cache_path() == data_home / ".update-check.json"
    cache = read_cache()
    assert cache["latest_version"] == "1.5.0"
    assert cache_is_fresh(cache, now + timedelta(hours=1), 24) is True
    assert cache_is_fresh(cache, now + timedelta(hours=25), 24) is False


def test_load_settings_reads_data_home_config(data_home):
    _write_config(
        data_home,
        "tools_dir: /tools\n"
        "data_tools:\n"
        "  source: https://example.com/fork.git\n"
        "  update_check: false\n"
        "  check_interval_hours: 12\n"
        "  failure_cooldown_minutes: 5\n",
    )
    assert update.load_settings() == {
        "source": "https://example.com/fork.git",
        "update_check": False,
        "check_interval_hours": 12,
        "failure_cooldown_minutes": 5,
    }


def test_load_settings_defaults_when_config_missing(data_home):
    settings = update.load_settings()
    assert settings["source"] == update.DEFAULT_SOURCE
    assert settings["update_check"] is True
    assert settings["check_interval_hours"] == update.DEFAULT_INTERVAL_HOURS
    assert settings["failure_cooldown_minutes"] == update.DEFAULT_FAILURE_COOLDOWN_MINUTES


def test_read_local_version_reads_plugin_json(tools):
    _write_plugin(tools, "1.4.0")
    assert update.read_local_version(tools)["version"] == "1.4.0"


def test_read_local_version_missing_or_invalid_returns_empty(tmp_path):
    root = tmp_path / "tools"
    assert update.read_local_version(root) == {}

    plugin = root / ".claude-plugin" / "plugin.json"
    plugin.parent.mkdir(parents=True)
    plugin.write_text("not json", encoding="utf-8")
    assert update.read_local_version(root) == {}

    plugin.write_bytes(b"\xff\xfe\x00")
    assert update.read_local_version(root) == {}

    plugin.write_text('{"name": "x"}', encoding="utf-8")
    assert update.read_local_version(root) == {}

    plugin.write_text("[]", encoding="utf-8")
    assert update.read_local_version(root) == {}


def test_check_update_reports_new_tag(tools, monkeypatch):
    monkeypatch.setattr(
        update,
        "remote_versions",
        lambda source: [Version(1, 4, 0), Version(1, 5, 0)],
    )
    monkeypatch.setattr(update, "remote_head", lambda source: None)
    result = update.check_update(tools, source="https://example.com/repo.git")
    assert result.available is True
    assert "v1.5.0" in result.message
    assert "update.ps1" in result.message
    assert "data-tools/update.ps1" not in result.message
    assert cache_path().exists()
    assert read_cache()["latest_version"] == "1.5.0"


def test_check_update_uses_fresh_cache_without_network(tools, monkeypatch):
    now = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)
    write_cache("1.5.0", None, now)
    monkeypatch.setattr(update, "remote_versions", _no_network)
    result = update.check_update(tools, source="https://example.com/repo.git", now=now)
    assert result.available is True


def test_check_update_swallows_network_error(tools, monkeypatch):
    def failing(source):
        raise update.UpdateError("offline")

    monkeypatch.setattr(update, "remote_versions", failing)
    result = update.check_update(tools, source="https://example.com/repo.git")
    assert result.available is False
    assert read_cache()["failed"] is True


def test_check_update_uses_commit_when_no_tags(tools, monkeypatch):
    _write_plugin(tools, "1.4.0", source_commit="aaa1111")
    monkeypatch.setattr(update, "remote_versions", lambda source: [])
    monkeypatch.setattr(update, "remote_head", lambda source: "bbb2222")
    result = update.check_update(tools, source="https://example.com/repo.git")
    assert result.available is True
    assert "main@bbb2222" in result.message
    assert "update.ps1" in result.message


def test_check_update_uses_git_head_when_manifest_has_no_source_commit(tmp_path, monkeypatch, data_home):
    root = tmp_path / "tools"
    _write_plugin(root, "1.4.0")
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(root), "config", "user.email", "test@example.com"],
        check=True, capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(root), "config", "user.name", "test"],
        check=True, capture_output=True,
    )
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(root), "commit", "-q", "-m", "init"],
        check=True, capture_output=True,
    )
    head = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--short", "HEAD"],
        check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout.strip()
    remote_head = "deadbee" if head != "deadbee" else "beef123"
    monkeypatch.setattr(update, "remote_versions", lambda source: [])
    monkeypatch.setattr(update, "remote_head", lambda source: remote_head)
    result = update.check_update(root, source="https://example.com/repo.git")
    assert result.available is True
    assert f"main@{remote_head}" in result.message


def test_cli_check_returns_10_when_update_available(tools, monkeypatch):
    monkeypatch.setattr(
        update,
        "check_update",
        lambda tools_dir, source=None, now=None: update.CheckResult(
            True, "1.4.0", "1.5.0", "有新版本"
        ),
    )
    assert update.main(["--tools-dir", str(tools), "--check", "--quiet"]) == 10


def test_cli_rejects_removed_project_dir_flag(tools):
    with pytest.raises(SystemExit) as exc:
        update.main(["--project-dir", str(tools), "--check"])
    assert exc.value.code == 2


def test_check_update_missing_manifest_is_unavailable(tmp_path, monkeypatch):
    monkeypatch.setattr(update, "remote_versions", _no_network)
    result = update.check_update(tmp_path / "tools", source="https://example.com/repo.git")
    assert result.available is False
    assert result.message
    assert "plugin.json" in result.message


def test_check_update_invalid_local_version_is_unavailable(tools, monkeypatch):
    _write_plugin(tools, "latest")
    monkeypatch.setattr(update, "remote_versions", _no_network)
    result = update.check_update(tools, source="https://example.com/repo.git")
    assert result.available is False
    assert "version" in result.message


# Carried ruling: check_update must stay total on missing/invalid local data,
# and settings from malformed config.yaml must be coerced, not crash or disable the cache.


def test_check_update_quoted_interval_hours_uses_cache(tools, data_home, monkeypatch):
    _write_config(data_home, 'data_tools:\n  check_interval_hours: "24"\n')
    now = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)
    write_cache("1.5.0", None, now)
    monkeypatch.setattr(update, "remote_versions", _no_network)
    result = update.check_update(tools, source="https://example.com/repo.git", now=now)
    assert result.available is True


def test_check_update_invalid_interval_hours_falls_back(tools, data_home, monkeypatch):
    _write_config(data_home, "data_tools:\n  check_interval_hours: not-a-number\n")
    now = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)
    write_cache("1.5.0", None, now - timedelta(hours=1))
    monkeypatch.setattr(update, "remote_versions", _no_network)
    result = update.check_update(tools, source="https://example.com/repo.git", now=now)
    assert result.available is True


def test_check_update_coerces_quoted_update_check_false(tools, data_home, monkeypatch):
    _write_config(data_home, 'data_tools:\n  update_check: "false"\n')
    monkeypatch.setattr(update, "remote_versions", _no_network)
    result = update.check_update(tools, source="https://example.com/repo.git")
    assert result.available is False
    assert "禁用" in result.message


def test_remote_versions_parses_tags(monkeypatch):
    output = (
        "1111111\trefs/tags/v1.4.0\n"
        "2222222\trefs/tags/v1.5.0\n"
        "3333333\trefs/tags/not-a-version\n"
    )
    commands = []
    timeouts = []

    def fake_run(command, **kwargs):
        commands.append(command)
        timeouts.append(kwargs.get("timeout"))
        return _completed(command, output)

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert update.remote_versions("https://example.com/repo.git") == [
        Version(1, 4, 0),
        Version(1, 5, 0),
    ]
    assert commands[0][:2] == ["git", "ls-remote"]
    assert "--tags" in commands[0]
    assert "--refs" in commands[0]
    assert timeouts[0] == 5


def test_ls_remote_disables_interactive_prompt(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen.update(kwargs)
        return _completed(command, "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    update.remote_versions("https://example.com/repo.git")
    assert seen["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert seen["stdin"] is subprocess.DEVNULL


def test_remote_head_returns_short_sha(monkeypatch):
    output = "abcdef1234567890abcdef1234567890abcdef12\trefs/heads/main\n"

    def fake_run(command, **kwargs):
        return _completed(command, output)

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert update.remote_head("https://example.com/repo.git") == "abcdef1"


def test_remote_versions_raises_update_error_on_failure(monkeypatch):
    def fake_run(command, **kwargs):
        return _completed(command, "", returncode=128, stderr="boom")

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(update.UpdateError):
        update.remote_versions("https://example.com/repo.git")


# Review fixes: short-SHA prefix matching, retry after failure, totality and no credential leaks.


@pytest.mark.parametrize(
    "local_commit",
    ["abcdef1234567890abcdef1234567890abcdef12", "abcde"],
)
def test_check_update_matches_commit_by_prefix(tools, monkeypatch, local_commit):
    _write_plugin(tools, "1.4.0", source_commit=local_commit)
    monkeypatch.setattr(update, "remote_versions", lambda source: [])
    monkeypatch.setattr(update, "remote_head", lambda source: "abcdef1")
    result = update.check_update(tools, source="https://example.com/repo.git")
    assert result.available is False


def test_check_update_unknown_local_commit_does_not_report_update(tools, monkeypatch):
    _write_plugin(tools, "1.4.0", source_commit="unknown")
    monkeypatch.setattr(update, "remote_versions", lambda source: [])
    monkeypatch.setattr(update, "remote_head", lambda source: "bbb2222")
    result = update.check_update(tools, source="https://example.com/repo.git")
    assert result.available is False


def test_cache_is_fresh_uses_failure_cooldown():
    now = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)
    write_cache(None, None, now, failed=True)
    cache = read_cache()
    assert cache["failed"] is True
    assert cache_is_fresh(cache, now + timedelta(minutes=5), 24) is True
    assert cache_is_fresh(cache, now + timedelta(minutes=20), 24) is False


def test_check_update_retries_after_failure_cooldown(tools, monkeypatch):
    calls = []

    def failing(source):
        calls.append(source)
        raise update.UpdateError("offline")

    monkeypatch.setattr(update, "remote_versions", failing)
    now = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)
    first = update.check_update(tools, source="https://example.com/repo.git", now=now)
    second = update.check_update(
        tools, source="https://example.com/repo.git", now=now + timedelta(minutes=5)
    )
    assert first.available is False
    assert second.available is False
    assert len(calls) == 1
    assert read_cache()["failed"] is True

    third = update.check_update(
        tools, source="https://example.com/repo.git", now=now + timedelta(minutes=20)
    )
    assert third.available is False
    assert len(calls) == 2


def test_check_update_failure_cooldown_is_configurable(tools, data_home, monkeypatch):
    _write_config(data_home, "data_tools:\n  failure_cooldown_minutes: 2\n")
    calls = []

    def failing(source):
        calls.append(source)
        raise update.UpdateError("offline")

    monkeypatch.setattr(update, "remote_versions", failing)
    now = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)
    update.check_update(tools, source="https://example.com/repo.git", now=now)
    update.check_update(
        tools, source="https://example.com/repo.git", now=now + timedelta(minutes=1)
    )
    assert len(calls) == 1
    update.check_update(
        tools, source="https://example.com/repo.git", now=now + timedelta(minutes=3)
    )
    assert len(calls) == 2


def test_check_update_failure_message_does_not_leak_credentials(tools, monkeypatch):
    secret = "https://user:token@example.com/repo.git"  # noqa: secrets

    def failing(source):
        raise update.UpdateError(f"fatal: could not read from {secret}")

    monkeypatch.setattr(update, "remote_versions", failing)
    result = update.check_update(tools, source=secret)
    assert result.available is False
    assert "token" not in result.message
    assert "user" not in result.message


def test_check_update_survives_cache_write_failure(tools, monkeypatch):
    monkeypatch.setattr(update, "remote_versions", lambda source: [Version(1, 5, 0)])

    def failing_write(*args, **kwargs):
        raise OSError("read-only")

    monkeypatch.setattr(update, "write_cache", failing_write)
    result = update.check_update(tools, source="https://example.com/repo.git")
    assert result.available is True


def test_check_update_survives_undecodable_local_files(tools, data_home, monkeypatch):
    (tools / ".claude-plugin" / "plugin.json").write_bytes(b"\xff\xfe\x00")
    (data_home / "config.yaml").write_bytes(b"\xff\xfe\x00")
    monkeypatch.setattr(update, "remote_versions", _no_network)
    result = update.check_update(tools, source="https://example.com/repo.git")
    assert result.available is False


def test_apply_update_requires_tools_dir_with_plugin_manifest(tmp_path, monkeypatch):
    def fake_run(cmd, **kwargs):
        raise AssertionError("git 不应执行")

    monkeypatch.setattr(update.subprocess, "run", fake_run)
    with pytest.raises(update.UpdateError, match="plugin.json"):
        update.apply_update(tmp_path / "missing", source="https://example.com/repo.git")
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(update.UpdateError, match="plugin.json"):
        update.apply_update(empty, source="https://example.com/repo.git")


def test_apply_update_pulls_installs_deps_and_refreshes_global_entries(
    tools, data_home, monkeypatch, capsys
):
    write_cache("1.5.0", None, datetime.now(timezone.utc))
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if cmd[:3] == ["git", "-C", str(tools)] and "pull" in cmd:
            _write_plugin(tools, "1.5.0")
        return _completed(cmd)

    monkeypatch.setattr(update.subprocess, "run", fake_run)
    assert update.apply_update(tools, source="https://example.com/repo.git") == 0

    assert len(calls) == 3
    pull_cmd, pull_kwargs = calls[0]
    assert pull_cmd == ["git", "-C", str(tools), "pull", "--ff-only"]
    assert pull_kwargs["timeout"] == update.GIT_CLONE_TIMEOUT_SECONDS
    pip_cmd, pip_kwargs = calls[1]
    assert pip_cmd == [
        sys.executable,
        "-m",
        "pip",
        "install",
        "-q",
        "-r",
        str(tools / "requirements.txt"),
    ]
    assert pip_kwargs["check"] is False
    install_cmd, install_kwargs = calls[2]
    assert install_cmd == [
        sys.executable,
        str(tools / "scripts" / "install.py"),
        "--target",
        "all",
        "--tools-dir",
        str(tools),
    ]
    assert install_kwargs["check"] is False
    assert not cache_path().exists()
    assert "已更新到 v1.5.0；全局技能入口已刷新。" in capsys.readouterr().out


def test_apply_update_pull_failure_uses_fixed_message_and_hides_stderr(tools, monkeypatch):
    secret = "https://user:token@example.com/repo.git"  # noqa: secrets
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return _completed(cmd, returncode=128, stderr=f"fatal: could not read from {secret}")

    monkeypatch.setattr(update.subprocess, "run", fake_run)
    with pytest.raises(update.UpdateError) as exc:
        update.apply_update(tools, source="https://example.com/repo.git")
    message = str(exc.value)
    assert message == "更新工具失败：请确认工具目录是 git clone 且能正常拉取，或手动 git pull"
    assert "token" not in message
    assert "example.com" not in message
    assert len(calls) == 1


def test_apply_update_pull_timeout(tools, monkeypatch):
    def fake_run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 1))

    monkeypatch.setattr(update.subprocess, "run", fake_run)
    with pytest.raises(update.UpdateError, match="超时"):
        update.apply_update(tools, source="https://example.com/repo.git")


def test_apply_update_same_version_still_refreshes_and_returns_0(tools, monkeypatch, capsys):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return _completed(cmd)

    monkeypatch.setattr(update.subprocess, "run", fake_run)
    assert update.apply_update(tools, source="https://example.com/repo.git") == 0
    assert len(calls) == 3
    assert "已更新到 v1.4.0；全局技能入口已刷新。" in capsys.readouterr().out


REFRESH_FAILURE_MESSAGE = "更新完成，但安装依赖或刷新全局技能入口失败；请查看上方输出后重试。"


@pytest.mark.parametrize("failing_stage", ["pip", "install"])
def test_apply_update_raises_when_dependency_install_or_refresh_fails(
    tools, monkeypatch, capsys, failing_stage
):
    write_cache("1.5.0", None, datetime.now(timezone.utc))
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[:2] == ["git", "-C"]:
            return _completed(cmd)
        if failing_stage == "pip" and "-m" in cmd:
            return _completed(
                cmd, returncode=1, stderr="pip boom https://user:token@example.com/x"
            )
        if failing_stage == "install" and any("install.py" in part for part in cmd):
            return _completed(cmd, returncode=1, stderr="install boom")
        return _completed(cmd)

    monkeypatch.setattr(update.subprocess, "run", fake_run)
    with pytest.raises(update.UpdateError) as exc:
        update.apply_update(tools, source="https://example.com/repo.git")
    message = str(exc.value)
    assert message == REFRESH_FAILURE_MESSAGE
    assert "token" not in message
    assert "example.com" not in message
    out = capsys.readouterr().out
    assert "已更新到" not in out
    assert "全局技能入口已刷新" not in out
    assert cache_path().exists()
    assert read_cache()["latest_version"] == "1.5.0"
    assert len(calls) == (2 if failing_stage == "pip" else 3)


def test_apply_update_rejects_invalid_manifest_after_pull(tools, monkeypatch):
    def fake_run(cmd, **kwargs):
        if cmd[:2] == ["git", "-C"]:
            (tools / ".claude-plugin" / "plugin.json").write_text("bad", encoding="utf-8")
        return _completed(cmd)

    monkeypatch.setattr(update.subprocess, "run", fake_run)
    with pytest.raises(update.UpdateError, match="plugin.json"):
        update.apply_update(tools, source="https://example.com/repo.git")


def test_cli_apply_returns_1_on_update_error(tools, monkeypatch, capsys):
    def failing_apply(tools_dir, source=None):
        raise update.UpdateError("无法更新")

    monkeypatch.setattr(update, "apply_update", failing_apply)
    assert update.main(["--tools-dir", str(tools)]) == 1
    assert "无法更新" in capsys.readouterr().err


# Review fixes: never forward credentials from the update source to git.


@pytest.mark.parametrize(
    "source",
    [
        "https://example.com/repo.git",
        "git@example.com:team/repo.git",
        "ssh://git@example.com/team/repo.git",
        "C:/repos/LazyKing",
    ],
)
def test_validate_source_allows_token_free_forms(source):
    assert update._validate_source(source) == source


def test_validate_source_rejects_malformed_url_with_update_error():
    with pytest.raises(update.UpdateError):
        update._validate_source("https://[bad/repo")


@pytest.mark.parametrize(
    "source",
    [
        "https://user:token@example.com/repo.git",
        "https://token@example.com/repo.git",
        "ssh://user:secret@example.com/repo.git",
    ],
)
def test_apply_update_rejects_credential_source(tools, monkeypatch, source):
    def fake_run(cmd, **kwargs):
        raise AssertionError("凭据源不应执行任何 git 命令")

    monkeypatch.setattr(update.subprocess, "run", fake_run)
    with pytest.raises(update.UpdateError, match="不能包含用户名或令牌"):
        update.apply_update(tools, source=source)


def test_check_update_rejects_credential_source(tools, monkeypatch):
    called = []
    monkeypatch.setattr(
        update, "remote_versions", lambda source: called.append(source) or []
    )
    result = update.check_update(tools, source="https://user:token@example.com/repo.git")
    assert result.available is False
    assert called == []
