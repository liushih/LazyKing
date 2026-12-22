"""项目级的 git 托管配置与令牌读取。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from runtime import config, personal
from runtime.project import Project

HOST_KINDS = ("github", "gitee", "gitlab")
BRANCH_TARGETS = ("dev", "test", "uat", "prod")


class GitHostConfigError(Exception):
    pass


@dataclass
class GitHostConfig:
    user_tag: str
    repo_path: Path
    kind: str
    base_url: str
    project_path: str
    token_key: str
    branches: dict[str, str] = field(default_factory=dict)
    forbid_commit_paths: list[str] = field(default_factory=list)
    default_branch_target: str = "test"


def load_git_host_config(project: Project) -> GitHostConfig:
    path = project.assets / "git_hosts.yaml"
    if not path.exists():
        raise GitHostConfigError(f"未找到 git_hosts.yaml：{path}")

    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise GitHostConfigError(f"git_hosts.yaml 顶层必须是映射：{path}")
    raw_repo_path = data.get("repo_path")
    if isinstance(raw_repo_path, str) and "${REPO_PATH}" in raw_repo_path:
        raise GitHostConfigError(
            "git_hosts.yaml 的 repo_path 不再支持 ${REPO_PATH}；"
            "请删除 repo_path 行（默认使用当前仓库根）"
        )
    try:
        data = config.substitute(data, config.load_values(project.local))
    except config.ConfigError as exc:
        raise GitHostConfigError(
            f"git_hosts.yaml 变量解析失败：{exc}；缺少个人配置时先运行 project-setup"
        ) from exc
    host = data.get("host") or {}
    kind = str(host.get("kind") or "")
    if kind not in HOST_KINDS:
        raise GitHostConfigError(f"不支持的托管平台 {kind!r}，可选：{', '.join(HOST_KINDS)}")

    rules = data.get("rules") or {}
    raw_target = rules.get("default_branch_target", "test")
    default_target = "test" if raw_target is None else str(raw_target).strip()
    if default_target not in BRANCH_TARGETS:
        raise GitHostConfigError(
            "rules.default_branch_target 只能是 "
            f"{'、'.join(BRANCH_TARGETS)}：{default_target!r}"
        )
    raw_repo = data.get("repo_path")
    repo_path = (
        Path(str(raw_repo))
        if raw_repo is not None and str(raw_repo).strip()
        else project.root
    )
    return GitHostConfig(
        user_tag=str(data.get("user_tag") or ""),
        repo_path=repo_path,
        kind=kind,
        base_url=str(host.get("base_url") or ""),
        project_path=str(host.get("project_path") or ""),
        token_key=str(host.get("token_key") or ""),
        branches={str(k): str(v) for k, v in (data.get("branches") or {}).items()},
        forbid_commit_paths=[str(p) for p in (rules.get("forbid_commit_paths") or [])],
        default_branch_target=default_target,
    )


def read_token(project: Project, token_key: str) -> str:
    env = config.load_env(project.local / ".env")
    value = env.get(token_key, "")
    if not value:
        raise GitHostConfigError(f"缺少令牌 {token_key}，请在项目 .env 中填写")
    return value


def save_user_tag(project: Project, user_tag: str) -> None:
    path = project.assets / "git_hosts.yaml"
    text = path.read_text(encoding="utf-8")
    data = yaml.safe_load(text) or {}
    if not isinstance(data, dict):
        raise GitHostConfigError(f"git_hosts.yaml 顶层必须是映射：{path}")
    if str(data.get("user_tag") or "").strip() == "${USER_TAG}":
        personal.write_known_value(project, "USER_TAG", user_tag)
        return

    updated, count = re.subn(r"^user_tag:.*$", f"user_tag: {user_tag}", text, count=1, flags=re.M)
    if count == 0:
        updated = f"user_tag: {user_tag}\n" + text
    path.write_text(updated, encoding="utf-8")
