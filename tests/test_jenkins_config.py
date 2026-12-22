import pytest
import yaml

from runtime.jenkins.config import (
    JenkinsConfigError,
    load_jenkins_config,
    read_token,
    save_credentials,
)

FAKE = "fake-jenkins-token-123"  # noqa: secrets

FULL_YAML = """
jenkins:
  base_url: http://jenkins.example.com
  user: liushihao
  token_key: JENKINS_TOKEN
modules:
  order-service:
    paths: [order-service/]
    jobs: {dev: b2d-order-dev}
    params: {BRANCH: "{branch}"}
  pay-service:
    paths: [pay-service/]
    jobs: {dev: b2d-pay-dev}
"""


def _write(project, text):
    (project.assets / "jenkins.yaml").write_text(text, encoding="utf-8")
    return project


def test_load_reads_modules_in_yaml_order(project_env):
    _write(project_env, FULL_YAML)
    cfg = load_jenkins_config(project_env)
    assert [m.name for m in cfg.modules] == ["order-service", "pay-service"]
    assert cfg.baseline == "origin/dev"
    assert cfg.build_timeout_minutes == 30
    assert cfg.base_url == "http://jenkins.example.com"
    assert cfg.modules[0].jobs == {"dev": "b2d-order-dev"}
    assert cfg.modules[0].params == {"BRANCH": "{branch}"}
    assert cfg.modules[1].params == {}


def test_load_missing_file_names_path(project_env):
    with pytest.raises(JenkinsConfigError) as exc:
        load_jenkins_config(project_env)
    assert "jenkins.yaml" in str(exc.value)


@pytest.mark.parametrize("missing", ["base_url", "user", "token_key"])
def test_load_rejects_missing_required_fields(project_env, missing):
    data = yaml.safe_load(FULL_YAML)
    del data["jenkins"][missing]
    _write(project_env, yaml.safe_dump(data))
    with pytest.raises(JenkinsConfigError) as exc:
        load_jenkins_config(project_env)
    assert missing in str(exc.value)


def test_load_rejects_module_without_jobs_or_paths(project_env):
    data = yaml.safe_load(FULL_YAML)
    del data["modules"]["order-service"]["jobs"]
    _write(project_env, yaml.safe_dump(data))
    with pytest.raises(JenkinsConfigError):
        load_jenkins_config(project_env)

    data = yaml.safe_load(FULL_YAML)
    data["modules"]["order-service"]["paths"] = [""]
    _write(project_env, yaml.safe_dump(data))
    with pytest.raises(JenkinsConfigError):
        load_jenkins_config(project_env)


def test_load_allows_empty_modules(project_env):
    _write(
        project_env,
        "jenkins:\n  base_url: http://jenkins.example.com\n  user: u\n  token_key: JENKINS_TOKEN\n",
    )
    assert load_jenkins_config(project_env).modules == []


def test_read_token_missing_reports_key_only(project_env):
    (project_env.local / ".env").write_text("OTHER=value-should-not-leak\n", encoding="utf-8")
    with pytest.raises(JenkinsConfigError) as exc:
        read_token(project_env, "JENKINS_TOKEN")
    assert "JENKINS_TOKEN" in str(exc.value)
    assert "value-should-not-leak" not in str(exc.value)


def test_read_token_returns_value(project_env):
    (project_env.local / ".env").write_text(f"JENKINS_TOKEN={FAKE}\n", encoding="utf-8")
    assert read_token(project_env, "JENKINS_TOKEN") == FAKE


def test_save_credentials_creates_yaml_and_env(project_env):
    save_credentials(project_env, "http://jenkins.example.com", "liushihao", FAKE)
    text = (project_env.assets / "jenkins.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    assert data["jenkins"] == {
        "base_url": "http://jenkins.example.com",
        "user": "${JENKINS_USER}",
        "token_key": "JENKINS_TOKEN",
    }
    assert data["modules"] == {}
    assert data["baseline"] == "origin/dev"
    assert FAKE not in text
    assert not (project_env.local / "jenkins.yaml").exists()
    assert (
        yaml.safe_load((project_env.local / "personal.yaml").read_text(encoding="utf-8"))[
            "JENKINS_USER"
        ]
        == "liushihao"
    )
    assert f"JENKINS_TOKEN={FAKE}" in (project_env.local / ".env").read_text(encoding="utf-8")
    assert not (project_env.assets / ".env").exists()


def test_save_credentials_preserves_existing_modules(project_env):
    data = yaml.safe_load(FULL_YAML)
    data["baseline"] = "origin/test"
    _write(project_env, yaml.safe_dump(data))
    save_credentials(project_env, "http://new.example.com", "newuser", FAKE)
    saved = yaml.safe_load((project_env.assets / "jenkins.yaml").read_text(encoding="utf-8"))
    assert saved["baseline"] == "origin/test"
    assert list(saved["modules"]) == ["order-service", "pay-service"]
    assert saved["jenkins"]["base_url"] == "http://new.example.com"
    assert saved["jenkins"]["user"] == "${JENKINS_USER}"
    assert "newuser" not in (project_env.assets / "jenkins.yaml").read_text(encoding="utf-8")
    assert (
        yaml.safe_load((project_env.local / "personal.yaml").read_text(encoding="utf-8"))[
            "JENKINS_USER"
        ]
        == "newuser"
    )


def test_save_credentials_env_edge_cases(project_env):
    env = project_env.local / ".env"

    env.write_text("OTHER=1", encoding="utf-8")  # 无结尾换行
    save_credentials(project_env, "http://j.example.com", "u", FAKE)
    assert env.read_text(encoding="utf-8").splitlines() == ["OTHER=1", f"JENKINS_TOKEN={FAKE}"]

    env.write_text("JENKINS_TOKEN=old\nOTHER=1\n", encoding="utf-8")  # 旧值被替换
    save_credentials(project_env, "http://j.example.com", "u", FAKE)
    lines = env.read_text(encoding="utf-8").splitlines()
    assert lines.count(f"JENKINS_TOKEN={FAKE}") == 1
    assert not any("old" in line for line in lines)
    assert "OTHER=1" in lines

    save_credentials(project_env, "http://j.example.com", "u", FAKE + "\n")  # 换行被去掉
    assert f"JENKINS_TOKEN={FAKE}\n" in env.read_text(encoding="utf-8")
    assert f"JENKINS_TOKEN={FAKE}\n\n" not in env.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "text",
    [
        "jenkins: [unclosed",
        "- just\n- a list\n",
        "jenkins: oops\n",
        "jenkins: {base_url: http://j.example.com, user: u, token_key: K}\nmodules: oops\n",
        "jenkins: {base_url: http://j.example.com, user: u, token_key: K}\nbuild_timeout_minutes: soon\n",
        "jenkins: {base_url: http://j.example.com, user: u, token_key: K}\n"
        "modules: {m: {paths: oops, jobs: {dev: j}}}\n",
        "jenkins: {base_url: http://j.example.com, user: u, token_key: K}\n"
        "modules: {m: {paths: [a/], jobs: oops}}\n",
    ],
)
def test_malformed_yaml_raises_config_error_not_traceback(project_env, text):
    _write(project_env, text)
    with pytest.raises(JenkinsConfigError):
        load_jenkins_config(project_env)


PLACEHOLDER_JENKINS = """
jenkins:
  base_url: http://jenkins.example.com
  user: ${JENKINS_USER}
  token_key: JENKINS_TOKEN
modules:
  order-service:
    paths: [order-service/]
    jobs: {dev: b2d-order-dev}
"""


def test_load_substitutes_personal_user(project_env):
    _write(project_env, PLACEHOLDER_JENKINS)
    (project_env.local / "personal.yaml").write_text(
        "JENKINS_USER: liushihao\n", encoding="utf-8"
    )
    cfg = load_jenkins_config(project_env)
    assert cfg.user == "liushihao"


def test_load_missing_personal_guides_setup(project_env):
    _write(project_env, PLACEHOLDER_JENKINS)
    with pytest.raises(JenkinsConfigError, match="project-setup"):
        load_jenkins_config(project_env)


def test_save_credentials_placeholder_mode_writes_personal_and_preserves_shared(project_env):
    _write(project_env, PLACEHOLDER_JENKINS)
    warnings = save_credentials(
        project_env, "http://jenkins.example.com", "liushihao", FAKE
    )
    data = yaml.safe_load((project_env.assets / "jenkins.yaml").read_text(encoding="utf-8"))
    assert data["jenkins"]["user"] == "${JENKINS_USER}"
    assert data["modules"]
    assert (
        yaml.safe_load((project_env.local / "personal.yaml").read_text(encoding="utf-8"))[
            "JENKINS_USER"
        ]
        == "liushihao"
    )
    assert f"JENKINS_TOKEN={FAKE}" in (project_env.local / ".env").read_text(encoding="utf-8")
    assert warnings == []


def test_save_credentials_legacy_literal_mode_migrates_to_placeholder(project_env):
    _write(project_env, FULL_YAML)
    warnings = save_credentials(
        project_env, "http://new.example.com", "newuser", FAKE
    )
    shared = (project_env.assets / "jenkins.yaml").read_text(encoding="utf-8")
    assert "${JENKINS_USER}" in shared
    assert "newuser" not in shared and "liushihao" not in shared
    assert warnings and "占位符" in warnings[0]
    assert (
        yaml.safe_load((project_env.local / "personal.yaml").read_text(encoding="utf-8"))[
            "JENKINS_USER"
        ]
        == "newuser"
    )
