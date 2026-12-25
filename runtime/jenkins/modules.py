"""由改动文件推断要构建的模块，并检查分支是否已推送。"""

from __future__ import annotations

import subprocess
from pathlib import Path

from .config import ModuleSpec


class ModulesError(Exception):
    pass


def _norm(path: str) -> str:
    path = path.replace("\\", "/")
    return path[2:] if path.startswith("./") else path


def _match_len(file: str, prefix: str) -> int:
    base = prefix.replace("\\", "/").rstrip("/")
    if file == base or file.startswith(base + "/"):
        return len(base)
    return -1


def infer_modules(
    changed: list[str], modules: list[ModuleSpec]
) -> tuple[list[ModuleSpec], list[str]]:
    hit_names: set[str] = set()
    unmapped: list[str] = []
    for raw in changed:
        file = _norm(raw)
        best_len, best = -1, None
        for module in modules:
            for prefix in module.paths:
                length = _match_len(file, prefix)
                if length > best_len:
                    best_len, best = length, module
        if best is None:
            unmapped.append(raw)
        else:
            hit_names.add(best.name)
    return [m for m in modules if m.name in hit_names], unmapped


def _git(repo: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise ModulesError(detail[-1] if detail else f"git {args[0]} 失败")
    return result.stdout.strip()


def changed_files(repo: Path, baseline: str) -> list[str]:
    try:
        base = _git(repo, "merge-base", baseline, "HEAD")
    except ModulesError as exc:
        raise ModulesError(f"无法与基线 {baseline} 比较：{exc}") from None
    out = _git(repo, "diff", "--name-only", base, "HEAD")
    return [line for line in out.splitlines() if line.strip()]


def unpushed_commits(repo: Path, branch: str) -> int | None:
    if not _git(repo, "rev-parse", "--verify", "-q", f"origin/{branch}", check=False):
        return None
    return int(_git(repo, "rev-list", "--count", f"origin/{branch}..HEAD"))


def current_branch(repo: Path) -> str:
    return _git(repo, "rev-parse", "--abbrev-ref", "HEAD")


def uncommitted_files(repo: Path) -> list[str]:
    """工作区里已修改或未跟踪的文件；Jenkins 构建远端代码，这些不会被构建。"""
    tracked = _git(repo, "diff", "--name-only", "HEAD")
    untracked = _git(repo, "ls-files", "--others", "--exclude-standard")
    return [line for line in (tracked + "\n" + untracked).splitlines() if line.strip()]


def branch_from_ref(ref: str) -> str | None:
    ref = ref.strip()
    if ref.startswith("refs/remotes/"):
        rest = ref[len("refs/remotes/"):]
        _, sep, branch = rest.partition("/")
        return branch or None if sep else None
    if ref.startswith("refs/heads/"):
        return ref[len("refs/heads/"):] or None
    return None


def _git_remote(repo: Path) -> str:
    remotes = [line.strip() for line in _git(repo, "remote").splitlines() if line.strip()]
    if "origin" in remotes:
        return "origin"
    if len(remotes) == 1:
        return remotes[0]
    raise ModulesError("无法确定 Git 远端，不能用 origin 解析 Jenkins 构建分支")


def remote_branch_tip(repo: Path, branch_ref: str) -> str | None:
    """返回 Jenkins 构建分支在当前远端的最新提交；无法解析或远端没有该分支时返回 None。"""
    branch = branch_from_ref(branch_ref)
    if branch is None:
        raise ModulesError(f"无法从 Jenkins 构建分支 {branch_ref} 解析分支名")
    remote = _git_remote(repo)
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), "ls-remote", remote, f"refs/heads/{branch}"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
        )
    except subprocess.TimeoutExpired:
        raise ModulesError(f"读取远端分支 {branch} 超时") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise ModulesError(detail[-1] if detail else f"读取远端分支 {branch} 失败")
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] == f"refs/heads/{branch}":
            return parts[0]
    return None
