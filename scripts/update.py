"""版本比较、更新检查缓存与工具目录自更新。"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml  # noqa: E402

from runtime import config  # noqa: E402

DEFAULT_SOURCE = "https://github.com/liushih/LazyKing.git"
DEFAULT_INTERVAL_HOURS = 24
DEFAULT_FAILURE_COOLDOWN_MINUTES = 15
GIT_TIMEOUT_SECONDS = 5
GIT_CLONE_TIMEOUT_SECONDS = 120

GIT_PULL_FAILURE_MESSAGE = (
    "更新工具失败：请确认工具目录是 git clone 且能正常拉取，或手动 git pull"
)
REFRESH_FAILURE_MESSAGE = (
    "更新完成，但安装依赖或刷新全局技能入口失败；请查看上方输出后重试。"
)

_VERSION_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")

CACHE_NAME = ".update-check.json"


class UpdateError(Exception):
    """远端检查或更新失败时抛出。"""


@dataclass(frozen=True)
class CheckResult:
    available: bool
    local: str
    remote: str | None
    message: str


@dataclass(frozen=True, order=True)
class Version:
    major: int
    minor: int
    patch: int


def parse_version(text: str) -> Version | None:
    """接受 vX.Y.Z 或 X.Y.Z；其余一律返回 None。"""
    match = _VERSION_RE.match(text.strip())
    if match is None:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    return Version(major, minor, patch)


def is_newer(local: str, remote: str) -> bool:
    """远端版本严格高于本地才为 True；任一侧无法解析时返回 False。"""
    local_version = parse_version(local)
    remote_version = parse_version(remote)
    if local_version is None or remote_version is None:
        return False
    return remote_version > local_version


def read_local_version(tools_dir: Path) -> dict:
    """读工具目录 .claude-plugin/plugin.json；缺失、非法或没有有效 version 时返回空字典。"""
    path = Path(tools_dir) / ".claude-plugin" / "plugin.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    version = data.get("version")
    if not isinstance(version, str) or not version.strip():
        return {}
    return data


def _local_commit(tools_dir: Path, meta: dict | None = None) -> str | None:
    """本地工具目录的 commit：清单里记录了 source_commit 就用它，否则读 git HEAD。"""
    if meta is None:
        meta = read_local_version(tools_dir)
    recorded = meta.get("source_commit")
    if isinstance(recorded, str) and recorded.strip():
        return recorded.strip()
    try:
        proc = subprocess.run(
            ["git", "-C", str(Path(tools_dir)), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=GIT_TIMEOUT_SECONDS,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    commit = proc.stdout.strip()
    return commit or None


def _coerce_bool(value, default: bool) -> bool:
    """把 YAML 里的常见真/假写法统一成 bool；无法识别时用 default。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in ("true", "yes", "on", "1"):
            return True
        if normalized in ("false", "no", "off", "0"):
            return False
    return default


def _coerce_interval_hours(value, default: int) -> int:
    """接受整数或数字字符串；负数与非数字回落到 default。"""
    if isinstance(value, bool):
        return default
    try:
        hours = int(value)
    except (TypeError, ValueError):
        return default
    return hours if hours >= 0 else default


def load_settings() -> dict:
    """读本机 ~/.data-tools/config.yaml 的 data_tools 段，缺失字段用默认值补齐。"""
    settings = {
        "source": DEFAULT_SOURCE,
        "update_check": True,
        "check_interval_hours": DEFAULT_INTERVAL_HOURS,
        "failure_cooldown_minutes": DEFAULT_FAILURE_COOLDOWN_MINUTES,
    }
    path = config.data_home() / "config.yaml"
    if path.is_file():
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (yaml.YAMLError, OSError, UnicodeDecodeError):
            data = None
        if isinstance(data, dict):
            section = data.get("data_tools")
            if isinstance(section, dict):
                for key in settings:
                    if section.get(key) is not None:
                        settings[key] = section[key]
    settings["update_check"] = _coerce_bool(settings["update_check"], True)
    settings["check_interval_hours"] = _coerce_interval_hours(
        settings["check_interval_hours"], DEFAULT_INTERVAL_HOURS
    )
    settings["failure_cooldown_minutes"] = _coerce_interval_hours(
        settings["failure_cooldown_minutes"], DEFAULT_FAILURE_COOLDOWN_MINUTES
    )
    if not isinstance(settings["source"], str) or not settings["source"].strip():
        settings["source"] = DEFAULT_SOURCE
    return settings


def cache_path() -> Path:
    """更新检查缓存固定放在本机私有根。"""
    return config.data_home() / CACHE_NAME


def read_cache() -> dict:
    """读 .update-check.json；缺失、非 JSON 或非字典时返回空字典。"""
    path = cache_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def write_cache(
    latest_version: str | None,
    latest_commit: str | None,
    now: datetime,
    failed: bool = False,
) -> None:
    """把检查结果写入缓存文件，last_checked 取 now 的 ISO 文本。"""
    path = cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "last_checked": now.isoformat(),
        "latest_version": latest_version,
        "latest_commit": latest_commit,
        "failed": bool(failed),
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def cache_is_fresh(
    cache: dict,
    now: datetime,
    hours: int,
    failure_minutes: int = DEFAULT_FAILURE_COOLDOWN_MINUTES,
) -> bool:
    """成功结果按 hours 缓存；失败结果按 failure_minutes 冷却。"""
    raw = cache.get("last_checked")
    if not isinstance(raw, str):
        return False
    try:
        checked = datetime.fromisoformat(raw)
    except ValueError:
        return False
    if checked.tzinfo is None:
        checked = checked.replace(tzinfo=now.tzinfo)
    interval = (
        timedelta(minutes=failure_minutes)
        if cache.get("failed")
        else timedelta(hours=hours)
    )
    try:
        return (now - checked) <= interval
    except TypeError:
        return False


def _run_ls_remote(args: list[str]) -> str:
    """执行 git ls-remote；返回非零时抛 UpdateError。"""
    try:
        result = subprocess.run(
            ["git", "ls-remote", *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            stdin=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise UpdateError(str(exc)) from exc
    if result.returncode != 0:
        raise UpdateError(result.stderr.strip() or "git ls-remote 失败")
    return result.stdout


def remote_versions(source: str) -> list[Version]:
    """远端所有 vX.Y.Z tag，按 git 输出顺序返回。"""
    output = _run_ls_remote(["--tags", "--refs", source, "v*"])
    versions: list[Version] = []
    for line in output.splitlines():
        parts = line.split()
        if not parts:
            continue
        version = parse_version(parts[-1].rsplit("/", 1)[-1])
        if version is not None:
            versions.append(version)
    return versions


def remote_head(source: str) -> str | None:
    """远端 main 分支的短 SHA；不存在时返回 None。"""
    output = _run_ls_remote([source, "refs/heads/main"])
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "refs/heads/main":
            return parts[0][:7]
    return None


def _version_text(version: Version) -> str:
    return f"{version.major}.{version.minor}.{version.patch}"


def _version_update_message(local: str, remote: str) -> str:
    return f"[data-tools] 本地 v{local}，远端 v{remote}。运行 update.ps1 更新。"


def _commit_update_message(local: str, commit: str) -> str:
    return f"[data-tools] 本地 v{local}，远端 main@{commit}。运行 update.ps1 更新。"


def _same_commit(local: str | None, remote: str | None) -> bool:
    """短/长 SHA 互为前缀即同一提交；unknown 或缺失无法判断时按相同处理。"""
    if not local or not remote:
        return True
    local = local.strip().lower()
    remote = remote.strip().lower()
    if not local or not remote or local == "unknown" or remote == "unknown":
        return True
    return local.startswith(remote) or remote.startswith(local)


def _known_commit(value: str | None) -> bool:
    """提交号非空且不是 unknown 才算已知。"""
    if not isinstance(value, str):
        return False
    normalized = value.strip().lower()
    return bool(normalized) and normalized != "unknown"


_HTTP_SCHEMES = frozenset({"http", "https"})


def _validate_source(source: str) -> str:
    """拒绝带凭据的更新源；允许无凭据 URL、SSH 用户名和本地路径。"""
    candidate = source.strip()
    if "://" not in candidate:
        # 本地路径和 scp 风格 git@host:path 不含密码，原样返回。
        return candidate
    try:
        parts = urlsplit(candidate)
    except ValueError as exc:
        raise UpdateError("更新源地址格式不正确，请检查地址") from exc
    if not parts.netloc:
        return candidate
    userinfo, separator, _host = parts.netloc.rpartition("@")
    if not separator or not userinfo:
        return candidate
    if parts.scheme.lower() in _HTTP_SCHEMES or ":" in userinfo:
        raise UpdateError(
            "更新源地址不能包含用户名或令牌，请使用 Git 凭据助手或去掉凭据"
        )
    return candidate


def _write_cache_safely(
    latest_version: str | None,
    latest_commit: str | None,
    now: datetime,
    failed: bool = False,
) -> None:
    """缓存写失败（如只读目录）不应让检查抛异常。"""
    try:
        write_cache(latest_version, latest_commit, now, failed=failed)
    except OSError:
        pass


def check_update(
    tools_dir: Path, source: str | None = None, now: datetime | None = None
) -> CheckResult:
    """检查是否有新版本；本地 plugin.json 缺失或无效时返回不可用，不抛异常。"""
    tools_dir = Path(tools_dir)
    settings = load_settings()
    manifest = tools_dir / ".claude-plugin" / "plugin.json"
    meta = read_local_version(tools_dir)

    raw_version = meta.get("version")
    raw_text = raw_version.strip() if isinstance(raw_version, str) else ""
    local_version = parse_version(raw_text) if raw_text else None
    local = _version_text(local_version) if local_version is not None else raw_text

    if not settings["update_check"]:
        return CheckResult(False, local, None, "已禁用更新检查。")
    if not manifest.is_file():
        return CheckResult(
            False, local, None, "未找到 .claude-plugin/plugin.json，无法检查更新。"
        )
    if local_version is None:
        return CheckResult(
            False,
            local,
            None,
            ".claude-plugin/plugin.json 中的 version 缺失或无效，无法检查更新。",
        )

    local_commit = _local_commit(tools_dir, meta)

    source = source or settings["source"]
    now = now or datetime.now(timezone.utc)
    interval = settings["check_interval_hours"]
    failure_minutes = settings["failure_cooldown_minutes"]

    cache = read_cache()
    if cache_is_fresh(cache, now, interval, failure_minutes):
        if cache.get("failed"):
            return CheckResult(False, local, None, "")
        cached_version = cache.get("latest_version")
        cached_version = cached_version if isinstance(cached_version, str) else None
        cached_commit = cache.get("latest_commit")
        cached_commit = cached_commit if isinstance(cached_commit, str) else None
        if cached_version is not None and is_newer(local, cached_version):
            return CheckResult(
                True, local, cached_version, _version_update_message(local, cached_version)
            )
        if cached_commit is not None and not _same_commit(local_commit, cached_commit):
            return CheckResult(True, local, None, _commit_update_message(local, cached_commit))
        return CheckResult(False, local, cached_version, f"已是最新版本 v{local}。")

    try:
        source = _validate_source(source)
        versions = remote_versions(source)
        latest = max(versions) if versions else None
        if latest is not None:
            latest_text = _version_text(latest)
            _write_cache_safely(latest_text, None, now)
            if is_newer(local, latest_text):
                return CheckResult(
                    True, local, latest_text, _version_update_message(local, latest_text)
                )
            return CheckResult(False, local, latest_text, f"已是最新版本 v{local}。")

        head = remote_head(source)
        _write_cache_safely(None, head, now)
        if head is not None and not _same_commit(local_commit, head):
            return CheckResult(True, local, None, _commit_update_message(local, head))
        return CheckResult(False, local, None, f"已是最新版本 v{local}。")
    except (UpdateError, subprocess.TimeoutExpired, OSError):
        # 失败后进入短冷却，避免离线时每次技能启动都等网络。
        # 固定文案，避免把带 user:token 的远端地址带进 stdout/日志。
        _write_cache_safely(None, None, now, failed=True)
        return CheckResult(False, local, None, "检查更新失败，请稍后重试。")


def apply_update(tools_dir: Path, source: str | None = None) -> int:
    """在工具目录执行 git pull 并刷新依赖与全局技能入口；不触碰任何业务仓库。"""
    tools_dir = Path(tools_dir)
    manifest = tools_dir / ".claude-plugin" / "plugin.json"
    if not tools_dir.is_dir() or not manifest.is_file():
        raise UpdateError(
            "未找到工具目录或 .claude-plugin/plugin.json，请确认 --tools-dir 指向 LazyKing 工具目录。"
        )

    settings = load_settings()
    _validate_source(source or settings["source"])

    try:
        pulled = subprocess.run(
            ["git", "-C", str(tools_dir), "pull", "--ff-only"],
            capture_output=True,
            text=True,
            timeout=GIT_CLONE_TIMEOUT_SECONDS,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except subprocess.TimeoutExpired as exc:
        raise UpdateError("更新工具超时，请检查网络后重试。") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise UpdateError(GIT_PULL_FAILURE_MESSAGE) from exc
    if pulled.returncode != 0:
        # 固定文案：不把可能含凭据的源地址或 stderr 带进输出。
        raise UpdateError(GIT_PULL_FAILURE_MESSAGE)

    meta = read_local_version(tools_dir)
    raw_version = meta.get("version")
    if not isinstance(raw_version, str) or not raw_version.strip():
        raise UpdateError("更新后的工具目录缺少有效的 .claude-plugin/plugin.json。")
    parsed = parse_version(raw_version)
    remote_version = _version_text(parsed) if parsed is not None else raw_version.strip()

    pip_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "-q",
            "-r",
            str(tools_dir / "requirements.txt"),
        ],
        check=False,
    )
    if pip_result.returncode != 0:
        raise UpdateError(REFRESH_FAILURE_MESSAGE)
    refresh_result = subprocess.run(
        [
            sys.executable,
            str(tools_dir / "scripts" / "install.py"),
            "--target",
            "all",
            "--tools-dir",
            str(tools_dir),
        ],
        check=False,
    )
    if refresh_result.returncode != 0:
        raise UpdateError(REFRESH_FAILURE_MESSAGE)

    try:
        cache_path().unlink()
    except OSError:
        pass
    print(f"已更新到 v{remote_version}；全局技能入口已刷新。")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查并更新 LazyKing 工具")
    parser.add_argument(
        "--tools-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="工具目录（LazyKing 仓库根）",
    )
    parser.add_argument("--source", help="更新源地址，默认读取配置")
    parser.add_argument("--check", action="store_true", help="只检查是否有新版本")
    parser.add_argument(
        "--quiet", action="store_true", help="仅检查模式下，无新版本时不输出提示"
    )
    args = parser.parse_args(argv)

    if not args.check:
        try:
            return apply_update(args.tools_dir, args.source)
        except UpdateError as exc:
            print(exc, file=sys.stderr)
            return 1

    result = check_update(args.tools_dir, args.source)
    if result.message and (not args.quiet or result.available):
        print(result.message)
    return 10 if result.available else 0


if __name__ == "__main__":
    raise SystemExit(main())
