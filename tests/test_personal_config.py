import json

import pytest
import yaml

from runtime import personal
from runtime.project import Project


def _project(
    tmp_path,
    *,
    personal_example=None,
    env_example=None,
    personal_yaml=None,
    env_file=None,
):
    root = tmp_path / "repo"
    assets = root / ".data-tools"
    local = tmp_path / "home" / "projects" / "demo"
    assets.mkdir(parents=True, exist_ok=True)
    local.mkdir(parents=True, exist_ok=True)
    if personal_example is not None:
        (assets / "personal.example.yaml").write_text(
            personal_example, encoding="utf-8"
        )
    if env_example is not None:
        (assets / ".env.example").write_text(env_example, encoding="utf-8")
    if personal_yaml is not None:
        (local / "personal.yaml").write_text(personal_yaml, encoding="utf-8")
    if env_file is not None:
        (local / ".env").write_text(env_file, encoding="utf-8")
    return Project(
        key="demo",
        root=root,
        assets=assets,
        local=local,
        workspace=local / "workspaces" / "repo-00000000",
    )


@pytest.fixture
def project(tmp_path):
    return _project(tmp_path)


def test_check_reports_missing_personal_key(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  USER_TAG:\n    description: 标识\n",
        env_example="",
    )
    (project.assets / "git_hosts.yaml").write_text(
        "user_tag: ${USER_TAG}\n", encoding="utf-8"
    )
    report = personal.check(project, "git")
    assert report.capabilities["git"].status == "missing"
    assert [m.key for m in report.capabilities["git"].missing] == ["USER_TAG"]
    assert report.capabilities["git"].missing[0].target == "personal"


def test_check_reports_missing_secret_token_key(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="JENKINS_TOKEN=\n",
        env_file="",
    )
    (project.assets / "jenkins.yaml").write_text(
        "jenkins:\n  base_url: http://j\n  user: u\n  token_key: JENKINS_TOKEN\n",
        encoding="utf-8",
    )
    report = personal.check(project, "jenkins")
    assert [m.key for m in report.capabilities["jenkins"].missing] == ["JENKINS_TOKEN"]
    assert report.capabilities["jenkins"].missing[0].target == "secret"


def test_check_reports_undeclared_placeholder(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="",
    )
    (project.assets / "adapter.yaml").write_text(
        "envs:\n  dev:\n    base_url: ${NEW_VAR}\n", encoding="utf-8"
    )
    report = personal.check(project, "adapter")
    assert any(
        d.kind == "undeclared_variable" and d.key == "NEW_VAR"
        for d in report.capabilities["adapter"].drift
    )


def test_check_reports_duplicate_declaration(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  USER_TAG: {}\n",
        env_example="USER_TAG=\n",
    )
    (project.assets / "git_hosts.yaml").write_text(
        "user_tag: ${USER_TAG}\n", encoding="utf-8"
    )
    report = personal.check(project, "git")
    assert any(
        d.kind == "duplicate_declaration" for d in report.capabilities["git"].drift
    )


def test_check_warns_literal_personal_value(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="",
    )
    (project.assets / "git_hosts.yaml").write_text(
        "user_tag: lsh\nrepo_path: C:/x\n", encoding="utf-8"
    )
    report = personal.check(project, "git")
    assert any(
        d.kind == "literal_personal_value" and d.key == "user_tag"
        for d in report.capabilities["git"].drift
    )


def test_check_warns_absolute_path(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="",
    )
    (project.assets / "report.yaml").write_text(
        "git:\n  repos: []\n  authors: []\n"
        "zentao:\n  base_url: http://z\n  template: C:/project/demo\n",
        encoding="utf-8",
    )
    report = personal.check(project, "report")
    assert any(
        d.kind == "absolute_path" for d in report.capabilities["report"].drift
    )


def test_check_flags_windows_unc_and_parent_relative_paths(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="",
    )
    (project.assets / "report.yaml").write_text(
        "git:\n  repos:\n"
        "    - '\\\\fileserver\\share\\repo'\n"
        "    - 'ordinary text'\n",
        encoding="utf-8",
    )
    (project.assets / "git_hosts.yaml").write_text(
        "user_tag: ${USER_TAG}\nrepo_path: '..\\sibling\\repo'\n", encoding="utf-8"
    )
    report = personal.check(project, "report")
    git = personal.check(project, "git")
    report_msgs = [
        d.message
        for d in report.capabilities["report"].drift
        if d.kind == "absolute_path"
    ]
    git_msgs = [
        d.message for d in git.capabilities["git"].drift if d.kind == "absolute_path"
    ]
    assert any("fileserver" in m for m in report_msgs)
    assert not any("ordinary" in m for m in report_msgs)
    assert any("sibling" in m for m in git_msgs)


def test_check_skips_browser_builtins_and_flow_vars(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  WEB_USERNAME: {}\n",
        env_example="WEB_PASSWORD=\n",
        personal_yaml="WEB_USERNAME: u\n",
        env_file="WEB_PASSWORD=p\n",
    )
    browser = project.assets / "browser"
    (browser / "flows").mkdir(parents=True)
    (browser / "browser.yaml").write_text(
        "envs:\n  dev:\n    base_url: http://localhost\n"
        "login:\n  url: http://localhost/login\n"
        "  username: ${WEB_USERNAME}\n  password: ${WEB_PASSWORD}\n"
        "  steps:\n    - fill: {placeholder: 手机号}\n      value: ${username}\n"
        "    - fill: {placeholder: 密码}\n      value: ${password}\n",
        encoding="utf-8",
    )
    (browser / "flows" / "smoke.yaml").write_text(
        "steps:\n  - goto: ${BASE_URL}/x?order=${order_no}\n", encoding="utf-8"
    )
    report = personal.check(project, "browser")
    keys = {m.key for m in report.capabilities["browser"].missing}
    assert "username" not in keys and "password" not in keys and "order_no" not in keys


def test_check_ignores_dotted_runtime_placeholders(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="",
    )
    (project.assets / "adapter.yaml").write_text(
        "entities:\n  order:\n    steps:\n      - id: create\n        body:\n"
        "          no: ${ctx.external_no}\n",
        encoding="utf-8",
    )
    report = personal.check(project, "adapter")
    assert all(m.key != "ctx" for m in report.capabilities["adapter"].missing)


def test_check_absent_capability(project):
    report = personal.check(project, "git")
    assert report.capabilities["git"].status == "absent"


def test_check_flags_literal_browser_login_values(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="",
    )
    browser = project.assets / "browser"
    browser.mkdir(parents=True)
    (browser / "browser.yaml").write_text(
        "login:\n  url: http://localhost/login\n"
        "  username: alice\n  password: hunter2\n",
        encoding="utf-8",
    )
    report = personal.check(project, "browser")
    keys = {
        d.key
        for d in report.capabilities["browser"].drift
        if d.kind == "literal_personal_value"
    }
    assert keys == {"login.username", "login.password"}


def test_check_invalid_yaml_reports_invalid(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="",
    )
    (project.assets / "jenkins.yaml").write_text("jenkins: [unclosed\n", encoding="utf-8")
    report = personal.check(project, "jenkins")
    assert report.capabilities["jenkins"].status == "invalid"


def test_check_non_utf8_shared_yaml_reports_invalid(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="",
    )
    (project.assets / "browser").mkdir()
    (project.assets / "browser" / "browser.yaml").write_bytes(
        b"login:\n  username: \xff\n"
    )
    report = personal.check(project, "browser")
    assert report.capabilities["browser"].status == "invalid"


def test_check_invalid_personal_yaml_reports_invalid(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  USER_TAG: {}\n",
        env_example="",
    )
    (project.assets / "git_hosts.yaml").write_text(
        "user_tag: ${USER_TAG}\n", encoding="utf-8"
    )
    (project.local / "personal.yaml").write_text("USER_TAG: [\n", encoding="utf-8")
    report = personal.check(project, "git")
    assert report.capabilities["git"].status == "invalid"


def test_check_invalid_personal_yaml_still_reports_shared_drift(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  USER_TAG: {}\n",
        env_example="",
    )
    (project.assets / "git_hosts.yaml").write_text(
        "user_tag: lsh\n", encoding="utf-8"
    )
    (project.local / "personal.yaml").write_bytes(b"USER_TAG: \xff\n")
    report = personal.check(project, "git")
    kinds = {d.kind for d in report.capabilities["git"].drift}
    assert report.capabilities["git"].status == "invalid"
    assert "invalid_personal_yaml" in kinds
    assert "literal_personal_value" in kinds


@pytest.mark.parametrize(
    "bad_file",
    [".env", ".env.example"],
)
def test_check_non_utf8_env_files_report_invalid(tmp_path, bad_file):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  USER_TAG: {}\n",
        env_example="TOKEN=\n",
    )
    (project.assets / "git_hosts.yaml").write_text(
        "user_tag: ${USER_TAG}\n", encoding="utf-8"
    )
    path = project.assets / bad_file if bad_file == ".env.example" else project.local / bad_file
    path.write_bytes(b"TOKEN=\xff\n")
    report = personal.check(project, "git")
    assert report.capabilities["git"].status == "invalid"
    assert any(
        d.kind == "invalid_personal_yaml"
        for d in report.capabilities["git"].drift
    )


def test_report_json_has_no_values(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  USER_TAG: {}\n",
        env_example="",
        personal_yaml="USER_TAG: PERSONAL_VALUE_LEAK\n",
    )
    (project.assets / "git_hosts.yaml").write_text(
        "user_tag: ${USER_TAG}\n", encoding="utf-8"
    )
    payload = json.dumps(
        personal.report_json(personal.check(project, "git")),
        ensure_ascii=False,
    )
    assert "PERSONAL_VALUE_LEAK" not in payload


def test_set_value_writes_personal_yaml(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  USER_TAG: {}\n  REPO_PATH: {}\n",
        env_example="",
    )
    personal.set_value(project, {"USER_TAG": "lsh", "REPO_PATH": "C:/repo"})
    data = yaml.safe_load((project.local / "personal.yaml").read_text(encoding="utf-8"))
    assert data == {"REPO_PATH": "C:/repo", "USER_TAG": "lsh"}


def test_set_value_splits_list(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  GIT_AUTHORS: {type: list}\n",
        env_example="",
    )
    personal.set_value(project, {"GIT_AUTHORS": "liushihao, 刘师豪"})
    data = yaml.safe_load((project.local / "personal.yaml").read_text(encoding="utf-8"))
    assert data["GIT_AUTHORS"] == ["liushihao", "刘师豪"]


def test_set_value_rejects_secret_key(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="JENKINS_TOKEN=\n",
    )
    with pytest.raises(personal.PersonalConfigError, match="set-secret"):
        personal.set_value(project, {"JENKINS_TOKEN": "x"})


def test_set_value_rejects_unknown_key(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="",
    )
    with pytest.raises(personal.PersonalConfigError, match="未在 personal.example.yaml"):
        personal.set_value(project, {"TYPO": "x"})


def test_set_secret_writes_env_only(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="JENKINS_TOKEN=\n",
    )
    personal.set_secret(project, "JENKINS_TOKEN", "secret-value")
    assert "JENKINS_TOKEN=secret-value" in (project.local / ".env").read_text(
        encoding="utf-8"
    )
    assert not (project.local / "personal.yaml").exists()


def test_set_secret_rejects_personal_key(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  USER_TAG: {}\n",
        env_example="",
    )
    with pytest.raises(personal.PersonalConfigError, match=".env.example"):
        personal.set_secret(project, "USER_TAG", "x")


def test_set_secret_rejects_empty(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="JENKINS_TOKEN=\n",
    )
    with pytest.raises(personal.PersonalConfigError, match="不能为空"):
        personal.set_secret(project, "JENKINS_TOKEN", "  ")


def test_write_example_does_not_overwrite(project):
    path = project.assets / "personal.example.yaml"
    path.write_text("version: 1\nkeys: {USER_TAG: {description: old}}\n", encoding="utf-8")
    assert personal.write_example(project) is None
    assert "description: old" in path.read_text(encoding="utf-8")


def test_write_example_generates_known_defaults(project):
    (project.assets / "git_hosts.yaml").write_text(
        "user_tag: ${USER_TAG}\n", encoding="utf-8"
    )
    (project.assets / "report.yaml").write_text(
        "git:\n  authors: ${GIT_AUTHORS}\n", encoding="utf-8"
    )
    personal.write_example(project)
    data = yaml.safe_load(
        (project.assets / "personal.example.yaml").read_text(encoding="utf-8")
    )
    assert data["keys"]["USER_TAG"]["default_from"] == "git_user_name"
    assert data["keys"]["GIT_AUTHORS"]["default_from"] == "git_user_name"
    assert "REPO_PATH" not in data["keys"]


def test_write_known_value_works_without_example(project):
    personal.write_known_value(project, "USER_TAG", "lsh")
    data = yaml.safe_load((project.local / "personal.yaml").read_text(encoding="utf-8"))
    assert data["USER_TAG"] == "lsh"
    assert not (project.assets / "personal.yaml").exists()


def test_check_does_not_treat_url_path_as_absolute_path(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="",
    )
    (project.assets / "browser").mkdir()
    (project.assets / "browser" / "browser.yaml").write_text(
        "login:\n  success:\n    url_path: /index\n", encoding="utf-8"
    )
    report = personal.check(project, "browser")
    assert not any(
        d.kind == "absolute_path" for d in report.capabilities["browser"].drift
    )


def test_check_treats_empty_personal_value_as_missing(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  USER_TAG: {}\n",
        env_example="",
        personal_yaml='USER_TAG: ""\n',
    )
    (project.assets / "git_hosts.yaml").write_text(
        "user_tag: ${USER_TAG}\n", encoding="utf-8"
    )
    report = personal.check(project, "git")
    assert report.capabilities["git"].status == "missing"
    assert [m.key for m in report.capabilities["git"].missing] == ["USER_TAG"]


def test_check_treats_empty_secret_as_missing(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys: {}\n",
        env_example="JENKINS_TOKEN=\n",
        env_file="JENKINS_TOKEN=\n",
    )
    (project.assets / "jenkins.yaml").write_text(
        "jenkins:\n  base_url: http://j\n  user: u\n  token_key: JENKINS_TOKEN\n",
        encoding="utf-8",
    )
    report = personal.check(project, "jenkins")
    assert [m.key for m in report.capabilities["jenkins"].missing] == ["JENKINS_TOKEN"]


def test_check_allows_empty_list_value(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  ZENTAO_AUTHORS: {type: list}\n",
        env_example="",
        personal_yaml="ZENTAO_AUTHORS: []\n",
    )
    (project.assets / "report.yaml").write_text(
        "zentao:\n  authors: ${ZENTAO_AUTHORS}\n", encoding="utf-8"
    )
    report = personal.check(project, "report")
    assert report.capabilities["report"].status == "ok"


def test_set_value_rejects_empty_scalar(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  USER_TAG: {}\n",
        env_example="",
    )
    with pytest.raises(personal.PersonalConfigError, match="不能为空"):
        personal.set_value(project, {"USER_TAG": "  "})


def test_set_value_allows_empty_list(tmp_path):
    project = _project(
        tmp_path,
        personal_example="version: 1\nkeys:\n  GIT_AUTHORS: {type: list}\n",
        env_example="",
    )
    personal.set_value(project, {"GIT_AUTHORS": ""})
    data = yaml.safe_load((project.local / "personal.yaml").read_text(encoding="utf-8"))
    assert data["GIT_AUTHORS"] == []


def test_set_value_writes_local_personal_not_assets(project):
    (project.assets / "personal.example.yaml").write_text(
        "version: 1\nkeys:\n  USER_TAG: {}\n", encoding="utf-8"
    )
    personal.set_value(project, {"USER_TAG": "lsh"})
    assert (project.local / "personal.yaml").exists()
    assert not (project.assets / "personal.yaml").exists()


def test_write_example_writes_assets(project):
    (project.assets / "git_hosts.yaml").write_text(
        "user_tag: ${USER_TAG}\n", encoding="utf-8"
    )
    path = personal.write_example(project)
    assert path == project.assets / "personal.example.yaml"


def test_set_secret_writes_local_env(project):
    (project.assets / ".env.example").write_text("TOKEN=\n", encoding="utf-8")
    personal.set_secret(project, "TOKEN", "x")
    assert (project.local / ".env").read_text(encoding="utf-8") == "TOKEN=x\n"
    assert not (project.assets / ".env").exists()


def test_deprecated_keys_not_in_defaults():
    assert "REPO_PATH" not in personal.KEY_DEFAULTS
    assert "REPORT_REPOS" not in personal.KEY_DEFAULTS
