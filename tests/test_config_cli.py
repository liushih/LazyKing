import io
import json
import sys

import pytest

from scripts import config as config_cli


@pytest.fixture
def project(project_env):
    assets = project_env.assets
    (assets / "git_hosts.yaml").write_text("user_tag: ${USER_TAG}\n", encoding="utf-8")
    (assets / "personal.example.yaml").write_text(
        "version: 1\nkeys:\n  USER_TAG:\n    description: 标识\n", encoding="utf-8"
    )
    (assets / ".env.example").write_text("JENKINS_TOKEN=\n", encoding="utf-8")
    (assets / "jenkins.yaml").write_text(
        "jenkins:\n  base_url: http://j\n  user: u\n  token_key: JENKINS_TOKEN\n",
        encoding="utf-8",
    )
    return project_env


def test_check_json_exit_2_when_capability_missing(project, capsys):
    code = config_cli.main(["check", "--capability", "git", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 2
    assert payload["capabilities"]["git"]["status"] == "missing"


def test_check_without_capability_does_not_fail_on_missing(project, capsys):
    assert config_cli.main(["check"]) == 0
    assert "USER_TAG" in capsys.readouterr().out


def test_check_without_project_detects_repo(project, capsys):
    code = config_cli.main(["check", "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["project"] == "github.com/demo/app"
    assert payload["capabilities"]["git"]["status"] == "missing"


def test_invalid_project_key_returns_2(project, capsys):
    assert config_cli.main(["--project", "../escape", "check"]) == 2
    assert "[配置]" in capsys.readouterr().out


def test_set_writes_value(project, capsys):
    assert config_cli.main(["set", "USER_TAG=lsh"]) == 0
    assert "已写入 personal.yaml" in capsys.readouterr().out
    assert (project.local / "personal.yaml").exists()
    assert not (project.assets / "personal.yaml").exists()


def test_set_secret_never_prints_value(project, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO("secret-value\n"))
    assert config_cli.main(["set-secret", "JENKINS_TOKEN"]) == 0
    out = capsys.readouterr().out
    assert "secret-value" not in out
    assert "JENKINS_TOKEN" in out


def test_example_write_creates_file(project, capsys):
    path = project.assets / "personal.example.yaml"
    path.unlink()
    assert config_cli.main(["example", "--write"]) == 0
    assert path.exists()


def test_invalid_yaml_exit_3(project, capsys):
    (project.assets / "jenkins.yaml").write_text("jenkins: [unclosed\n", encoding="utf-8")
    assert config_cli.main(["check", "--capability", "jenkins"]) == 3


def test_non_utf8_env_exit_3(project, capsys):
    (project.local / ".env").write_bytes(b"TOKEN=\xff\n")
    assert config_cli.main(["check", "--capability", "jenkins"]) == 3
    assert "无法读取或不是 UTF-8" in capsys.readouterr().out
