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


PACK_FILE = "pack.yaml"
PACK_VERSION = 1


@dataclass(frozen=True)
class Project:
    key: str
    root: Path
    assets: Path
    local: Path
    workspace: Path
    assets_source: str = "repo"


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


def load_pack_manifest(pack_dir: Path) -> dict:
    pack_dir = Path(pack_dir)
    path = pack_dir / PACK_FILE
    if not path.is_file():
        raise ProjectError(f"项目包缺少 {PACK_FILE}：{pack_dir}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ProjectError(f"项目包清单无法读取或不是合法 YAML：{path}") from exc
    if not isinstance(raw, dict):
        raise ProjectError(f"项目包清单顶层必须是映射：{path}")
    if raw.get("version") != PACK_VERSION:
        raise ProjectError(f"不支持的项目包清单版本：{raw.get('version')!r}（{path}）")
    key = raw.get("key")
    if not isinstance(key, str) or not key.strip():
        raise ProjectError(f"项目包清单缺少 key：{path}")
    try:
        key = validate_key(key.strip())
    except ProjectError as exc:
        raise ProjectError(f"项目包清单 key 无效（{path}）：{exc}") from exc
    raw_remotes = raw.get("remotes")
    if raw_remotes is None:
        raw_remotes = []
    if not isinstance(raw_remotes, list) or any(not isinstance(item, str) for item in raw_remotes):
        raise ProjectError(f"项目包清单 remotes 必须是字符串列表：{path}")
    remotes: list[str] = []
    remote_keys: list[str] = []
    for item in raw_remotes:
        text = item.strip()
        if "://" in text:
            rest = text.split("://", 1)[1]
            authority = rest.split("/", 1)[0]
            if "@" in authority:
                raise ProjectError(f"项目包清单 remote 不能包含账号或凭据（{path}）")
        elif "@" in text and ":" in text.split("@", 1)[0]:
            raise ProjectError(f"项目包清单 remote 不能包含账号或凭据（{path}）")
        try:
            normalized = normalize_remote(text)
        except ProjectError as exc:
            raise ProjectError(f"项目包清单 remote 无效（{path}）：{exc}") from exc
        remotes.append(text)
        remote_keys.append(normalized)
    name = raw.get("name")
    if name is not None and not isinstance(name, str):
        raise ProjectError(f"项目包清单 name 必须是字符串：{path}")
    display_name = (name or "").strip() if isinstance(name, str) else ""
    return {
        "version": PACK_VERSION,
        "key": key,
        "name": display_name or key,
        "remotes": remotes,
        "remote_keys": remote_keys,
    }


def find_pack_dir(cwd: Path | None = None) -> Path | None:
    start = Path(cwd) if cwd is not None else Path.cwd()
    if start.is_file():
        start = start.parent
    try:
        start = start.resolve()
    except OSError:
        return None
    for base in (start, *start.parents):
        if (base / PACK_FILE).is_file():
            return base
    return None


def _trusted_pack_dir(pack_dir: Path | None, repo_root: Path | None) -> Path | None:
    if pack_dir is None:
        return None
    if repo_root is None:
        return pack_dir
    assets_root = config.assets_root()
    if assets_root is None:
        return None
    try:
        pack_resolved = pack_dir.resolve()
        assets_resolved = assets_root.resolve()
    except OSError:
        return None
    if pack_resolved == repo_root or pack_resolved in repo_root.parents:
        return None
    if assets_resolved in pack_resolved.parents:
        return pack_resolved
    return None


def _iter_pack_dirs(base: Path) -> list[Path]:
    found: list[Path] = []

    def walk(directory: Path) -> None:
        if (directory / PACK_FILE).is_file():
            found.append(directory)
            return
        for child in sorted(directory.iterdir(), key=lambda item: item.name):
            if not child.is_dir() or child.is_symlink():
                continue
            if child.name in {".git", "__pycache__", ".venv"}:
                continue
            if child.name.startswith((".pack-import-", ".pack-backup-")):
                continue
            walk(child)

    walk(base)
    return found


def _scan_packs(
    root: Path | None = None,
) -> tuple[list[tuple[Path, dict]], list[tuple[Path, ProjectError]]]:
    base = Path(root) if root is not None else config.assets_root()
    if base is None or not base.is_dir():
        return [], []
    valid: list[tuple[Path, dict]] = []
    invalid: list[tuple[Path, ProjectError]] = []
    for pack_dir in _iter_pack_dirs(base):
        try:
            loaded = load_pack_manifest(pack_dir)
        except ProjectError as exc:
            invalid.append((pack_dir, exc))
            continue
        valid.append((pack_dir, loaded))
    valid.sort(key=lambda item: str(item[0]))
    invalid.sort(key=lambda item: str(item[0]))
    return valid, invalid


def list_packs(root: Path | None = None) -> list[dict]:
    valid, invalid = _scan_packs(root)
    items: list[dict] = [{**manifest, "path": str(pack_dir)} for pack_dir, manifest in valid]
    for pack_dir, exc in invalid:
        items.append(
            {
                "key": None,
                "name": "",
                "remotes": [],
                "path": str(pack_dir),
                "error": str(exc),
            }
        )
    return sorted(
        items,
        key=lambda item: (item["key"] is None, str(item["key"] or item["path"])),
    )


def find_pack_by_remote(remote_key: str) -> tuple[Path, dict] | None:
    valid, invalid = _scan_packs()
    matches = [
        (pack_dir, manifest)
        for pack_dir, manifest in valid
        if remote_key in manifest["remote_keys"] or remote_key == manifest["key"]
    ]
    if not matches:
        if invalid:
            details = "；".join(f"{pack_dir}：{exc}" for pack_dir, exc in invalid)
            raise ProjectError(f"测试资产包清单无效，无法匹配 remote（{remote_key}）：{details}")
        return None
    if len(matches) > 1:
        keys = "、".join(manifest["key"] for _, manifest in matches)
        raise ProjectError(
            f"多个项目包声明了同一个 remote（{remote_key}）：{keys}；请用 --project <key> 显式指定"
        )
    return matches[0]


def _assets_for(key: str, repo_root: Path | None) -> tuple[Path, str]:
    assets_root = config.assets_root()
    if assets_root is not None:
        candidate = assets_root.joinpath(*key.split("/"))
        if (candidate / PACK_FILE).is_file():
            load_pack_manifest(candidate)
            return candidate, "pack"
        if repo_root is not None and (repo_root / ".data-tools").is_dir():
            return repo_root / ".data-tools", "repo"
        return candidate, "pack"
    if repo_root is None:
        raise ProjectError(
            "未配置测试资产目录：请先运行 scripts/project.py set-assets-dir <目录>，"
            "或设置环境变量 DATA_TOOLS_ASSETS_DIR"
        )
    return repo_root / ".data-tools", "repo"


def _build_project(
    root: Path,
    key: str,
    assets: Path | None = None,
    assets_source: str | None = None,
) -> Project:
    root = Path(root).resolve()
    key = validate_key(key)
    if assets is None:
        assets, assets_source = _assets_for(key, root)
    assets = Path(assets).resolve()
    if assets_source is None:
        assets_source = "repo" if assets == root / ".data-tools" else "pack"
    local_home = config.data_home().resolve()
    if local_home == assets or assets in local_home.parents:
        raise ProjectError(
            "DATA_TOOLS_HOME 不能指向仓库的 .data-tools/ 或测试资产包目录；"
            "请改到独立目录，例如 <仓库>/.data-tools-local"
        )
    assets_root = config.assets_root()
    if assets_root is not None:
        root_resolved = assets_root.resolve()
        if local_home == root_resolved or root_resolved in local_home.parents or local_home in root_resolved.parents:
            raise ProjectError(
                "DATA_TOOLS_HOME 不能与测试资产目录 assets_dir 相同或互相包含；请改到独立目录"
            )
    local = local_home.joinpath("projects", *key.split("/"))
    workspace = local / "workspaces" / _workspace_name(root)
    return Project(
        key=key,
        root=root,
        assets=assets,
        local=local,
        workspace=workspace,
        assets_source=assets_source,
    )


def _resolve_project_inner(explicit: str | None, cwd: Path | None, *, register: bool) -> Project:
    where = Path(cwd) if cwd is not None else Path.cwd()
    if where.is_file():
        where = where.parent
    override = explicit if explicit else os.getenv("DATA_TOOLS_PROJECT_KEY")
    try:
        repo_root = _git_root(where)
    except ProjectError:
        repo_root = None
    pack_dir = _trusted_pack_dir(find_pack_dir(where), repo_root)

    if override:
        key = validate_key(override)
        matched_pack = False
        if pack_dir is not None:
            try:
                manifest = load_pack_manifest(pack_dir)
            except ProjectError:
                manifest = None
            if manifest is not None and manifest["key"] == key:
                assets = pack_dir
                source = "pack"
                root = repo_root if repo_root is not None else pack_dir
                matched_pack = True
        if not matched_pack:
            if repo_root is not None:
                root = repo_root
                assets, source = _assets_for(key, repo_root)
            else:
                assets, source = _assets_for(key, None)
                root = assets if (assets / PACK_FILE).is_file() else where.resolve()
        project = _build_project(root, key, assets, source)
    elif pack_dir is not None:
        manifest = load_pack_manifest(pack_dir)
        key = manifest["key"]
        root = repo_root if repo_root is not None else pack_dir
        project = _build_project(root, key, pack_dir, "pack")
    elif repo_root is not None:
        remote_key = _auto_key(repo_root)
        match = find_pack_by_remote(remote_key)
        if match is not None:
            pdir, manifest = match
            key = manifest["key"]
            assets = pdir
            source = "pack"
        else:
            key = remote_key
            assets, source = _assets_for(key, repo_root)
        project = _build_project(repo_root, key, assets, source)
    else:
        raise ProjectError(
            "不在 git 仓库或项目包内：请在业务仓库 / 项目包目录里运行，"
            "或用 --project 指定项目；也可先配置测试资产目录 assets_dir"
        )
    if register and repo_root is not None:
        try:
            register_repo(project.key, project.root)
        except OSError:
            pass
    return project


def _resolve_project(explicit: str | None, cwd: Path | None, *, register: bool) -> Project:
    try:
        return _resolve_project_inner(explicit, cwd, register=register)
    except ProjectError:
        raise
    except config.ConfigError as exc:
        raise ProjectError(str(exc)) from exc


def detect_project(cwd: Path | None = None) -> Project:
    return _resolve_project(None, cwd, register=False)


def resolve_project(explicit: str | None = None, cwd: Path | None = None) -> Project:
    return _resolve_project(explicit, cwd, register=True)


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
