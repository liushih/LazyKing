from pathlib import Path

import pytest
import yaml

from runtime.git_host.config import (
    GitHostConfigError,
    load_git_host_config,
    read_token,
    save_user_tag,
)

YAML = """user_tag: lsh
host:
  kind: gitlab
  base_url: http://git.example.com
  project_path: grp/demo
  token_key: GITLAB_TOKEN_DEMO
branches:
  dev: dev
  test: test
  prod: prod
rules:
  forbid_commit_paths: [pom.xml, vite.config.ts]
"""

FAKE_TOKEN = "fake-token-value-for-tests"


@pytest.fixture
def project(project_env):
    (project_env.assets / "git_hosts.yaml").write_text(YAML, encoding="utf-8")
    (project_env.local / ".env").write_text(
        f"GITLAB_TOKEN_DEMO={FAKE_TOKEN}\n", encoding="utf-8"
    )
    return project_env


def _write_yaml(project, text):
    (project.assets / "git_hosts.yaml").write_text(text, encoding="utf-8")


def test_loads_host_and_rules(project):
    cfg = load_git_host_config(project)
    assert cfg.kind == "gitlab" and cfg.project_path == "grp/demo"
    assert cfg.user_tag == "lsh"
    assert cfg.forbid_commit_paths == ["pom.xml", "vite.config.ts"]
    assert cfg.repo_path == project.root


def test_repo_path_read_from_yaml_when_present(project):
    _write_yaml(project, "repo_path: C:/project/demo\n" + YAML)
    assert load_git_host_config(project).repo_path == Path("C:/project/demo")


def test_reads_token_from_project_env(project):
    assert read_token(project, "GITLAB_TOKEN_DEMO") == FAKE_TOKEN


def test_missing_token_names_key_only(project):
    with pytest.raises(GitHostConfigError) as exc:
        read_token(project, "GITHUB_TOKEN_NOPE")
    assert "GITHUB_TOKEN_NOPE" in str(exc.value)
    assert FAKE_TOKEN not in str(exc.value)


def test_unknown_host_kind_rejected(project):
    _write_yaml(project, YAML.replace("kind: gitlab", "kind: bitbucket"))
    with pytest.raises(GitHostConfigError, match="bitbucket"):
        load_git_host_config(project)


def test_save_user_tag_blank_is_refused(project):
    _write_yaml(project, YAML.replace("user_tag: lsh", "user_tag: "))
    with pytest.raises(GitHostConfigError, match="user_tag"):
        save_user_tag(project, "zhang")
    assert "user_tag: zhang" not in (
        project.assets / "git_hosts.yaml"
    ).read_text(encoding="utf-8")


def test_save_user_tag_missing_line_is_refused(project):
    _write_yaml(project, YAML.replace("user_tag: lsh\n", ""))
    with pytest.raises(GitHostConfigError, match="user_tag"):
        save_user_tag(project, "zhang")
    assert "user_tag:" not in (
        project.assets / "git_hosts.yaml"
    ).read_text(encoding="utf-8")


def test_save_user_tag_refuses_literal_shared_value(project):
    with pytest.raises(GitHostConfigError, match="user_tag"):
        save_user_tag(project, "zhang")
    assert "user_tag: lsh" in (
        project.assets / "git_hosts.yaml"
    ).read_text(encoding="utf-8")


def test_missing_user_tag_is_empty_not_default(project):
    _write_yaml(project, YAML.replace("user_tag: lsh", "user_tag: "))
    assert load_git_host_config(project).user_tag == ""


PLACEHOLDER_YAML = (
    "user_tag: ${USER_TAG}\n"
    "host: {kind: gitlab, base_url: http://g, project_path: a/b, token_key: T}\n"
)


def _placeholder_project(project_env, extra=""):
    (project_env.assets / "git_hosts.yaml").write_text(
        PLACEHOLDER_YAML + extra, encoding="utf-8"
    )
    return project_env


def test_load_substitutes_personal_values(project_env):
    project = _placeholder_project(project_env)
    (project.local / "personal.yaml").write_text(
        "USER_TAG: lsh\n", encoding="utf-8"
    )
    cfg = load_git_host_config(project)
    assert cfg.user_tag == "lsh"
    assert cfg.repo_path == project.root


def test_load_missing_personal_guides_setup(project_env):
    _placeholder_project(project_env)
    with pytest.raises(GitHostConfigError, match="project-setup"):
        load_git_host_config(project_env)


def test_repo_path_placeholder_without_personal_raises(project_env):
    project = _placeholder_project(project_env, "repo_path: ${REPO_PATH}\n")
    (project.local / "personal.yaml").write_text(
        "USER_TAG: lsh\n", encoding="utf-8"
    )
    with pytest.raises(GitHostConfigError, match="REPO_PATH"):
        load_git_host_config(project)


def test_repo_path_placeholder_rejected_even_with_personal(project_env):
    project = _placeholder_project(project_env, "repo_path: ${REPO_PATH}\n")
    (project.local / "personal.yaml").write_text(
        "USER_TAG: lsh\nREPO_PATH: C:/x\n", encoding="utf-8"
    )
    with pytest.raises(GitHostConfigError, match="REPO_PATH"):
        load_git_host_config(project)


def test_empty_repo_path_uses_project_root(project_env):
    project = _placeholder_project(project_env, 'repo_path: ""\n')
    (project.local / "personal.yaml").write_text(
        "USER_TAG: lsh\n", encoding="utf-8"
    )
    assert load_git_host_config(project).repo_path == project.root


def test_save_user_tag_writes_personal_in_placeholder_mode(project_env):
    project = _placeholder_project(project_env)
    (project.assets / "personal.example.yaml").write_text(
        "version: 1\nkeys: {USER_TAG: {description: 标识}}\n", encoding="utf-8"
    )
    save_user_tag(project, "zhang")
    assert (
        yaml.safe_load((project.local / "personal.yaml").read_text(encoding="utf-8"))[
            "USER_TAG"
        ]
        == "zhang"
    )
    assert "USER_TAG" in (project.local / "personal.yaml").read_text(encoding="utf-8")
    assert "${USER_TAG}" in (
        project.assets / "git_hosts.yaml"
    ).read_text(encoding="utf-8")


def test_default_branch_target_defaults_to_test(project):
    assert load_git_host_config(project).default_branch_target == "test"


def test_reads_default_branch_target(project):
    _write_yaml(
        project,
        YAML.replace("rules:\n", "rules:\n  default_branch_target: dev\n"),
    )
    assert load_git_host_config(project).default_branch_target == "dev"


def test_prod_default_branch_target_is_allowed(project):
    _write_yaml(
        project,
        YAML.replace("rules:\n", "rules:\n  default_branch_target: prod\n"),
    )
    assert load_git_host_config(project).default_branch_target == "prod"


def test_uat_default_branch_target_is_allowed(project):
    _write_yaml(
        project,
        YAML.replace("rules:\n", "rules:\n  default_branch_target: uat\n"),
    )
    assert load_git_host_config(project).default_branch_target == "uat"


def test_missing_rules_section_defaults_to_test(project_env):
    (project_env.assets / "git_hosts.yaml").write_text(
        "user_tag: lsh\n"
        "host: {kind: gitlab, base_url: http://g, project_path: a/b, token_key: T}\n",
        encoding="utf-8",
    )
    assert load_git_host_config(project_env).default_branch_target == "test"


def test_invalid_default_branch_target_rejected(project):
    _write_yaml(
        project,
        YAML.replace("rules:\n", "rules:\n  default_branch_target: main\n"),
    )
    with pytest.raises(GitHostConfigError, match="default_branch_target"):
        load_git_host_config(project)


def test_empty_default_branch_target_rejected(project):
    _write_yaml(
        project,
        YAML.replace("rules:\n", 'rules:\n  default_branch_target: ""\n'),
    )
    with pytest.raises(GitHostConfigError, match="default_branch_target"):
        load_git_host_config(project)
