"""项目身份、工作副本与路径解析。"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import config

_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
_SCP = re.compile(r"^(?:[^@/:\\\s]+@)?([^:/\\\s]+):(.+)$")
_SCHEMES = {"http", "https", "ssh", "git"}
_INVALID_CHARS = set('<>:"\\|?*')
_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class ProjectError(config.ConfigError):
    pass


@dataclass(frozen=True)
class Project:
    key: str
    root: Path
    assets: Path
    local: Path
    workspace: Path


def _validate_segment(segment: str) -> None:
    if not segment or segment in {".", ".."}:
        raise ProjectError(f"项目 key 含非法路径段：{segment!r}")
    if any(ch in _INVALID_CHARS or ord(ch) < 32 or ord(ch) == 127 for ch in segment):
        raise ProjectError(f"项目 key 含非法字符：{segment!r}")
    if segment.endswith((".", " ")):
        raise ProjectError(f"项目 key 含非法路径段：{segment!r}")
    if segment.split(".", 1)[0].rstrip(" ").upper() in _RESERVED:
        raise ProjectError(f"项目 key 使用了 Windows 保留名：{segment!r}")


def validate_key(key: str) -> str:
    text = key or ""
    if not text:
        raise ProjectError("项目 key 不能为空")
    for segment in text.split("/"):
        _validate_segment(segment)
    return text.lower()


def normalize_remote(url: str) -> str:
    raw = (url or "").strip()
    if not raw:
        raise ProjectError("git remote 地址为空，无法识别项目")
    if raw.lower().startswith("file://"):
        raise ProjectError("不支持 file:// 本地 remote：请添加网络 remote，或用 --project 指定项目")
    if "?" in raw or "#" in raw:
        raise ProjectError("remote 地址格式不正确：请检查 remote 地址")
    if _DRIVE.match(raw) or raw.startswith(("/", "\\")):
        raise ProjectError("git remote 是本地路径，无法识别项目：请添加网络 remote，或用 --project 指定项目")
    if "://" in raw:
        scheme, rest = raw.split("://", 1)
        if scheme.lower() not in _SCHEMES:
            raise ProjectError("不支持的 remote 协议：仅支持 http、https、ssh、git")
        authority, sep, path = rest.partition("/")
        if not sep:
            raise ProjectError("remote 缺少仓库路径：请检查 remote 地址")
        hostport = authority.rsplit("@", 1)[-1]
        host, colon, port = hostport.partition(":")
        if colon and not port.isdigit():
            raise ProjectError("remote 端口必须是数字：请检查 remote 地址")
        if not host:
            raise ProjectError("remote 缺少主机名：请检查 remote 地址")
        if "@" in path.split("/", 1)[0]:
            raise ProjectError("remote 地址格式不正确：请检查是否误把凭据写进了地址")
    else:
        match = _SCP.fullmatch(raw)
        if not match:
            raise ProjectError("git remote 不是可识别的网络地址：请添加网络 remote，或用 --project 指定项目")
        host, path = match.group(1), match.group(2)
        if "@" in path.split("/", 1)[0]:
            raise ProjectError("remote 地址格式不正确：请检查是否误把凭据写进了地址")
    path = path.strip("/")
    if path.lower().endswith(".git"):
        path = path[:-4]
    path = path.strip("/")
    if not path:
        raise ProjectError("remote 缺少仓库路径：请检查 remote 地址")
    try:
        return validate_key(f"{host}/{path}".lower())
    except ProjectError as exc:
        raise ProjectError("remote 地址格式不正确：请检查 remote 地址") from exc


def workspace_id(root: Path) -> str:
    resolved = Path(root).resolve()
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", resolved.name).strip("._") or "repo"
    normalized = os.path.normcase(str(resolved)).replace("\\", "/")
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:8]
    return f"{name}-{digest}"


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-C", str(cwd), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise ProjectError(f"无法运行 git：{exc}") from exc


def _git_root(cwd: Path | None) -> Path:
    where = Path(cwd) if cwd is not None else Path.cwd()
    proc = _git(where, "rev-parse", "--show-toplevel")
    top = proc.stdout.strip()
    if proc.returncode != 0 or not top:
        raise ProjectError("不在 git 仓库内：请在业务仓库里运行，或用 --project 指定项目")
    return Path(top).resolve()


def _remote_url(root: Path, name: str) -> str | None:
    proc = _git(root, "remote", "get-url", name)
    if proc.returncode != 0:
        return None
    url = proc.stdout.strip()
    return url or None


def _auto_key(root: Path) -> str:
    url = _remote_url(root, "origin")
    if url is not None:
        return normalize_remote(url)
    proc = _git(root, "remote")
    remotes = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    if not remotes:
        raise ProjectError(
            "当前仓库没有 git remote，无法识别项目：请添加网络 remote（git remote add origin <url>），"
            "或用 --project <key> / DATA_TOOLS_PROJECT_KEY 显式指定"
        )
    if len(remotes) > 1:
        raise ProjectError(
            f"当前仓库有多个 remote（{', '.join(remotes)}）且没有 origin，无法确定项目："
            "请配置 origin，或用 --project <key> 显式指定"
        )
    url = _remote_url(root, remotes[0])
    if url is None:
        raise ProjectError(f"无法读取 git remote {remotes[0]} 的地址：请用 --project <key> 显式指定")
    return normalize_remote(url)


def _workspace_name(root: Path) -> str:
    override = os.getenv("DATA_TOOLS_WORKSPACE")
    if override:
        if "/" in override:
            raise ProjectError(f"DATA_TOOLS_WORKSPACE 必须是单段目录名：{override!r}")
        return validate_key(override)
    return workspace_id(root)


def _build_project(root: Path, key: str) -> Project:
    root = Path(root).resolve()
    assets = root / ".data-tools"
    local_home = config.data_home().resolve()
    assets_resolved = assets.resolve()
    if local_home == assets_resolved or assets_resolved in local_home.parents:
        raise ProjectError(
            "DATA_TOOLS_HOME 不能指向仓库的 .data-tools/ 共享资产目录；"
            "请改到独立目录，例如 <仓库>/.data-tools-local"
        )
    local = local_home.joinpath("projects", *key.split("/"))
    workspace = local / "workspaces" / _workspace_name(root)
    return Project(key=key, root=root, assets=assets, local=local, workspace=workspace)


def detect_project(cwd: Path | None = None) -> Project:
    root = _git_root(cwd)
    return _build_project(root, _auto_key(root))


def resolve_project(explicit: str | None = None, cwd: Path | None = None) -> Project:
    root = _git_root(cwd)
    override = explicit if explicit else os.getenv("DATA_TOOLS_PROJECT_KEY")
    key = validate_key(override) if override else _auto_key(root)
    project = _build_project(root, key)
    try:
        register_repo(project.key, project.root)
    except OSError:
        pass
    return project


def _registry_path() -> Path:
    return config.data_home() / "repos.yaml"


def _load_registry() -> dict[str, list[str]]:
    path = _registry_path()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return {}
    if not isinstance(data, dict):
        return {}
    raw = data.get("repos")
    if not isinstance(raw, dict):
        return {}
    repos: dict[str, list[str]] = {}
    for key, entries in raw.items():
        if not isinstance(key, str) or not isinstance(entries, list):
            continue
        repos[key] = [str(item) for item in entries if isinstance(item, (str, Path))]
    return repos


@contextmanager
def _registry_lock(path: Path):
    lock = path.with_name(f"{path.name}.lock")
    deadline = time.monotonic() + 5.0
    while True:
        try:
            lock.mkdir()
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > 30:
                    lock.rmdir()
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise OSError(f"等待仓库注册表锁超时：{lock}")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            lock.rmdir()
        except OSError:
            pass


def register_repo(key: str, root: Path) -> None:
    key = validate_key(key)
    path = _registry_path()
    root_str = str(Path(root).resolve())
    path.parent.mkdir(parents=True, exist_ok=True)
    with _registry_lock(path):
        repos = _load_registry()
        others = [entry for entry in repos.get(key, []) if os.path.normcase(entry) != os.path.normcase(root_str)]
        repos[key] = [root_str, *others]
        fd, tmp_name = tempfile.mkstemp(
            prefix=f"{path.name}.", suffix=".tmp", dir=str(path.parent)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                yaml.safe_dump(
                    {"repos": repos}, handle, allow_unicode=True, sort_keys=False
                )
            os.replace(tmp_name, path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise


def lookup_repo_path(key: str) -> Path | None:
    try:
        validated = validate_key(key)
    except ProjectError:
        return None
    for entry in _load_registry().get(validated, []):
        path = Path(entry)
        if path.is_dir():
            return path
    return None


def iter_workspaces(home: Path | None = None) -> list[Path]:
    """枚举本机所有工作副本运行目录：<home>/projects/**/workspaces/*（去重、排序）。"""
    root = Path(home) if home is not None else config.data_home()
    projects = root / "projects"
    if not projects.is_dir():
        return []
    found: list[Path] = []
    seen: set[str] = set()
    for path in projects.glob("**/workspaces/*"):
        if not path.is_dir():
            continue
        key = os.path.normcase(str(path.resolve()))
        if key in seen:
            continue
        seen.add(key)
        found.append(path)
    return sorted(found, key=str)


def resolve_repo_ref(entry: str, current: Project | None = None) -> Path | None:
    text = (entry or "").strip()
    if not text:
        return None
    try:
        if "://" in text or (_SCP.fullmatch(text) and not _DRIVE.match(text)):
            key = normalize_remote(text)
        else:
            key = validate_key(text)
    except ProjectError:
        return None
    if current is not None and key == current.key:
        return current.root
    return lookup_repo_path(key)
