"""把旧布局的业务仓库迁移到项目 key / 共享资产 / 本机私有数据的新布局。"""

from __future__ import annotations

import argparse
import filecmp
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import yaml  # noqa: E402

from runtime import config, personal  # noqa: E402
from runtime.project import (  # noqa: E402
    Project,
    ProjectError,
    normalize_remote,
    register_repo,
    validate_key,
    workspace_id,
)
from scripts import check_secrets  # noqa: E402
from scripts.install import BEGIN, END, GENERATED, skill_names  # noqa: E402

SHARED_FILES = (
    "adapter.yaml",
    "pitfalls.md",
    "report.yaml",
    "git_hosts.yaml",
    "jenkins.yaml",
    "personal.example.yaml",
    ".env.example",
)
SHARED_DIRS = ("scripts", "templates", "browser/flows")
SHARED_BROWSER_FILES = ("browser/browser.yaml", "browser/controls.md", "browser/pitfalls.md")
GUARD_GITIGNORE = "personal.yaml\n.env\n.token.json\nledger.csv\nreports/\n"

PERSONAL_FILES = ("personal.yaml", ".env", ".token.json")
LEGACY_GLOBAL_MARKERS = (
    "adapter.yaml",
    "pitfalls.md",
    "report.yaml",
    "git_hosts.yaml",
    "jenkins.yaml",
    "personal.example.yaml",
    ".env.example",
    "scripts",
    "templates",
    "browser",
    "reports",
    "ledger.csv",
    "state.json",
)
RUNTIME_BROWSER_DIRS = ("state", "reports", "artifacts", "probes", "traces", "evidence")
EMBEDDED_RUNTIME_DIRS = ("artifacts", "verify")
PUBLIC_BROWSER_DIRS = ("reports", "artifacts", "probes", "traces")
TOOLS_DIR = Path(__file__).resolve().parents[1]
IS_WINDOWS = os.name == "nt"
EXIT_OK, EXIT_ERROR, EXIT_RISK = 0, 2, 3
DEPRECATED_PERSONAL_KEYS = ("REPORT_REPOS", "REPO_PATH")
RISK_DRIFT_KINDS = {
    "literal_personal_value",
    "absolute_path",
    "undeclared_variable",
    "duplicate_declaration",
    "invalid_yaml",
    "invalid_personal_yaml",
}
ENV_EXAMPLE_TEMPLATE = "# 密钥键名清单，复制到 ~/.data-tools/projects/<项目key>/.env 后填写\n"
PLACEHOLDER_ONLY = re.compile(r"^\$\{[A-Za-z_][A-Za-z0-9_]*\}$")
LOCAL_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|/|\\)")


class MigrationError(Exception):
    pass


@dataclass
class MigrationResult:
    moved: list[Path] = field(default_factory=list)
    merged: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)


@dataclass
class _State:
    project: Project
    home: Path
    legacy_id: str | None
    dry_run: bool
    result: MigrationResult
    changed: bool = False
    assets_planned: bool = False
    legacy_personal: dict[str, Any] = field(default_factory=dict)

    def mark_changed(self) -> None:
        self.changed = True


def _log(message: str, state: _State) -> None:
    prefix = "[dry-run] " if state.dry_run else ""
    print(prefix + message)


def _rel(path: Path, state: _State) -> str:
    resolved = path.resolve(strict=False)
    for base in (state.project.root, state.home):
        try:
            return resolved.relative_to(base.resolve()).as_posix()
        except ValueError:
            continue
    return path.name


def _segments(path: Path) -> tuple[str, ...]:
    return tuple(os.path.normcase(part) for part in path.resolve(strict=False).parts)


def _overlaps(a: Path, b: Path) -> bool:
    sa, sb = _segments(a), _segments(b)
    return sa == sb or sa[: len(sb)] == sb or sb[: len(sa)] == sa


def _same_path(a: Path, b: Path) -> bool:
    return _segments(a) == _segments(b)


def _looks_like_legacy_global_project(path: Path) -> bool:
    if not path.is_dir():
        return False
    return any((path / name).exists() for name in LEGACY_GLOBAL_MARKERS)


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise MigrationError(f"无法运行 git：{exc}") from exc


def _repo_root(project_dir: Path) -> Path:
    where = Path(project_dir)
    if not where.exists():
        raise MigrationError(f"项目目录不存在：{where}")
    proc = _git(where, "rev-parse", "--show-toplevel")
    top = proc.stdout.strip()
    if proc.returncode != 0 or not top:
        raise MigrationError("不在 git 仓库内：请用 --project-dir 指向业务仓库")
    return Path(top).resolve()


def _remote_key(root: Path) -> str:
    proc = _git(root, "remote", "get-url", "origin")
    url = proc.stdout.strip() if proc.returncode == 0 else ""
    if not url:
        proc = _git(root, "remote")
        remotes = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        if not remotes:
            raise MigrationError(
                "当前仓库没有 git remote，无法识别项目：请添加网络 remote，或用 --project-key 指定"
            )
        if len(remotes) > 1:
            raise MigrationError(
                f"当前仓库有多个 remote（{', '.join(remotes)}）且没有 origin，"
                "请配置 origin，或用 --project-key 指定"
            )
        proc = _git(root, "remote", "get-url", remotes[0])
        url = proc.stdout.strip() if proc.returncode == 0 else ""
        if not url:
            raise MigrationError(f"无法读取 git remote {remotes[0]} 的地址，请用 --project-key 指定")
    return normalize_remote(url)


def _validate_workspace(value: str, *, label: str = "workspace") -> str:
    text = value or ""
    if not text or "/" in text or "\\" in text or text in {".", ".."}:
        raise MigrationError(f"{label} 必须是单段目录名：{value!r}")
    if len(text) > 1 and text[1] == ":":
        raise MigrationError(f"{label} 必须是单段目录名：{value!r}")
    return validate_key(text)


def _same_file(a: Path, b: Path) -> bool:
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
        return filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def _archive_path(ws: Path, rel: str, source: Path | None = None) -> Path:
    base = ws / ".migrated" / Path(rel)
    if not base.exists():
        return base
    if source is not None and source.is_file() and base.is_file() and _same_file(source, base):
        return base
    candidate = base.with_name(base.name + ".1")
    index = 1
    while candidate.exists():
        if source is not None and source.is_file() and candidate.is_file() and _same_file(source, candidate):
            return candidate
        index += 1
        candidate = base.with_name(f"{base.name}.{index}")
    return candidate


def _archive_conflict(src: Path, ws: Path, rel: str, state: _State) -> None:
    archive = _archive_path(ws, rel, src)
    if state.dry_run:
        _log(f"冲突：保留已有 {rel}，旧文件将备份到 {archive}", state)
    else:
        if archive.exists() and src.is_file() and archive.is_file() and _same_file(src, archive):
            src.unlink()
        else:
            archive.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(archive))
        _log(f"冲突：保留已有 {rel}，旧文件备份到 {archive}", state)
    state.result.conflicts.append(rel)
    state.mark_changed()


def _merge_personal_yaml(src: Path, dest: Path, state: _State, rel: str) -> None:
    try:
        src_data = yaml.safe_load(src.read_text(encoding="utf-8")) or {}
        dest_data = yaml.safe_load(dest.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        state.result.warnings.append(f"{dest.name} 无法解析，未合并，旧文件已备份")
        _archive_conflict(src, state.project.workspace, dest.name, state)
        return
    if not isinstance(src_data, dict) or not isinstance(dest_data, dict):
        state.result.warnings.append(f"{dest.name} 顶层不是映射，未合并，旧文件已备份")
        _archive_conflict(src, state.project.workspace, dest.name, state)
        return
    differing = [
        str(key)
        for key in sorted(src_data, key=str)
        if key not in dest_data or dest_data[key] != src_data[key]
    ]
    added = [key for key in src_data if key not in dest_data]
    if added:
        if state.dry_run:
            _log(f"合并 {dest.name}：将补充键 {', '.join(map(str, added))}", state)
        else:
            merged = dict(dest_data)
            for key in added:
                merged[key] = src_data[key]
            dest.write_text(
                yaml.safe_dump(merged, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
    for key in differing:
        entry = f"{dest.name}:{key}"
        if entry not in state.result.merged:
            state.result.merged.append(entry)
    if differing:
        _log(f"合并 {dest.name}：差异键 {', '.join(differing)}（已有值保留）", state)
    archive = _archive_path(state.project.workspace, dest.name, src)
    if state.dry_run:
        _log(f"留档旧 {dest.name} 到 {archive}", state)
    else:
        if archive.exists() and archive.is_file() and _same_file(src, archive):
            src.unlink()
        else:
            archive.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(archive))
    state.mark_changed()


def _merge_personal_env(src: Path, dest: Path, state: _State) -> None:
    try:
        src_values = config.load_env(src)
        dest_values = config.load_env(dest)
    except (OSError, UnicodeDecodeError, config.ConfigError):
        _add_warning(state, ".env 无法读取或解码，未合并，旧文件已备份")
        _archive_conflict(src, state.project.workspace, ".env", state)
        return
    differing = [
        key
        for key in sorted(src_values)
        if key not in dest_values or dest_values[key] != src_values[key]
    ]
    missing = [key for key in src_values if key not in dest_values]
    if missing:
        if state.dry_run:
            _log(f"合并 .env：将补充键 {', '.join(missing)}", state)
        else:
            text = dest.read_text(encoding="utf-8")
            if text and not text.endswith("\n"):
                text += "\n"
            text += "".join(f"{key}={src_values[key]}\n" for key in missing)
            dest.write_text(text, encoding="utf-8")
    for key in differing:
        entry = f".env:{key}"
        if entry not in state.result.merged:
            state.result.merged.append(entry)
    if differing:
        _log(f"合并 .env：差异键 {', '.join(differing)}（已有值保留）", state)
    archive = _archive_path(state.project.workspace, ".env", src)
    if state.dry_run:
        _log(f"留档旧 .env 到 {archive}", state)
    else:
        if archive.exists() and archive.is_file() and _same_file(src, archive):
            src.unlink()
        else:
            archive.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(archive))
    state.mark_changed()


def _robocopy_move(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        args = [str(src), str(dest), "/E", "/MOVE", "/IS", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/R:1", "/W:1"]
    elif src.name == dest.name:
        args = [str(src.parent), str(dest.parent), src.name, "/MOV", "/IS", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/R:1", "/W:1"]
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        src.unlink()
        return
    proc = subprocess.run(
        ["robocopy", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode >= 8 or src.exists():
        raise OSError(
            f"robocopy 移动失败（退出码 {proc.returncode}）：{src} -> {dest}"
        )


def _move_path(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.rename(src, dest)
        return
    except OSError:
        if IS_WINDOWS and src.is_dir():
            _robocopy_move(src, dest)
        else:
            shutil.move(str(src), str(dest))


def _is_token_cache(name: str) -> bool:
    return name.startswith(".token") and name.endswith(".json")


def _is_state_file(name: str) -> bool:
    lower = name.lower()
    return lower == "state.json" or lower.endswith("_state.json") or "_state_" in lower


def _legacy_script_route(path: Path, rel_prefix: str, state: _State) -> tuple[Path, bool] | None:
    if _is_token_cache(path.name):
        return state.project.local / path.name, True
    if _is_state_file(path.name):
        return state.project.workspace / rel_prefix / path.name, False
    return None


def _move_file(
    src: Path,
    dest: Path,
    *,
    rel: str,
    state: _State,
    personal: bool = False,
) -> bool:
    if not src.is_file():
        return False
    if dest.exists():
        if dest.is_file() and _same_file(src, dest):
            if state.dry_run:
                _log(f"目标已存在且内容相同，将删除旧文件 {src}", state)
            else:
                src.unlink()
                _log(f"目标已存在且内容相同，删除旧文件 {src}", state)
            state.mark_changed()
            return True
        if personal and src.name == "personal.yaml" and dest.is_file():
            _merge_personal_yaml(src, dest, state, rel)
            return True
        if personal and src.name == ".env" and dest.is_file():
            _merge_personal_env(src, dest, state)
            return True
        _archive_conflict(src, state.project.workspace, rel, state)
        return True
    if state.dry_run:
        _log(f"搬运 {src} -> {dest}", state)
    else:
        _move_path(src, dest)
        _log(f"搬运 {src} -> {dest}", state)
    state.result.moved.append(dest)
    if dest == state.project.assets or state.project.assets in dest.parents:
        state.assets_planned = True
    state.mark_changed()
    return True


def _prune_empty(path: Path) -> bool:
    if not path.is_dir():
        return False
    for child in sorted(path.iterdir()):
        if child.is_dir():
            _prune_empty(child)
    if not any(path.iterdir()):
        path.rmdir()
        return True
    return False


def _move_tree_contents(
    src_dir: Path,
    dest_dir: Path,
    *,
    rel_prefix: str,
    state: _State,
    skip_top: tuple[str, ...] = (),
    skip_pycache: bool = False,
    scripts_mode: bool = False,
    _depth: int = 0,
) -> bool:
    if not src_dir.is_dir():
        return False
    moved_any = False
    can_dir_move = (
        not scripts_mode
        and not skip_top
        and not (skip_pycache and _has_pycache(src_dir))
    )
    if can_dir_move and not dest_dir.exists():
        if state.dry_run:
            _log(f"搬运 {src_dir} -> {dest_dir}", state)
            state.result.moved.append(dest_dir)
            _mark_assets(dest_dir, state)
            state.mark_changed()
            return True
        _move_path(src_dir, dest_dir)
        _log(f"搬运 {src_dir} -> {dest_dir}", state)
        state.result.moved.append(dest_dir)
        _mark_assets(dest_dir, state)
        state.mark_changed()
        return True

    for child in sorted(src_dir.iterdir()):
        if skip_pycache and child.name == "__pycache__":
            if not state.dry_run:
                shutil.rmtree(child)
            state.mark_changed()
            moved_any = True
            continue
        if _depth == 0 and child.name in skip_top:
            continue
        child_rel = f"{rel_prefix}/{child.name}" if rel_prefix else child.name
        if child.is_dir():
            if _move_tree_contents(
                child,
                dest_dir / child.name,
                rel_prefix=child_rel,
                state=state,
                skip_pycache=skip_pycache,
                scripts_mode=scripts_mode,
                _depth=_depth + 1,
            ):
                moved_any = True
        elif child.is_file():
            route = _legacy_script_route(child, rel_prefix, state) if scripts_mode else None
            if route is not None:
                dest, personal_file = route
                if _move_file(
                    child,
                    dest,
                    rel=child_rel,
                    state=state,
                    personal=personal_file,
                ):
                    moved_any = True
            elif _move_file(child, dest_dir / child.name, rel=child_rel, state=state):
                moved_any = True
    if not state.dry_run and src_dir.is_dir():
        _prune_empty(src_dir)
    return moved_any


def _has_pycache(path: Path) -> bool:
    for child in path.iterdir():
        if child.is_dir():
            if child.name == "__pycache__":
                return True
            if _has_pycache(child):
                return True
    return False


def _mark_assets(dest: Path, state: _State) -> None:
    assets = state.project.assets
    if dest == assets or assets in dest.parents:
        state.assets_planned = True


def _move_into_assets(src: Path, rel: str, state: _State) -> None:
    _move_file(src, state.project.assets / rel, rel=rel, state=state)


def _move_browser_runtime(
    src_browser: Path,
    state: _State,
    *,
    embedded: bool,
) -> None:
    if not src_browser.is_dir():
        return
    workspace = state.project.workspace
    oldid = state.legacy_id or ""
    profiles = src_browser / "profiles"
    if profiles.is_dir():
        dest = workspace / "browser" / "profiles"
        id_dir = profiles / oldid if oldid else None
        if id_dir is not None and id_dir.is_dir():
            _move_tree_contents(
                id_dir, dest, rel_prefix="browser/profiles", state=state, skip_pycache=True
            )
        if embedded:
            for child in sorted(profiles.iterdir()):
                if id_dir is not None and child.name == oldid and child.is_dir():
                    continue
                if child.is_dir():
                    _move_tree_contents(
                        child,
                        dest / child.name,
                        rel_prefix=f"browser/profiles/{child.name}",
                        state=state,
                        skip_pycache=True,
                    )
                elif child.is_file():
                    _move_file(
                        child,
                        dest / child.name,
                        rel=f"browser/profiles/{child.name}",
                        state=state,
                    )
        if not state.dry_run:
            _prune_empty(profiles)

    for name in RUNTIME_BROWSER_DIRS:
        base = src_browser / name
        if not base.is_dir():
            continue
        dest = workspace / "browser" / name
        if embedded:
            for child in sorted(base.iterdir()):
                if child.is_dir():
                    if oldid and child.name == oldid:
                        _move_tree_contents(
                            child,
                            dest,
                            rel_prefix=f"browser/{name}",
                            state=state,
                            skip_pycache=True,
                        )
                    else:
                        _move_tree_contents(
                            child,
                            dest / child.name,
                            rel_prefix=f"browser/{name}/{child.name}",
                            state=state,
                            skip_pycache=True,
                        )
                elif child.is_file():
                    _move_file(
                        child,
                        dest / child.name,
                        rel=f"browser/{name}/{child.name}",
                        state=state,
                    )
        else:
            id_dir = base / oldid if oldid else None
            if id_dir is not None and id_dir.is_dir():
                _move_tree_contents(
                    id_dir, dest, rel_prefix=f"browser/{name}", state=state, skip_pycache=True
                )
        if not state.dry_run:
            _prune_empty(base)

    if not state.dry_run:
        _prune_empty(src_browser)


def _prune_file_parents(path: Path, stop: Path) -> None:
    current = path
    while current != stop and current != current.parent:
        if current.is_dir() and not any(current.iterdir()):
            current.rmdir()
            current = current.parent
        else:
            break


def _finish_old_dir(path: Path, state: _State, *, label: str) -> None:
    if not path.exists():
        return
    if state.dry_run:
        return
    if path.is_dir():
        _prune_empty(path)
        if path.exists():
            leftovers = [p for p in path.rglob("*") if p.is_file()]
            for item in leftovers:
                state.result.warnings.append(
                    f"旧目录仍有未识别文件（未删除）：{_rel(item, state)}"
                )
            if not leftovers and not any(path.iterdir()):
                path.rmdir()
    elif path.is_file():
        path.unlink()
    state.mark_changed()


def _migrate_legacy_project(
    src: Path,
    state: _State,
    *,
    origin: str,
    same_dir: bool = False,
) -> None:
    if not src.is_dir():
        return
    _log(f"发现旧项目目录（{origin}）：{src}", state)
    for name in SHARED_FILES:
        path = src / name
        if path.is_file():
            _move_into_assets(path, name, state)
    for rel in SHARED_DIRS:
        path = src / rel
        if path.is_dir():
            skip_top = ("state.json",) if rel == "scripts" else ()
            _move_tree_contents(
                path,
                state.project.assets / rel,
                rel_prefix=rel,
                state=state,
                skip_top=skip_top,
                skip_pycache=True,
                scripts_mode=(rel == "scripts"),
            )
    for rel in SHARED_BROWSER_FILES:
        path = src / rel
        if path.is_file():
            _move_into_assets(path, rel, state)

    if not same_dir:
        for name in PERSONAL_FILES:
            path = src / name
            if path.is_file():
                _move_file(
                    path,
                    state.project.local / name,
                    rel=name,
                    state=state,
                    personal=name in {"personal.yaml", ".env"},
                )
        for path in sorted(src.iterdir()):
            if path.is_file() and path.name not in PERSONAL_FILES and _is_token_cache(path.name):
                _move_file(
                    path,
                    state.project.local / path.name,
                    rel=path.name,
                    state=state,
                    personal=True,
                )

    workspace = state.project.workspace
    for name in ("ledger.csv", "state.json"):
        path = src / name
        if path.is_file():
            _move_file(path, workspace / name, rel=name, state=state)
    for path in sorted(src.iterdir()):
        if path.is_file() and path.name != "state.json" and _is_state_file(path.name):
            _move_file(
                path,
                workspace / "scripts" / path.name,
                rel=f"scripts/{path.name}",
                state=state,
            )
    script_state = src / "scripts" / "state.json"
    if script_state.is_file():
        _move_file(
            script_state,
            workspace / "state.json",
            rel="scripts/state.json",
            state=state,
        )
    reports = src / "reports"
    if reports.is_dir():
        _move_tree_contents(
            reports,
            workspace / "reports",
            rel_prefix="reports",
            state=state,
            skip_pycache=True,
        )
    _move_browser_runtime(src / "browser", state, embedded=True)
    if not same_dir:
        _finish_old_dir(src, state, label=origin)


def _discover_candidates(root: Path, home: Path, project: Project) -> list[str]:
    # 旧布局检测：扫描内嵌与旧全局布局下的旧项目 ID 目录。
    candidates: set[str] = set()
    embedded = root / ".data-tools" / "projects"
    if embedded.is_dir():
        for child in embedded.iterdir():
            if child.is_dir():
                candidates.add(child.name)
    global_projects = home / "projects"
    if global_projects.is_dir():
        for child in global_projects.iterdir():
            if not child.is_dir():
                continue
            if _overlaps(child, project.local) and not _same_path(child, project.local):
                continue
            if _looks_like_legacy_global_project(child):
                candidates.add(child.name)
    return sorted(candidates)


def _has_legacy_paths(root: Path, home: Path, project: Project, legacy_id: str) -> bool:
    # 旧布局检测：仓库内嵌 .data-tools/projects/<旧ID>/ 及旧全局布局目录。
    embedded = root / ".data-tools" / "projects" / legacy_id
    if embedded.is_dir():
        return True
    global_project = home / "projects" / legacy_id
    if global_project.is_dir() and _looks_like_legacy_global_project(global_project):
        if _same_path(global_project, project.local) or not _overlaps(global_project, project.local):
            return True
    for legacy_dir in ("reports", "templates"):
        if (home / legacy_dir / legacy_id).is_dir():
            return True
    for base in (
        home / "browser" / "profiles" / legacy_id,
        home / "browser" / "state" / legacy_id,
    ):
        if base.is_dir():
            return True
    for base in (
        root / ".data-tools" / "reports" / legacy_id,
        root / ".data-tools" / "templates" / legacy_id,
        root / ".data-tools" / "browser" / "profiles" / legacy_id,
        root / ".data-tools" / "browser" / "state" / legacy_id,
    ):
        if base.is_dir():
            return True
    return False


def _warn_uncovered(base: Path, allowed: set[str], home: Path, warnings: list[str]) -> None:
    if not base.is_dir():
        return
    for child in sorted(base.iterdir()):
        if child.name in allowed:
            continue
        if child.is_file():
            warnings.append(f"旧公共目录仍留在原位：{child.relative_to(home).as_posix()}")
            continue
        files = [p for p in child.rglob("*") if p.is_file()]
        if files:
            for item in sorted(files):
                warnings.append(f"旧公共目录仍留在原位：{item.relative_to(home).as_posix()}")
        else:
            warnings.append(f"旧公共目录仍留在原位：{child.relative_to(home).as_posix()}")


def _migrate_identified_legacy(root: Path, home: Path, state: _State) -> None:
    project = state.project
    oldid = state.legacy_id
    if not oldid:
        return
    # 旧布局检测：定位内嵌与旧全局布局的旧项目目录。
    embedded_old = root / ".data-tools" / "projects" / oldid
    global_old = home / "projects" / oldid
    same_dir = _same_path(global_old, project.local)
    if _overlaps(global_old, project.local) and not same_dir:
        global_old = None  # type: ignore[assignment]
    if global_old is not None and not _looks_like_legacy_global_project(global_old):
        global_old = None  # type: ignore[assignment]

    _migrate_legacy_project(embedded_old, state, origin="内嵌旧布局")
    if global_old is not None:
        _migrate_legacy_project(
            global_old, state, origin="全局旧布局", same_dir=same_dir
        )
        if not same_dir and not state.dry_run:
            _prune_empty(global_old.parent)

    assets = project.assets
    workspace = project.workspace

    # 仓库内嵌旧布局：reports/<旧ID>、templates/<旧ID>、browser 运行产物
    embedded_reports = assets / "reports"
    if embedded_reports.is_dir():
        id_reports = embedded_reports / oldid
        if id_reports.is_dir():
            _move_tree_contents(
                id_reports, workspace / "reports", rel_prefix="reports", state=state, skip_pycache=True
            )
        for child in sorted(embedded_reports.iterdir()):
            if child.name == oldid and child.is_dir():
                continue
            if child.is_dir():
                # 旧布局检测：跳过 .data-tools/projects/ 下的旧项目容器目录。
                if child.name in {p.name for p in (root / ".data-tools" / "projects").glob("*") if p.is_dir()}:
                    continue
                _move_tree_contents(
                    child,
                    workspace / "reports" / child.name,
                    rel_prefix=f"reports/{child.name}",
                    state=state,
                    skip_pycache=True,
                )
            elif child.is_file():
                _move_file(
                    child,
                    workspace / "reports" / child.name,
                    rel=f"reports/{child.name}",
                    state=state,
                )
        if not state.dry_run:
            _finish_old_dir(embedded_reports, state, label="内嵌旧布局")

    embedded_templates = assets / "templates"
    if embedded_templates.is_dir():
        id_templates = embedded_templates / oldid
        if id_templates.is_dir():
            _move_tree_contents(
                id_templates,
                assets / "templates",
                rel_prefix="templates",
                state=state,
                skip_pycache=True,
            )
            if not state.dry_run:
                _finish_old_dir(id_templates, state, label="内嵌旧布局")

    embedded_browser = assets / "browser"
    if embedded_browser.is_dir():
        _move_browser_runtime(embedded_browser, state, embedded=True)
        if not state.dry_run:
            _prune_empty(embedded_browser)

    for name in EMBEDDED_RUNTIME_DIRS:
        runtime_dir = assets / name
        if runtime_dir.is_dir():
            _move_tree_contents(
                runtime_dir,
                workspace / name,
                rel_prefix=name,
                state=state,
                skip_pycache=True,
            )
            if not state.dry_run:
                _finish_old_dir(runtime_dir, state, label="内嵌旧布局")

    # 全局旧布局：reports/<旧ID>、templates/<旧ID>、browser profiles/state（及按 id 分目录的产物）
    global_reports = home / "reports"
    id_reports = global_reports / oldid
    if id_reports.is_dir():
        _move_tree_contents(
            id_reports, workspace / "reports", rel_prefix="reports", state=state, skip_pycache=True
        )
        if not state.dry_run:
            _finish_old_dir(id_reports, state, label="全局旧布局")
    global_templates = home / "templates"
    id_templates = global_templates / oldid
    if id_templates.is_dir():
        _move_tree_contents(
            id_templates, assets / "templates", rel_prefix="templates", state=state, skip_pycache=True
        )
        if not state.dry_run:
            _finish_old_dir(id_templates, state, label="全局旧布局")

    global_browser = home / "browser"
    if global_browser.is_dir():
        for name in ("profiles",) + RUNTIME_BROWSER_DIRS:
            id_dir = global_browser / name / oldid
            if id_dir.is_dir():
                dest_name = "profiles" if name == "profiles" else name
                _move_tree_contents(
                    id_dir,
                    workspace / "browser" / dest_name,
                    rel_prefix=f"browser/{dest_name}",
                    state=state,
                    skip_pycache=True,
                )
                if not state.dry_run:
                    _finish_old_dir(id_dir, state, label="全局旧布局")
            if name in PUBLIC_BROWSER_DIRS:
                _warn_uncovered(
                    global_browser / name, {oldid}, home, state.result.warnings
                )
        if not state.dry_run:
            for name in ("profiles",) + RUNTIME_BROWSER_DIRS:
                _prune_empty(global_browser / name)
            _prune_empty(global_browser)
    if global_reports.is_dir():
        _warn_uncovered(global_reports, {oldid}, home, state.result.warnings)
        if not state.dry_run:
            _prune_empty(global_reports)
    if global_templates.is_dir() and not state.dry_run:
        _prune_empty(global_templates)
    if not state.dry_run:
        # 清理搬空的旧内嵌 projects/reports/templates 容器
        _prune_empty(assets / "projects")
        _prune_empty(assets / "reports")
        _prune_empty(assets / "templates")


def _archive_invalid_old_config(old_path: Path, state: _State) -> None:
    archive = _archive_path(state.project.workspace, "config.yaml", old_path)
    if state.dry_run:
        _log(f"旧配置无法解析，将备份到 {archive}", state)
    else:
        if archive.exists() and archive.is_file() and _same_file(old_path, archive):
            old_path.unlink()
        else:
            archive.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old_path), str(archive))
        _log(f"旧配置无法解析，已从共享目录移出并备份到 {archive}", state)
    _add_warning(
        state,
        f"旧配置无法解析，已从共享目录移出并备份到 {archive}，未合并到全局配置",
    )
    state.mark_changed()


def _merge_configs(root: Path, home: Path, state: _State) -> None:
    old_path = root / ".data-tools" / "config.yaml"
    target = home / "config.yaml"

    target_data: dict = {}
    target_exists = target.is_file()
    if target_exists:
        try:
            loaded = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            state.result.warnings.append(f"全局配置无法解析，未合并：{_rel(target, state)}")
            return
        if isinstance(loaded, dict):
            target_data = loaded
        else:
            state.result.warnings.append(f"全局配置顶层不是映射，未合并：{_rel(target, state)}")
            return

    write_changed = False
    # 旧布局：旧 config.yaml 的 default_project 已废弃，从全局配置中移除。
    if "default_project" in target_data:
        target_data.pop("default_project", None)
        write_changed = True
        state.mark_changed()

    old_exists = old_path.is_file()
    old_to_delete = False
    if old_exists:
        try:
            old_data = yaml.safe_load(old_path.read_text(encoding="utf-8")) or {}
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            _archive_invalid_old_config(old_path, state)
            old_data = None
        else:
            if not isinstance(old_data, dict):
                _archive_invalid_old_config(old_path, state)
                old_data = None
        if isinstance(old_data, dict):
            old_dt = old_data.get("data_tools")
            if isinstance(old_dt, dict):
                target_dt = target_data.get("data_tools")
                if not isinstance(target_dt, dict):
                    target_dt = {}
                new_keys = {key: value for key, value in old_dt.items() if key not in target_dt}
                if new_keys:
                    target_data["data_tools"] = {**target_dt, **new_keys}
                    write_changed = True
                    _log(
                        f"并入旧更新设置到全局配置，键：{', '.join(map(str, new_keys))}",
                        state,
                    )
                elif "data_tools" not in target_data and target_dt:
                    target_data["data_tools"] = target_dt
                    write_changed = True
            old_to_delete = True

    if write_changed and (target_exists or target_data):
        if state.dry_run:
            _log(f"将更新全局配置 {target}", state)
        else:
            try:
                home.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    yaml.safe_dump(target_data, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
            except OSError as exc:
                _add_warning(state, f"无法写入全局配置 {target}，旧配置未删除：{exc}")
                state.mark_changed()
                return
        state.mark_changed()

    if old_to_delete:
        if state.dry_run:
            _log(f"将删除旧配置 {old_path}", state)
        else:
            old_path.unlink()
            _log(f"删除旧配置 {old_path}", state)
        state.mark_changed()


def _remove_path(path: Path, state: _State) -> bool:
    if not path.exists():
        return False
    if state.dry_run:
        _log(f"将删除 {path}", state)
    else:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        _log(f"删除 {path}", state)
    state.mark_changed()
    return True


def _looks_like_old_tool_copy(path: Path) -> bool:
    if not path.is_dir():
        return False
    if (path / "VERSION").is_file() or (path / "scripts" / "sync_project.py").is_file():
        return True
    return (path / "runtime").is_dir() and (path / "requirements.txt").is_file()


def _has_generated_marker(path: Path) -> bool:
    try:
        return GENERATED in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def _remove_generated_skill(path: Path, state: _State, *, is_dir: bool) -> None:
    if is_dir:
        skill = path / "SKILL.md"
        if not path.is_dir() or not skill.is_file() or not _has_generated_marker(skill):
            return
        if state.dry_run:
            _log(f"将删除 {skill}", state)
            state.mark_changed()
            return
        skill.unlink()
        _log(f"删除 {skill}", state)
        if not any(path.iterdir()):
            path.rmdir()
        state.mark_changed()
        return
    if path.is_file() and _has_generated_marker(path):
        _remove_path(path, state)


def _cleanup_repo(root: Path, state: _State) -> None:
    tool_copy = root / "data-tools"
    if tool_copy.exists():
        if _looks_like_old_tool_copy(tool_copy):
            _remove_path(tool_copy, state)
        else:
            _add_warning(
                state,
                "data-tools 目录不像是旧工具副本，已保留（请人工确认）：data-tools",
            )

    names = skill_names(TOOLS_DIR)
    for name in names:
        _remove_generated_skill(root / ".claude" / "skills" / name, state, is_dir=True)
        _remove_generated_skill(root / ".dsh" / "skills" / name, state, is_dir=True)
        _remove_generated_skill(
            root / ".cursor" / "rules" / f"{name}.mdc", state, is_dir=False
        )

    agents = root / "AGENTS.md"
    if agents.is_file():
        try:
            text = agents.read_text(encoding="utf-8", errors="surrogateescape")
            pattern = re.compile(rf"{re.escape(BEGIN)}.*?{re.escape(END)}\n?", re.S)
            if pattern.search(text):
                updated = pattern.sub("", text)
                if state.dry_run:
                    _log(f"将从 {agents} 移除 data-tools 块", state)
                elif updated.strip():
                    agents.write_text(
                        updated.rstrip() + "\n",
                        encoding="utf-8",
                        errors="surrogateescape",
                    )
                else:
                    agents.unlink()
                state.mark_changed()
        except OSError as exc:
            _add_warning(state, f"无法清理 {agents}，已跳过：{exc}")

    gitignore = root / ".gitignore"
    if gitignore.is_file():
        try:
            text = gitignore.read_text(encoding="utf-8", errors="surrogateescape")
            block = re.compile(
                r"(?ms)^[ \t]*#[ \t]*data-tools:begin[^\n]*(?:\n|$).*?"
                r"^[ \t]*#[ \t]*data-tools:end[^\n]*(?:\n|$)"
            )
            updated = block.sub("", text) if block.search(text) else text
            lines = updated.splitlines(keepends=True)
            stripped = [line for line in lines if line.strip() not in {".data-tools/", "/.data-tools/"}]
            if len(stripped) != len(lines):
                updated = "".join(stripped)
            removed = len(stripped) != len(lines) or block.search(text)
            if removed:
                updated = updated.rstrip("\n") + "\n" if updated.strip() else ""
                if state.dry_run:
                    _log(f"将从 {gitignore} 移除 data-tools 块", state)
                else:
                    gitignore.write_text(
                        updated, encoding="utf-8", errors="surrogateescape"
                    )
                state.mark_changed()
        except OSError as exc:
            _add_warning(state, f"无法清理 {gitignore}，已跳过：{exc}")

    _remove_path(root / ".data-tools" / ".update-check.json", state)


def _ensure_guard_gitignore(state: _State) -> None:
    assets = state.project.assets
    if not (assets.is_dir() or state.assets_planned):
        return
    path = assets / ".gitignore"
    desired = GUARD_GITIGNORE.splitlines()
    if not path.exists():
        if state.dry_run:
            _log(f"将写入 {path}", state)
        else:
            assets.mkdir(parents=True, exist_ok=True)
            path.write_text(GUARD_GITIGNORE, encoding="utf-8")
            _log(f"写入 {path}", state)
        state.mark_changed()
        return
    try:
        text = path.read_text(encoding="utf-8", errors="surrogateescape")
    except OSError as exc:
        _add_warning(state, f"无法读取 {path}，已跳过补充忽略项：{exc}")
        return
    present = {line.strip() for line in text.splitlines()}
    missing = [line for line in desired if line not in present]
    if not missing:
        return
    if state.dry_run:
        _log(f"将补充 {path}：{', '.join(missing)}", state)
    else:
        prefix = text if not text or text.endswith("\n") else text + "\n"
        try:
            path.write_text(
                prefix + "\n".join(missing) + "\n",
                encoding="utf-8",
                errors="surrogateescape",
            )
        except OSError as exc:
            _add_warning(state, f"无法写入 {path}，已跳过补充忽略项：{exc}")
            return
        _log(f"补充 {path}：{', '.join(missing)}", state)
    state.mark_changed()


def _load_personal_yaml(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _read_legacy_personal(root: Path, home: Path, state: _State) -> dict[str, Any]:
    # 旧布局检测/读取：从旧位置读取个人值，供 report.yaml 路径转换使用。
    project = state.project
    sources = [project.local / "personal.yaml"]
    if state.legacy_id:
        sources.append(root / ".data-tools" / "projects" / state.legacy_id / "personal.yaml")
        global_old = home / "projects" / state.legacy_id
        if not _overlaps(global_old, project.local):
            sources.append(global_old / "personal.yaml")
    merged: dict[str, Any] = {}
    for path in sources:
        for key, value in _load_personal_yaml(path).items():
            merged.setdefault(key, value)
    return merged


def _transform_source(dest: Path, state: _State, name: str) -> Path | None:
    if dest.is_file():
        return dest
    if not state.dry_run or not state.legacy_id:
        return None
    # 旧布局检测：dry-run 时从旧 .data-tools/projects/<旧ID>/ 位置了解待转换文件。
    candidates = (
        state.project.root / ".data-tools" / "projects" / state.legacy_id / name,
        state.home / "projects" / state.legacy_id / name,
    )
    for candidate in candidates:
        if name == "personal.yaml" and _overlaps(candidate.parent, state.project.local):
            continue
        if candidate.is_file():
            return candidate
    return None


def _as_repo_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else [value]


def _local_git_key(path_text: str) -> str | None:
    try:
        proc = _git(Path(path_text), "remote", "get-url", "origin")
    except MigrationError:
        return None
    if proc.returncode != 0:
        return None
    url = proc.stdout.strip()
    if not url:
        return None
    try:
        return normalize_remote(url)
    except ProjectError:
        return None


def _redact_url(url: str) -> str:
    return re.sub(r"//[^/]*@", "//", url)


def _convert_repo_entry(entry: Any) -> tuple[str | None, str | None]:
    if not isinstance(entry, str):
        return (
            None,
            "report.yaml 的仓库条目无法转换为项目 key，已保留原值，请人工检查 report.yaml",
        )
    text = entry.strip()
    if PLACEHOLDER_ONLY.fullmatch(text):
        return None, f"report.yaml 的 git.repos 占位符无法解析，已保留原值：{text}"
    try:
        return normalize_remote(text), None
    except ProjectError:
        pass
    try:
        return validate_key(text), None
    except ProjectError:
        pass
    if LOCAL_PATH.match(text):
        key = _local_git_key(text)
        if key is not None:
            return key, None
    return None, "report.yaml 的仓库路径无法转换为项目 key，已保留原值，请人工检查 report.yaml"


def _add_warning(state: _State, message: str) -> None:
    if message not in state.result.warnings:
        state.result.warnings.append(message)


def _convert_report_yaml(assets: Path, state: _State) -> None:
    dest = assets / "report.yaml"
    source = _transform_source(dest, state, "report.yaml")
    if source is None:
        return
    try:
        data = yaml.safe_load(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        _add_warning(state, "report.yaml 无法解析，未转换 git.repos")
        return
    if data is None:
        return
    if not isinstance(data, dict):
        _add_warning(state, "report.yaml 顶层不是映射，未转换 git.repos")
        return
    git = data.get("git")
    if not isinstance(git, dict) or "repos" not in git:
        return

    raw = git["repos"]
    warnings: list[str] = []

    def expand(items: list[Any]) -> list[Any]:
        expanded: list[Any] = []
        for item in items:
            if isinstance(item, str) and item.strip() in {"${REPORT_REPOS}", "${REPO_PATH}"}:
                name = item.strip()[2:-1]
                value = state.legacy_personal.get(name)
                if value is None:
                    warnings.append(
                        f"report.yaml 的 git.repos 引用了 ${{{name}}}，但未找到旧个人值"
                    )
                    expanded.append(item)
                else:
                    expanded.extend(_as_repo_list(value))
            else:
                expanded.append(item)
        return expanded

    if isinstance(raw, str):
        baseline = [raw]
        items = expand(baseline)
    elif isinstance(raw, list):
        baseline = list(raw)
        items = expand(baseline)
    else:
        _add_warning(state, "report.yaml 的 git.repos 不是列表或占位符，未转换")
        return

    converted: list[Any] = []
    display: list[str] = []
    seen: set[str] = set()
    for item in items:
        key, warning = _convert_repo_entry(item)
        if warning:
            warnings.append(warning)
        if key is not None:
            final: Any = key
            shown = key
        else:
            final = item.strip() if isinstance(item, str) else item
            shown = "（未转换项已隐藏）"
        if isinstance(final, str):
            if final in seen:
                continue
            seen.add(final)
        converted.append(final)
        display.append(shown)

    if (
        isinstance(raw, str)
        and PLACEHOLDER_ONLY.fullmatch(raw.strip())
        and items == baseline
    ):
        new_value: Any = raw
    else:
        new_value = converted

    if new_value != raw:
        git["repos"] = new_value
        shown_value = _redact_url(new_value) if isinstance(new_value, str) else display
        if state.dry_run:
            _log(f"将转换 {dest} 的 git.repos：{shown_value}", state)
        else:
            dest.write_text(
                yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
                encoding="utf-8",
            )
            _log(f"转换 {dest} 的 git.repos：{shown_value}", state)
            state.mark_changed()
    for warning in warnings:
        _add_warning(state, warning)


def _strip_git_hosts_repo_path(assets: Path, state: _State) -> None:
    dest = assets / "git_hosts.yaml"
    source = _transform_source(dest, state, "git_hosts.yaml")
    if source is None:
        return
    try:
        data = yaml.safe_load(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        _add_warning(state, "git_hosts.yaml 无法解析，未移除 repo_path")
        return
    if not isinstance(data, dict) or "repo_path" not in data:
        return
    data.pop("repo_path", None)
    _add_warning(state, "已移除 git_hosts.yaml 的 repo_path（将使用当前仓库根）")
    if state.dry_run:
        _log(f"将移除 {dest} 的 repo_path", state)
    else:
        dest.write_text(
            yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
        _log(f"移除 {dest} 的 repo_path", state)
        state.mark_changed()


def _clean_personal_config(state: _State) -> None:
    if state.dry_run:
        present = [key for key in DEPRECATED_PERSONAL_KEYS if key in state.legacy_personal]
        if present:
            _log(f"将从 personal.yaml 移除废弃键 {', '.join(present)}", state)
        return
    path = state.project.local / "personal.yaml"
    if not path.is_file():
        return
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        _add_warning(state, "personal.yaml 无法解析，未清理废弃键")
        return
    if not isinstance(data, dict):
        _add_warning(state, "personal.yaml 顶层不是映射，未清理废弃键")
        return
    present = [key for key in DEPRECATED_PERSONAL_KEYS if key in data]
    if not present:
        return
    for key in present:
        data.pop(key, None)
    path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    _log(f"从 {path} 移除废弃键 {', '.join(present)}", state)
    state.mark_changed()


def _read_example_keys(path: Path) -> set[str] | None:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return None
    if not isinstance(data, dict):
        return None
    raw = data.get("keys")
    if raw is None:
        return set()
    if not isinstance(raw, dict):
        return None
    return {str(key) for key in raw}


def _ensure_examples(assets: Path, state: _State) -> None:
    example = assets / "personal.example.yaml"
    env_example = assets / ".env.example"
    deprecated = set(DEPRECATED_PERSONAL_KEYS)

    if state.dry_run:
        example_source = _transform_source(example, state, "personal.example.yaml")
        if example_source is None:
            _log(f"将重建 {example}", state)
        else:
            keys = _read_example_keys(example_source)
            if keys is None:
                _add_warning(state, "personal.example.yaml 无法解析，未自动重建")
            elif deprecated & keys:
                _log(f"将重建 {example}", state)
        if _transform_source(env_example, state, ".env.example") is None:
            _log(f"将写入 {env_example}", state)
        return

    needs_rebuild = not example.exists()
    if example.exists():
        keys = _read_example_keys(example)
        if keys is None:
            _add_warning(state, "personal.example.yaml 无法解析，未自动重建")
        elif deprecated & keys:
            needs_rebuild = True
    if needs_rebuild:
        try:
            personal.write_example(state.project, force=True)
        except (personal.PersonalConfigError, OSError) as exc:
            _add_warning(state, f"无法重建 {example}：{exc}")
        else:
            _log(f"重建 {example}", state)
            state.mark_changed()

    if not env_example.exists():
        assets.mkdir(parents=True, exist_ok=True)
        env_example.write_text(ENV_EXAMPLE_TEMPLATE, encoding="utf-8")
        _log(f"写入 {env_example}", state)
        state.mark_changed()


def _post_move_transforms(root: Path, state: _State) -> None:
    """搬运完成后转换 report.yaml、清理 repo_path 与废弃个人键、重建示例文件。"""
    assets = state.project.assets
    if not assets.is_dir() and not state.assets_planned:
        return
    _convert_report_yaml(assets, state)
    _strip_git_hosts_repo_path(assets, state)
    _clean_personal_config(state)
    _ensure_examples(assets, state)


def _scan_risks(root: Path, state: _State) -> list[str]:
    """对即将提交的共享资产做个人值漂移检查与敏感信息模式扫描。"""
    if state.dry_run:
        return []
    project = state.project
    assets = project.assets
    if not assets.is_dir():
        return []
    risks: list[str] = []
    seen: set[str] = set()

    def add(text: str) -> None:
        if text not in seen:
            seen.add(text)
            risks.append(text)

    try:
        report = personal.check(project)
    except personal.PersonalConfigError as exc:
        _add_warning(state, f"个人配置检查失败：{exc}")
    else:
        for capability, cap in report.capabilities.items():
            if cap.status == "invalid":
                for item in cap.drift:
                    _add_warning(state, f"个人配置检查失败（{capability}）：{item.message}")
        drifts = list(report.drift)
        for capability in report.capabilities.values():
            drifts.extend(capability.drift)
        for item in drifts:
            if item.kind in RISK_DRIFT_KINDS:
                add(f"{item.file}: {item.message}")

    for path, lineno, label in check_secrets.scan([assets]):
        add(f"{path}:{lineno}: {label}")
    return risks


def _tracked_old_path(root: Path, rel: str, names: set[str]) -> bool:
    path = Path(rel)
    if path.parts and path.parts[0] == "data-tools":
        return True
    full = root / path
    if full.is_file():
        return _has_generated_marker(full)
    if (
        len(path.parts) == 4
        and path.parts[0] in (".claude", ".dsh")
        and path.parts[1] == "skills"
        and path.parts[3] == "SKILL.md"
    ):
        return path.parts[2] in names
    if (
        len(path.parts) == 3
        and path.parts[:2] == (".cursor", "rules")
        and path.suffix == ".mdc"
    ):
        return path.stem in names
    return False


def _check_tracked(root: Path, result: MigrationResult) -> None:
    proc = _git(
        root,
        "ls-files",
        "--",
        "data-tools",
        ".claude/skills",
        ".cursor/rules",
        ".dsh/skills",
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return
    names = set(skill_names(TOOLS_DIR))
    paths = [
        line
        for line in proc.stdout.splitlines()
        if line.strip() and _tracked_old_path(root, line, names)
    ]
    if paths:
        result.warnings.append(
            "以下旧路径仍被 git 跟踪，请执行 git rm -r --cached 移出：" + ", ".join(paths)
        )


def _run(
    project_dir: Path,
    *,
    project_key: str | None = None,
    legacy_project_id: str | None = None,
    workspace: str | None = None,
    dry_run: bool = False,
) -> tuple[MigrationResult, bool]:
    root = _repo_root(project_dir)
    if project_key:
        key = validate_key(project_key)
    else:
        env_key = os.getenv("DATA_TOOLS_PROJECT_KEY")
        if env_key:
            key = validate_key(env_key)
        else:
            key = _remote_key(root)
    if workspace is not None:
        ws_name = _validate_workspace(workspace)
    else:
        env_workspace = os.getenv("DATA_TOOLS_WORKSPACE")
        if env_workspace:
            ws_name = _validate_workspace(env_workspace, label="DATA_TOOLS_WORKSPACE")
        else:
            ws_name = workspace_id(root)
    home = config.data_home().resolve()
    assets = root / ".data-tools"
    local = home.joinpath("projects", *key.split("/"))
    ws = local / "workspaces" / ws_name
    assets_resolved = assets.resolve()
    if home == assets_resolved or assets_resolved in home.parents:
        raise MigrationError(
            "DATA_TOOLS_HOME 不能指向业务仓库的 .data-tools/ 共享资产目录；"
            "请改到独立目录，例如 <仓库>/.data-tools-local"
        )
    project = Project(key=key, root=root, assets=assets, local=local, workspace=ws)
    result = MigrationResult()
    state = _State(
        project=project,
        home=home,
        legacy_id=None,
        dry_run=dry_run,
        result=result,
    )

    candidates = _discover_candidates(root, home, project)
    if legacy_project_id is not None:
        oldid = legacy_project_id.strip()
        if not oldid or "/" in oldid or "\\" in oldid or oldid in {".", ".."}:
            raise MigrationError(f"非法的 legacy project id：{legacy_project_id!r}")
        if not _has_legacy_paths(root, home, project, oldid):
            raise MigrationError(f"未找到旧项目目录：{oldid}")
        state.legacy_id = oldid
    elif len(candidates) > 1:
        raise MigrationError(
            "发现多个旧项目目录，请用 --legacy-project-id 指定："
            + ", ".join(candidates)
        )
    elif candidates:
        state.legacy_id = candidates[0]

    state.legacy_personal = _read_legacy_personal(root, home, state)
    _migrate_identified_legacy(root, home, state)
    _merge_configs(root, home, state)
    _post_move_transforms(root, state)
    _cleanup_repo(root, state)
    _check_tracked(root, result)
    _ensure_guard_gitignore(state)
    if not dry_run:
        try:
            register_repo(project.key, project.root)
        except OSError as exc:
            result.warnings.append(f"无法登记仓库到 repos.yaml：{exc}")
    result.risks.extend(_scan_risks(root, state))
    return result, state.changed


def migrate(
    project_dir: Path,
    *,
    project_key: str | None = None,
    legacy_project_id: str | None = None,
    workspace: str | None = None,
    dry_run: bool = False,
) -> MigrationResult:
    result, _ = _run(
        Path(project_dir),
        project_key=project_key,
        legacy_project_id=legacy_project_id,
        workspace=workspace,
        dry_run=dry_run,
    )
    return result


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="把旧布局的业务仓库迁移到新布局")
    parser.add_argument("--project-dir", default=".")
    parser.add_argument("--project-key")
    parser.add_argument("--legacy-project-id")
    parser.add_argument("--workspace")
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        result, changed = _run(
            Path(args.project_dir),
            project_key=args.project_key,
            legacy_project_id=args.legacy_project_id,
            workspace=args.workspace,
            dry_run=args.dry_run,
        )
    except (MigrationError, ProjectError) as exc:
        print(f"[迁移] {exc}", file=sys.stderr)
        return EXIT_ERROR
    for warning in result.warnings:
        print(f"[警告] {warning}")
    for conflict in result.conflicts:
        print(f"[冲突] {conflict}")
    if result.risks and not args.dry_run:
        for risk in result.risks:
            print(f"[风险] {risk}")
        print("发现需要先处理的共享文件问题，处理干净前不要提交 .data-tools/。")
        return EXIT_RISK
    if not args.dry_run and changed:
        print("下一步：检查 git status，把 .data-tools/ 下的共享资产提交并推送。")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
