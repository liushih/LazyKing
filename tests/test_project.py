import json
from concurrent.futures import ThreadPoolExecutor

import pytest
import yaml

from runtime.project import (
    Project,
    ProjectError,
    detect_project,
    iter_workspaces,
    lookup_repo_path,
    normalize_remote,
    register_repo,
    resolve_project,
    resolve_repo_ref,
    validate_key,
    workspace_id,
)


@pytest.mark.parametrize("url,key", [
    ("https://github.com/Foo/Bar.git", "github.com/foo/bar"),
    ("https://host/owner/repo.git", "host/owner/repo"),
    ("https://user@host/owner/repo.git", "host/owner/repo"),
    ("git@github.com:Foo/Bar.git", "github.com/foo/bar"),
    ("ssh://git@git.example.com:2222/team/hexincloud.git", "git.example.com/team/hexincloud"),
    ("ssh://git@host/owner/repo.git", "host/owner/repo"),
    ("http://user:pw@host/a/b/", "host/a/b"),
    ("git://host/group/sub/repo.git", "host/group/sub/repo"),
])
def test_normalize_remote_cases(url, key):
    assert normalize_remote(url) == key


@pytest.mark.parametrize("bad", ["", "C:\\repo", "file:///C:/repo", "/tmp/repo", "relative/path"])
def test_normalize_remote_rejects_local(bad):
    with pytest.raises(ProjectError):
        normalize_remote(bad)


@pytest.mark.parametrize("url,secret", [
    ("https://user:token-value-123@host", "token-value-123"),
    ("https://:pw-secret-456@/x", "pw-secret-456"),
])
def test_normalize_remote_errors_do_not_echo_credentials(url, secret):
    with pytest.raises(ProjectError) as exc_info:
        normalize_remote(url)
    assert secret not in str(exc_info.value)


@pytest.mark.parametrize("url,forbidden", [
    ("https://alice:pa/ss@host/x", ("alice", "pa/ss", "ss@host")),
    ("alice:s3cr3t@host:repo", ("alice", "s3cr3t", "host:repo")),
    ("alice:s3cr3t@host/repo", ("alice", "s3cr3t")),
])
def test_normalize_remote_rejects_credential_shapes_without_echo(url, forbidden):
    with pytest.raises(ProjectError) as exc_info:
        normalize_remote(url)
    message = str(exc_info.value)
    for fragment in forbidden:
        assert fragment not in message


def test_normalize_remote_errors_do_not_echo_query_or_path_credentials():
    cases = [
        ("https://github.com/owner/repo?token=s3cr3t", ("s3cr3t",)),
        ("https://github.com?token=s3cr3t", ("s3cr3t",)),
        ("https://host/owner/alice:secret@github.com/repo", ("alice", "secret")),
    ]
    for url, secrets in cases:
        with pytest.raises(ProjectError) as exc_info:
            normalize_remote(url)
        message = str(exc_info.value)
        for secret in secrets:
            assert secret not in message


@pytest.mark.parametrize("url", [
    "https://github.com/owner/repo#token=s3cr3t",
    "https://github.com#token=s3cr3t",
    "git@github.com:owner/repo#token=s3cr3t",
])
def test_normalize_remote_rejects_fragment_without_echo(url):
    with pytest.raises(ProjectError) as exc_info:
        normalize_remote(url)
    assert "s3cr3t" not in str(exc_info.value)


def test_normalize_remote_unsupported_scheme_does_not_echo_credentials():
    with pytest.raises(ProjectError) as exc_info:
        normalize_remote("alice:s3cr3t@https://host/x")
    message = str(exc_info.value)
    assert "不支持的 remote 协议" in message
    assert "s3cr3t" not in message
    assert "alice" not in message


def test_validate_key_rejects_unsafe():
    for bad in [
        "",
        "a//b",
        "../x",
        "host/CON",
        "host/CON .txt",
        "host/foo.",
        "host/foo ",
        "host/a:b",
        "host/a*b",
    ]:
        with pytest.raises(ProjectError):
            validate_key(bad)
    assert validate_key("GitHub.com/Foo/Bar") == "github.com/foo/bar"


def test_workspace_id_stable_and_distinct(tmp_path):
    a = tmp_path / "hexincloud"
    b = tmp_path / "hexincloud-dev"
    a.mkdir()
    b.mkdir()
    assert workspace_id(a) == workspace_id(a)
    assert workspace_id(a).startswith("hexincloud-")
    assert workspace_id(a) != workspace_id(b)


def test_resolve_detects_key_and_paths(make_repo, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    repo = make_repo("repo", "git@github.com:Foo/Bar.git")
    p = resolve_project(cwd=repo)
    assert p.key == "github.com/foo/bar"
    assert p.root == repo.resolve()
    from runtime import config

    assert p.assets == config.tool_root() / "packs" / "github.com" / "foo" / "bar"
    assert p.assets_source == "pack"
    assert p.local == home.resolve() / "projects" / "github.com" / "foo" / "bar"
    assert p.workspace.parent == p.local / "workspaces"


def test_detect_from_subdirectory(make_repo, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path / "home"))
    repo = make_repo()
    sub = repo / "src" / "pkg"
    sub.mkdir(parents=True)
    assert resolve_project(cwd=sub).root == repo.resolve()


def test_resolve_error_outside_git(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path / "home"))
    with pytest.raises(ProjectError, match="git"):
        resolve_project(cwd=tmp_path)


def test_resolve_without_remote_raises(make_repo, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path / "home"))
    with pytest.raises(ProjectError):
        resolve_project(cwd=make_repo("local", remote=None))


def test_explicit_and_env_overrides(make_repo, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path / "home"))
    repo = make_repo()
    assert resolve_project("DEMO", cwd=repo).local.name == "demo"
    monkeypatch.setenv("DATA_TOOLS_PROJECT_KEY", "other/repo")
    assert resolve_project(cwd=repo).key == "other/repo"
    assert resolve_project("explicit", cwd=repo).key == "explicit"
    monkeypatch.setenv("DATA_TOOLS_WORKSPACE", "ws-fixed")
    assert resolve_project(cwd=repo).workspace.name == "ws-fixed"


def test_data_tools_home_inside_assets_rejected(make_repo, tmp_path, monkeypatch):
    repo = make_repo()
    (repo / ".data-tools").mkdir()
    monkeypatch.setenv("DATA_TOOLS_HOME", str(repo / ".data-tools"))
    with pytest.raises(ProjectError, match="DATA_TOOLS_HOME"):
        resolve_project(cwd=repo)


def test_registry_roundtrip(make_repo, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    repo = make_repo()
    p = resolve_project(cwd=repo)
    assert (home / "repos.yaml").exists()
    assert lookup_repo_path(p.key) == repo.resolve()
    assert resolve_repo_ref(p.key, current=p) == repo.resolve()
    assert resolve_repo_ref("github.com/demo/missing") is None


def test_register_repo_concurrent_updates_keep_all_entries(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    repos = []
    for index in range(8):
        repo = tmp_path / f"repo{index}"
        repo.mkdir()
        repos.append((f"github.com/demo/repo{index}", repo))
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda item: register_repo(*item), repos))

    data = yaml.safe_load((home / "repos.yaml").read_text(encoding="utf-8"))
    assert set(data["repos"]) == {key for key, _ in repos}
    assert not list(home.glob("repos.yaml.*"))


def test_cli_show_json(project_env, capsys):
    from scripts import project as project_cli

    assert project_cli.main(["show", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["key"] == project_env.key
    assert data["root"] == str(project_env.root)
    assert data["assets"] == str(project_env.assets)
    assert data["local"] == str(project_env.local)
    assert data["workspace"] == str(project_env.workspace)
    assert data["assets_exists"] is True


def test_cli_show_outside_git_returns_2(tmp_path, monkeypatch, capsys):
    from scripts import project as project_cli

    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    assert project_cli.main(["show", "--json"]) == 2
    assert "[配置]" in capsys.readouterr().out


def test_iter_workspaces_enumerates_nested_dirs_sorted(tmp_path):
    home = tmp_path / "home"
    first = home / "projects" / "github.com" / "demo" / "repo" / "workspaces" / "ws-a"
    second = home / "projects" / "other" / "workspaces" / "ws-b"
    for path in (first, second):
        path.mkdir(parents=True)
    (home / "projects" / "other" / "workspaces" / "not-a-dir.txt").write_text("x", encoding="utf-8")

    found = iter_workspaces(home)

    assert found == sorted([first, second], key=str)
    assert len(found) == len(set(found))


def test_iter_workspaces_uses_data_tools_home_and_missing_is_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path))
    workspace = tmp_path / "projects" / "demo" / "workspaces" / "ws"
    workspace.mkdir(parents=True)
    assert iter_workspaces() == [workspace]
    assert iter_workspaces(tmp_path / "missing") == []
