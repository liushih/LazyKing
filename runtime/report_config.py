"""加载报告采集配置，按项目资产与本机私有目录解析仓库引用。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import config
from .project import (
    Project,
    ProjectError,
    normalize_remote,
    resolve_repo_ref,
    validate_key,
)

API_VERSIONS = {"auto", "v1", "v2"}


class ReportConfigError(Exception):
    pass


@dataclass
class GitConfig:
    repos: list[Path] = field(default_factory=list)
    authors: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


@dataclass
class ZentaoConfig:
    api: str = "auto"
    base_url: str = ""
    account: str = ""
    password: str = ""
    product_id: int | None = None
    project_ids: list[int] = field(default_factory=list)
    authors: list[str] = field(default_factory=list)


@dataclass
class ReportConfig:
    git: GitConfig = field(default_factory=GitConfig)
    zentao: ZentaoConfig = field(default_factory=ZentaoConfig)


def load_report_config(project: Project) -> ReportConfig:
    path = project.assets / "report.yaml"
    if not path.exists():
        raise ReportConfigError(f"未找到报告配置：{path}")

    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    try:
        data = config.substitute(raw, config.load_values(project.local))
    except config.ConfigError as exc:
        raise ReportConfigError(f"{exc}；缺少个人配置时先运行 project-setup") from exc

    git_raw = data.get("git") or {}
    zentao_raw = data.get("zentao") or {}

    api = str(zentao_raw.get("api") or "auto")
    if api not in API_VERSIONS:
        raise ReportConfigError(f"不支持的禅道 API 版本：{api}")

    repos: list[Path] = []
    missing: list[str] = []
    raw_repos = git_raw.get("repos")
    if isinstance(raw_repos, str):
        raw_repos = [raw_repos.strip()] if raw_repos.strip() else []
    elif raw_repos is None:
        raw_repos = []
    elif not isinstance(raw_repos, list):
        raw_repos = [raw_repos]
    for item in raw_repos:
        if not isinstance(item, str):
            missing.append(_missing_label(item))
            continue
        resolved = resolve_repo_ref(item, current=project)
        if resolved is not None:
            repos.append(resolved)
        else:
            missing.append(_missing_label(item))

    git = GitConfig(
        repos=repos,
        authors=[str(item) for item in (git_raw.get("authors") or [])],
        missing=missing,
    )
    zentao = ZentaoConfig(
        api=api,
        base_url=str(zentao_raw.get("base_url") or ""),
        account=str(zentao_raw.get("account") or ""),
        password=str(zentao_raw.get("password") or ""),
        product_id=_as_int(zentao_raw.get("product_id")),
        project_ids=[_as_int(item) for item in (zentao_raw.get("project_ids") or []) if _as_int(item) is not None],
        authors=[str(item) for item in (zentao_raw.get("authors") or [])],
    )

    if not git.repos and not git.missing and not zentao.base_url:
        raise ReportConfigError("report.yaml 未配置任何数据源")

    return ReportConfig(git=git, zentao=zentao)


def _missing_label(entry: object) -> str:
    """缺失仓库的提示标签：能归一化成项目 key 就用 key，否则用固定占位，不回显原始条目。"""
    if not isinstance(entry, str):
        return "无法识别的仓库条目（请检查 report.yaml）"
    text = entry.strip()
    for normalize in (validate_key, normalize_remote):
        try:
            return normalize(text)
        except ProjectError:
            continue
    return "无法识别的仓库条目（请检查 report.yaml）"


def _as_int(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
