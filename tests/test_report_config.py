import pytest

from runtime.report_config import ReportConfigError, load_report_config


@pytest.fixture
def project(project_env):
    (project_env.local / ".env").write_text(
        "ZENTAO_URL=http://z\nZENTAO_ACCOUNT=me\n", encoding="utf-8"
    )
    (project_env.assets / "report.yaml").write_text(
        """git:
  repos: [github.com/demo/app]
  authors: [me@example.com]
zentao:
  api: auto
  base_url: ${ZENTAO_URL}
  account: ${ZENTAO_ACCOUNT}
  product_id: 31
  project_ids: [73]
""",
        encoding="utf-8",
    )
    return project_env


def test_loads_and_substitutes(project):
    cfg = load_report_config(project)
    assert cfg.git.repos == [project.root]
    assert cfg.git.authors == ["me@example.com"]
    assert cfg.git.missing == []
    assert cfg.zentao.base_url == "http://z"
    assert cfg.zentao.product_id == 31
    assert cfg.zentao.project_ids == [73]


def test_missing_file_raises(project_env):
    with pytest.raises(ReportConfigError, match="未找到报告配置"):
        load_report_config(project_env)


def test_unknown_api_version_raises(project):
    p = project.assets / "report.yaml"
    p.write_text(p.read_text(encoding="utf-8").replace("api: auto", "api: v9"), encoding="utf-8")
    with pytest.raises(ReportConfigError, match="v9"):
        load_report_config(project)


def test_no_source_raises(project):
    (project.assets / "report.yaml").write_text(
        "git:\n  repos: []\n  authors: []\n", encoding="utf-8"
    )
    with pytest.raises(ReportConfigError, match="数据源"):
        load_report_config(project)


def test_report_repos_resolve_keys_and_report_missing(make_repo, project_env, tmp_path, monkeypatch):
    other = make_repo("other", "https://github.com/demo/other.git")
    from runtime.project import register_repo
    register_repo("github.com/demo/other", other)
    (project_env.assets / "report.yaml").write_text(
        "git:\n  repos:\n    - github.com/demo/other\n    - github.com/demo/nope\n"
        "  authors: [tester]\n", encoding="utf-8")
    cfg = load_report_config(project_env)
    assert cfg.git.repos == [other.resolve()]
    assert cfg.git.missing == ["github.com/demo/nope"]


def test_scalar_git_repos_is_treated_as_one_entry(project_env):
    (project_env.assets / "report.yaml").write_text(
        "git:\n  repos: github.com/demo/app\n  authors: [tester]\n",
        encoding="utf-8",
    )
    cfg = load_report_config(project_env)
    assert cfg.git.repos == [project_env.root]
    assert cfg.git.missing == []


def test_missing_label_does_not_echo_credential_entries(project_env):
    (project_env.assets / "report.yaml").write_text(
        "git:\n  repos:\n    - https://alice:s3cr3t@host\n"
        "  authors: [tester]\n", encoding="utf-8")
    cfg = load_report_config(project_env)
    assert cfg.git.repos == []
    assert cfg.git.missing == ["无法识别的仓库条目（请检查 report.yaml）"]
    assert "s3cr3t" not in str(cfg.git.missing)
    assert "alice" not in str(cfg.git.missing)


def test_non_string_repo_entries_are_not_coerced_to_keys(project_env, tmp_path):
    from runtime.project import register_repo

    other = tmp_path / "other"
    other.mkdir()
    register_repo("none", other)
    (project_env.assets / "report.yaml").write_text(
        "git:\n  repos:\n    - null\n    - true\n  authors: [tester]\n",
        encoding="utf-8",
    )
    cfg = load_report_config(project_env)
    assert cfg.git.repos == []
    assert cfg.git.missing == [
        "无法识别的仓库条目（请检查 report.yaml）",
        "无法识别的仓库条目（请检查 report.yaml）",
    ]


def test_loads_personal_authors_and_repos(project):
    (project.local / "personal.yaml").write_text(
        "GIT_AUTHORS: [liushihao, 刘师豪]\n",
        encoding="utf-8",
    )
    (project.assets / "report.yaml").write_text(
        "git:\n  repos: [github.com/demo/app]\n  authors: ${GIT_AUTHORS}\n",
        encoding="utf-8",
    )
    cfg = load_report_config(project)
    assert cfg.git.repos == [project.root]
    assert cfg.git.authors == ["liushihao", "刘师豪"]


def test_missing_personal_guides_setup(project):
    (project.assets / "report.yaml").write_text(
        "git:\n  repos: [github.com/demo/app]\n  authors: ${GIT_AUTHORS}\n",
        encoding="utf-8",
    )
    with pytest.raises(ReportConfigError, match="project-setup"):
        load_report_config(project)
