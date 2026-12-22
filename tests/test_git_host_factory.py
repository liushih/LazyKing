import pytest

from runtime.git_host import get_host
from runtime.git_host.config import GitHostConfigError
from runtime.git_host.github import GitHubHost
from runtime.git_host.gitee import GiteeHost
from runtime.git_host.gitlab import GitLabHost


def _write_config(project, kind, token_key="TOKEN_KEY", env_line="TOKEN_KEY=fake-x"):
    (project.assets / "git_hosts.yaml").write_text(
        f"""user_tag: lsh
host:
  kind: {kind}
  base_url: http://h
  project_path: a/b
  token_key: {token_key}
branches: {{dev: dev, test: test, prod: prod}}
rules:
  forbid_commit_paths: []
""",
        encoding="utf-8",
    )
    (project.local / ".env").write_text(env_line + "\n", encoding="utf-8")
    return project


@pytest.mark.parametrize("kind,cls", [("gitlab", GitLabHost), ("github", GitHubHost), ("gitee", GiteeHost)])
def test_factory_picks_class_by_kind(project_env, kind, cls):
    project = _write_config(project_env, kind)
    assert isinstance(get_host(project), cls)


def test_factory_fails_when_token_missing(project_env):
    project = _write_config(project_env, "gitlab", token_key="MISSING_KEY", env_line="OTHER=1")
    with pytest.raises(GitHostConfigError, match="MISSING_KEY"):
        get_host(project)


def test_github_default_base_url_when_unset(project_env):
    (project_env.assets / "git_hosts.yaml").write_text(
        "user_tag: lsh\nhost:\n  kind: github\n  project_path: a/b\n  token_key: TOKEN_KEY\n"
        "branches: {dev: dev}\nrules:\n  forbid_commit_paths: []\n",
        encoding="utf-8",
    )
    (project_env.local / ".env").write_text("TOKEN_KEY=fake-x\n", encoding="utf-8")
    assert get_host(project_env).base_url == "https://api.github.com"


def test_gitee_default_base_url_when_unset(project_env):
    (project_env.assets / "git_hosts.yaml").write_text(
        "user_tag: lsh\nhost:\n  kind: gitee\n  project_path: a/b\n  token_key: TOKEN_KEY\n"
        "branches: {dev: dev}\nrules:\n  forbid_commit_paths: []\n",
        encoding="utf-8",
    )
    (project_env.local / ".env").write_text("TOKEN_KEY=fake-x\n", encoding="utf-8")
    assert get_host(project_env).base_url == "https://gitee.com"
