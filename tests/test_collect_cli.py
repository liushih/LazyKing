import json

import pytest

from runtime.gitlog import RepoCommits
from scripts.collect import main


@pytest.fixture
def project(project_env):
    (project_env.local / ".env").write_text("ZENTAO_URL=http://z\n", encoding="utf-8")
    (project_env.assets / "report.yaml").write_text(
        """git:
  repos: [github.com/demo/app]
  authors: [me@x.com]
zentao:
  api: v2
  base_url: ${ZENTAO_URL}
  account: me
""",
        encoding="utf-8",
    )
    return project_env


def _no_zentao(cfg, start, end, cache_path=None):
    return [], [], []


def _no_git(repos, authors, start, end):
    return []


def test_writes_json_with_sources(project, tmp_path):
    out = tmp_path / "out.json"
    seen = {}

    def zentao_fn(cfg, start, end, cache_path=None):
        seen["cache_path"] = cache_path
        return [], [], []

    rc = main(
        ["--type", "weekly", "--anchor", "2026-10-26", "--out", str(out)],
        git_fn=lambda *a: [RepoCommits("repo", "ok")],
        zentao_fn=zentao_fn,
    )
    assert rc == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["period"] == {"type": "weekly", "start": "2026-10-26", "end": "2026-11-01"}
    assert data["sources"] == {"git": "ok", "zentao": "ok"}
    assert data["project"] == project.key
    assert seen["cache_path"] == project.local / ".token.json"


def test_default_output_under_workspace_reports_collect(project):
    rc = main(
        ["--type", "daily", "--anchor", "2026-10-26"],
        git_fn=_no_git,
        zentao_fn=_no_zentao,
    )
    assert rc == 0
    out = project.workspace / "reports" / ".collect" / "2026-10-26-daily.json"
    assert out.exists()
    assert not (project.local / "reports").exists()


def test_missing_repo_adds_warning(project, tmp_path):
    (project.assets / "report.yaml").write_text(
        """git:
  repos:
    - github.com/demo/nope
  authors: [me@x.com]
zentao:
  api: v2
  base_url: ${ZENTAO_URL}
  account: me
""",
        encoding="utf-8",
    )
    out = tmp_path / "out.json"
    rc = main(
        ["--type", "daily", "--anchor", "2026-10-26", "--out", str(out)],
        git_fn=_no_git,
        zentao_fn=_no_zentao,
    )
    assert rc == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert "report.yaml 引用的仓库未在本机找到：github.com/demo/nope" in data["warnings"]
    assert data["sources"]["git"] == "partial"


def test_empty_git_results_reports_partial(project, tmp_path):
    out = tmp_path / "out.json"
    rc = main(
        ["--type", "daily", "--anchor", "2026-10-26", "--out", str(out)],
        git_fn=_no_git,
        zentao_fn=_no_zentao,
    )
    assert rc == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["sources"]["git"] == "partial"


def test_partial_failure_is_recorded(project, tmp_path):
    out = tmp_path / "out.json"
    main(
        ["--type", "daily", "--anchor", "2026-10-26", "--out", str(out)],
        git_fn=lambda *a: [],
        zentao_fn=lambda *a, **k: ([], [], ["禅道采集失败：401"]),
    )
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["sources"]["zentao"].startswith("failed")
    assert "401" in data["sources"]["zentao"]


def test_invalid_range_exits_nonzero(project, tmp_path):
    with pytest.raises(SystemExit):
        main(["--type", "review",
              "--start", "2026-09-30", "--end", "2026-07-01", "--out", str(tmp_path / "x.json")])
