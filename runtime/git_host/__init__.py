"""托管平台适配器的选择与构造。"""

from __future__ import annotations

from runtime.project import Project

from .base import GitHost
from .config import load_git_host_config, read_token
from .gitee import GiteeHost
from .github import GitHubHost
from .gitlab import GitLabHost

DEFAULT_BASE_URL = {
    "github": "https://api.github.com",
    "gitee": "https://gitee.com",
}

_HOSTS = {
    "github": GitHubHost,
    "gitee": GiteeHost,
    "gitlab": GitLabHost,
}


def get_host(project: Project) -> GitHost:
    cfg = load_git_host_config(project)
    token = read_token(project, cfg.token_key)
    base_url = _base_url(cfg)
    return _HOSTS[cfg.kind](base_url, cfg.project_path, token)


def _base_url(cfg) -> str:
    return cfg.base_url or DEFAULT_BASE_URL.get(cfg.kind, "")
