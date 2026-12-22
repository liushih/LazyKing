from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

from scripts.install import GENERATED
from scripts.migrate_project import main, migrate


def _old_repo(make_repo, tmp_path, monkeypatch, name="repo"):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_PROJECT_KEY", raising=False)
    monkeypatch.delenv("DATA_TOOLS_WORKSPACE", raising=False)
    repo = make_repo(name, "https://git.example.com/team/hexincloud.git")
    legacy = repo / ".data-tools" / "projects" / "oldid"
    (legacy / "scripts").mkdir(parents=True)
    (legacy / "browser" / "flows").mkdir(parents=True)
    (legacy / "adapter.yaml").write_text("version: 1\n", encoding="utf-8")
    (legacy / "pitfalls.md").write_text("### P1\n", encoding="utf-8")
    (legacy / "scripts" / "hook.py").write_text("def go(ctx, resp): pass\n", encoding="utf-8")
    (legacy / "browser" / "browser.yaml").write_text("version: 1\n", encoding="utf-8")
    (legacy / "browser" / "flows" / "smoke.yaml").write_text("version: 1\n", encoding="utf-8")
    (legacy / "personal.yaml").write_text("USER_TAG: lsh\n", encoding="utf-8")
    (legacy / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
    (legacy / ".token.json").write_text("{}\n", encoding="utf-8")
    (legacy / "ledger.csv").write_text("run_id,status\nr1,done\n", encoding="utf-8")
    (legacy / "state.json").write_text("{}", encoding="utf-8")
    (legacy / "reports").mkdir()
    (legacy / "reports" / "daily.md").write_text("# r\n", encoding="utf-8")
    # 旧工具副本 / 生成入口 / 旧 ignore 块 / 旧 config.yaml
    (repo / "data-tools" / "scripts").mkdir(parents=True)
    (repo / "data-tools" / "scripts" / "run.py").write_text("old\n", encoding="utf-8")
    (repo / "data-tools" / "VERSION").write_text("2.14.0\n", encoding="utf-8")
    (repo / ".claude" / "skills" / "db-access").mkdir(parents=True)
    (repo / ".claude" / "skills" / "db-access" / "SKILL.md").write_text(
        f"---\nname: db-access\n---\n\n{GENERATED}old\n", encoding="utf-8"
    )
    (repo / ".cursor" / "rules").mkdir(parents=True)
    (repo / ".cursor" / "rules" / "db-access.mdc").write_text(
        f"---\ndescription: old\n---\n\n{GENERATED}old\n", encoding="utf-8"
    )
    (repo / ".gitignore").write_text(
        "node_modules/\n\n# data-tools:begin\n/data-tools/\n/.data-tools/\n# data-tools:end\n",
        encoding="utf-8")
    (repo / ".data-tools" / "config.yaml").write_text(
        "default_project: oldid\ndata_tools:\n  update_check: false\n", encoding="utf-8")
    return repo


def test_migrate_moves_shared_personal_and_workspace(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    assert main(["--project-dir", str(repo)]) == 0
    key_dir = tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud"
    assets = repo / ".data-tools"
    assert (assets / "adapter.yaml").read_text(encoding="utf-8") == "version: 1\n"
    assert (assets / "pitfalls.md").exists()
    assert (assets / "scripts" / "hook.py").exists()
    assert (assets / "browser" / "flows" / "smoke.yaml").exists()
    assert (assets / ".gitignore").read_text(encoding="utf-8") == "personal.yaml\n.env\n.token.json\nledger.csv\nreports/\n"
    assert (key_dir / "personal.yaml").read_text(encoding="utf-8") == "USER_TAG: lsh\n"
    assert (key_dir / ".env").read_text(encoding="utf-8") == "TOKEN=secret\n"
    assert (key_dir / ".token.json").exists()
    ws = next((key_dir / "workspaces").iterdir())
    assert (ws / "ledger.csv").exists() and (ws / "state.json").exists()
    assert (ws / "reports" / "daily.md").exists()
    assert not (repo / "data-tools").exists()
    assert not (repo / ".claude" / "skills" / "db-access").exists()
    assert not (repo / ".cursor" / "rules" / "db-access.mdc").exists()
    ig = (repo / ".gitignore").read_text(encoding="utf-8")
    assert "data-tools:begin" not in ig and "node_modules/" in ig
    assert not (assets / "projects").exists()
    # 旧更新设置并入全局配置，default_project 丢弃
    cfg = yaml.safe_load((tmp_path / "home" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["data_tools"]["update_check"] is False and "default_project" not in cfg
    # repos.yaml 登记
    assert str(repo.resolve()) in (tmp_path / "home" / "repos.yaml").read_text(encoding="utf-8")


def test_migrate_preserves_unrelated_data_tools_dir(make_repo, tmp_path, monkeypatch, capsys):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    shutil.rmtree(repo / "data-tools")
    (repo / "data-tools").mkdir()
    (repo / "data-tools" / "keep.txt").write_text("business\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    assert (repo / "data-tools" / "keep.txt").read_text(encoding="utf-8") == "business\n"
    assert "保留" in capsys.readouterr().out


def test_migrate_embedded_templates_does_not_report_kept_files_as_leftovers(
    make_repo, tmp_path, monkeypatch, capsys
):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    templates = repo / ".data-tools" / "templates"
    (templates / "oldid").mkdir(parents=True)
    (templates / "oldid" / "tpl.md").write_text("tpl\n", encoding="utf-8")
    (templates / "keep.md").write_text("keep\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    out = capsys.readouterr().out
    assert "未识别文件" not in out
    assert (templates / "tpl.md").read_text(encoding="utf-8") == "tpl\n"
    assert (templates / "keep.md").read_text(encoding="utf-8") == "keep\n"
    assert not (templates / "oldid").exists()


def test_migrate_does_not_treat_other_new_layout_project_as_legacy(
    make_repo, tmp_path, monkeypatch
):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_PROJECT_KEY", raising=False)
    monkeypatch.delenv("DATA_TOOLS_WORKSPACE", raising=False)
    repo = make_repo("repo", "https://git.example.com/team/hexincloud.git")
    other = home / "projects" / "other"
    other.mkdir(parents=True)
    (other / "personal.yaml").write_text("USER_TAG: other\n", encoding="utf-8")
    (other / ".env").write_text("TOKEN=secret\n", encoding="utf-8")

    assert main(["--project-dir", str(repo)]) == 0

    assert (other / "personal.yaml").read_text(encoding="utf-8") == "USER_TAG: other\n"
    assert (other / ".env").read_text(encoding="utf-8") == "TOKEN=secret\n"
    key_dir = home / "projects" / "git.example.com" / "team" / "hexincloud"
    assert not (key_dir / "personal.yaml").exists()
    assert not (key_dir / ".env").exists()


def test_migrate_single_segment_key_same_as_legacy_global_dir(
    make_repo, tmp_path, monkeypatch
):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_PROJECT_KEY", raising=False)
    monkeypatch.delenv("DATA_TOOLS_WORKSPACE", raising=False)
    repo = make_repo("repo", "https://git.example.com/team/hexincloud.git")
    legacy = home / "projects" / "hexincloud"
    (legacy / "scripts").mkdir(parents=True)
    (legacy / "adapter.yaml").write_text("version: 1\n", encoding="utf-8")
    (legacy / "personal.yaml").write_text("USER_TAG: lsh\n", encoding="utf-8")
    (legacy / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
    (legacy / "scripts" / "hook.py").write_text("def go(ctx, resp): pass\n", encoding="utf-8")
    (legacy / "reports").mkdir()
    (legacy / "reports" / "daily.md").write_text("# r\n", encoding="utf-8")

    assert main(["--project-dir", str(repo), "--project-key", "hexincloud"]) == 0

    assets = repo / ".data-tools"
    assert (assets / "adapter.yaml").exists()
    assert (assets / "scripts" / "hook.py").exists()
    assert (legacy / "personal.yaml").read_text(encoding="utf-8") == "USER_TAG: lsh\n"
    assert (legacy / ".env").read_text(encoding="utf-8") == "TOKEN=secret\n"
    ws = next((legacy / "workspaces").iterdir())
    assert (ws / "reports" / "daily.md").exists()


def test_migrate_preserves_user_owned_skill_entries(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    user_skill = repo / ".claude" / "skills" / "git-workflow"
    user_skill.mkdir(parents=True)
    (user_skill / "SKILL.md").write_text(
        "---\nname: git-workflow\n---\n\nmine\n", encoding="utf-8"
    )
    (user_skill / "notes.md").write_text("mine\n", encoding="utf-8")
    user_rule = repo / ".cursor" / "rules" / "git-workflow.mdc"
    user_rule.write_text("---\ndescription: mine\n---\n\nmine\n", encoding="utf-8")

    assert main(["--project-dir", str(repo)]) == 0

    assert (user_skill / "SKILL.md").exists()
    assert (user_skill / "notes.md").exists()
    assert user_rule.exists()
    assert not (repo / ".claude" / "skills" / "db-access").exists()
    assert not (repo / ".cursor" / "rules" / "db-access.mdc").exists()


def test_migrate_backs_up_undecodable_legacy_env(make_repo, tmp_path, monkeypatch, capsys):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    key_dir = tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud"
    key_dir.mkdir(parents=True)
    (key_dir / ".env").write_text("KEEP=1\n", encoding="utf-8")
    (repo / ".data-tools" / "projects" / "oldid" / ".env").write_bytes(b"TOKEN=\xff\n")

    assert main(["--project-dir", str(repo)]) == 0

    assert (key_dir / ".env").read_text(encoding="utf-8") == "KEEP=1\n"
    ws = next((key_dir / "workspaces").iterdir())
    assert (ws / ".migrated" / ".env").exists()
    assert "无法读取或解码" in capsys.readouterr().out


def test_migrate_tracked_warning_only_lists_old_entries(make_repo, tmp_path, monkeypatch, capsys):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    user_skill = repo / ".claude" / "skills" / "git-workflow" / "SKILL.md"
    user_skill.parent.mkdir(parents=True)
    user_skill.write_text("---\nname: git-workflow\n---\n\nmine\n", encoding="utf-8")
    user_rule = repo / ".cursor" / "rules" / "git-workflow.mdc"
    user_rule.parent.mkdir(parents=True, exist_ok=True)
    user_rule.write_text("---\ndescription: mine\n---\n\nmine\n", encoding="utf-8")
    subprocess.run(
        ["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, text=True
    )
    subprocess.run(
        ["git", "-C", str(repo), "add", "-f", "data-tools"],
        check=True, capture_output=True, text=True,
    )

    assert main(["--project-dir", str(repo)]) == 0

    out = capsys.readouterr().out
    assert "data-tools/VERSION" in out
    assert ".claude/skills/db-access/SKILL.md" in out
    assert ".cursor/rules/db-access.mdc" in out
    assert ".claude/skills/git-workflow/SKILL.md" not in out
    assert ".cursor/rules/git-workflow.mdc" not in out


def test_migrate_tolerates_non_utf8_shared_yaml(make_repo, tmp_path, monkeypatch, capsys):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    legacy = repo / ".data-tools" / "projects" / "oldid"
    payload = b"version: 1\n# \xff\n"
    (legacy / "adapter.yaml").write_bytes(payload)

    assert main(["--project-dir", str(repo)]) == 3

    assert (repo / ".data-tools" / "adapter.yaml").read_bytes() == payload
    out = capsys.readouterr().out
    assert "个人配置检查失败" in out
    assert "不要提交" in out


def test_migrate_second_clone_shares_personal(make_repo, tmp_path, monkeypatch):
    first = _old_repo(make_repo, tmp_path, monkeypatch, name="hexincloud")
    assert main(["--project-dir", str(first)]) == 0
    second = _old_repo(make_repo, tmp_path, monkeypatch, name="hexincloud-dev")
    legacy2 = second / ".data-tools" / "projects" / "oldid"
    (legacy2 / "personal.yaml").write_text("USER_TAG: other\n", encoding="utf-8")
    (legacy2 / ".env").write_text("TOKEN=other\n", encoding="utf-8")
    assert main(["--project-dir", str(second)]) == 0
    local = tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud"
    # 项目级 personal/.env 以先迁移的第一份为准，不被第二份覆盖
    assert (local / "personal.yaml").read_text(encoding="utf-8") == "USER_TAG: lsh\n"
    assert (local / ".env").read_text(encoding="utf-8") == "TOKEN=secret\n"
    workspaces = sorted(p.name for p in (local / "workspaces").iterdir())
    assert len(workspaces) == 2 and any("hexincloud-" in n for n in workspaces)
    assert any("hexincloud-dev-" in n for n in workspaces)
    # 第二份冲突的个人文件进它自己的 .migrated/，不丢失
    ws2 = next((local / "workspaces").glob("hexincloud-dev-*"))
    assert (ws2 / ".migrated" / "personal.yaml").exists()


def test_conflict_keeps_existing_and_backs_up(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    (repo / ".data-tools" / "adapter.yaml").write_text("version: 1\n# existing\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    # 目标已存在且不同：保留目标，旧文件备份进当前 workspace 的 .migrated/
    assert (repo / ".data-tools" / "adapter.yaml").read_text(encoding="utf-8") == "version: 1\n# existing\n"
    key_dir = tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud"
    ws = next((key_dir / "workspaces").iterdir())
    assert (ws / ".migrated" / "adapter.yaml").read_text(encoding="utf-8") == "version: 1\n"


def test_migrate_is_idempotent(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    assert main(["--project-dir", str(repo)]) == 0
    assert main(["--project-dir", str(repo)]) == 0


def test_migrate_dry_run_writes_nothing(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    assert main(["--project-dir", str(repo), "--dry-run"]) == 0
    assert (repo / "data-tools").exists() and (repo / ".data-tools" / "projects" / "oldid").exists()


def test_migrate_env_project_key_without_remote(make_repo, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.setenv("DATA_TOOLS_PROJECT_KEY", "team/demo")
    repo = make_repo("local", remote=None)
    legacy = repo / ".data-tools" / "projects" / "oldid"
    legacy.mkdir(parents=True)
    (legacy / "adapter.yaml").write_text("version: 1\n", encoding="utf-8")
    (legacy / "personal.yaml").write_text("USER_TAG: lsh\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    key_dir = home / "projects" / "team" / "demo"
    assert (key_dir / "personal.yaml").exists()
    assert (repo / ".data-tools" / "adapter.yaml").exists()


def test_migrate_env_workspace_used(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    monkeypatch.setenv("DATA_TOOLS_WORKSPACE", "custom-ws")
    assert main(["--project-dir", str(repo)]) == 0
    key_dir = tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud"
    assert (key_dir / "workspaces" / "custom-ws" / "ledger.csv").exists()


def test_migrate_rejects_invalid_env_workspace(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    monkeypatch.setenv("DATA_TOOLS_WORKSPACE", "a/b")
    assert main(["--project-dir", str(repo)]) == 2
    monkeypatch.setenv("DATA_TOOLS_WORKSPACE", "..")
    assert main(["--project-dir", str(repo)]) == 2


def test_migrate_cli_overrides_env_key_and_workspace(make_repo, tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.setenv("DATA_TOOLS_PROJECT_KEY", "env/key")
    monkeypatch.setenv("DATA_TOOLS_WORKSPACE", "env-ws")
    repo = make_repo("local", remote=None)
    legacy = repo / ".data-tools" / "projects" / "oldid"
    legacy.mkdir(parents=True)
    (legacy / "adapter.yaml").write_text("version: 1\n", encoding="utf-8")
    (legacy / "ledger.csv").write_text("run_id,status\n", encoding="utf-8")
    assert (
        main([
            "--project-dir", str(repo),
            "--project-key", "cli/key",
            "--workspace", "cli-ws",
        ])
        == 0
    )
    assert (home / "projects" / "cli" / "key" / "workspaces" / "cli-ws" / "ledger.csv").exists()
    assert not (home / "projects" / "env").exists()


def test_migrate_requires_remote_or_key(make_repo, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path / "home"))
    repo = make_repo("local", remote=None)
    (repo / ".data-tools" / "projects" / "oldid").mkdir(parents=True)
    assert main(["--project-dir", str(repo)]) == 2
    assert main(["--project-dir", str(repo), "--project-key", "team/demo"]) == 0


def test_migrate_legacy_scripts_state_goes_to_workspace_root(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    legacy = repo / ".data-tools" / "projects" / "oldid"
    (legacy / "state.json").unlink()
    (legacy / "scripts" / "state.json").write_text('{"probe": 1}\n', encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    assert not (repo / ".data-tools" / "scripts" / "state.json").exists()
    key_dir = tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud"
    ws = next((key_dir / "workspaces").iterdir())
    assert (ws / "state.json").read_text(encoding="utf-8") == '{"probe": 1}\n'
    assert not (ws / "scripts" / "state.json").exists()


def test_migrate_routes_script_runtime_files_out_of_shared(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    legacy = repo / ".data-tools" / "projects" / "oldid"
    (legacy / "scripts" / ".token_dev.json").write_text(
        '{"access_token": "x"}\n', encoding="utf-8"
    )
    (legacy / "scripts" / "t18045_state.json").write_text('{"step": 1}\n', encoding="utf-8")
    (legacy / "scripts" / "processing_fixture.json").write_text("{}\n", encoding="utf-8")
    (legacy / "scripts" / "__pycache__").mkdir()
    (legacy / "scripts" / "__pycache__" / "hook.pyc").write_bytes(b"x")
    (legacy / ".token-test.json").write_text("{}\n", encoding="utf-8")
    (legacy / "t18064_state.json").write_text("{}\n", encoding="utf-8")
    artifacts = repo / ".data-tools" / "artifacts" / "run1"
    artifacts.mkdir(parents=True)
    (artifacts / "out.txt").write_text("out\n", encoding="utf-8")
    verify = repo / ".data-tools" / "verify"
    verify.mkdir()
    (verify / "shot.png").write_text("img\n", encoding="utf-8")
    evidence = legacy / "browser" / "evidence"
    evidence.mkdir()
    (evidence / "proof.txt").write_text("proof\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    assets = repo / ".data-tools"
    key_dir = tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud"
    ws = next((key_dir / "workspaces").iterdir())
    assert not (assets / "scripts" / ".token_dev.json").exists()
    assert not (assets / "scripts" / "t18045_state.json").exists()
    assert (assets / "scripts" / "processing_fixture.json").exists()
    assert (key_dir / ".token_dev.json").exists()
    assert (key_dir / ".token-test.json").exists()
    assert (ws / "scripts" / "t18045_state.json").read_text(encoding="utf-8") == '{"step": 1}\n'
    assert (ws / "scripts" / "t18064_state.json").exists()
    assert (ws / "artifacts" / "run1" / "out.txt").exists()
    assert (ws / "verify" / "shot.png").exists()
    assert (ws / "browser" / "evidence" / "proof.txt").exists()
    assert not (assets / "artifacts").exists()
    assert not (assets / "verify").exists()


def test_migrate_global_legacy_layout(make_repo, tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    repo = make_repo("repo", "https://git.example.com/team/hexincloud.git")
    legacy = home / "projects" / "oldid"
    (legacy / "scripts").mkdir(parents=True)
    (legacy / "adapter.yaml").write_text("version: 1\n", encoding="utf-8")
    (legacy / "personal.yaml").write_text("USER_TAG: lsh\n", encoding="utf-8")
    (legacy / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
    (legacy / "scripts" / "hook.py").write_text("def go(ctx, resp): pass\n", encoding="utf-8")
    (home / "reports" / "oldid").mkdir(parents=True)
    (home / "reports" / "oldid" / "daily.md").write_text("# r\n", encoding="utf-8")
    (home / "templates" / "oldid").mkdir(parents=True)
    (home / "templates" / "oldid" / "tpl.md").write_text("# t\n", encoding="utf-8")
    prof = home / "browser" / "profiles" / "oldid" / "dev"
    prof.mkdir(parents=True)
    (prof / "Cookies").write_text("c", encoding="utf-8")
    (home / "browser" / "state" / "oldid").mkdir(parents=True)
    (home / "browser" / "state" / "oldid" / "state.json").write_text("{}", encoding="utf-8")
    pub = home / "browser" / "reports"
    pub.mkdir(parents=True)
    (pub / "stray.json").write_text("{}", encoding="utf-8")

    assert main(["--project-dir", str(repo)]) == 0
    key_dir = home / "projects" / "git.example.com" / "team" / "hexincloud"
    assets = repo / ".data-tools"
    assert (assets / "adapter.yaml").exists()
    assert (assets / "scripts" / "hook.py").exists()
    assert (assets / "templates" / "tpl.md").exists()
    assert (key_dir / "personal.yaml").exists()
    assert (key_dir / ".env").exists()
    ws = next((key_dir / "workspaces").iterdir())
    assert (ws / "reports" / "daily.md").exists()
    assert (ws / "browser" / "profiles" / "dev" / "Cookies").exists()
    assert (ws / "browser" / "state" / "state.json").exists()
    assert not legacy.exists()
    assert not (home / "reports" / "oldid").exists()
    assert not (home / "templates" / "oldid").exists()
    assert not prof.exists()
    # 公共旧浏览器目录不搬不删，只提示
    assert (pub / "stray.json").exists()
    out = capsys.readouterr().out
    assert "stray.json" in out and "{}" not in out


def test_migrate_multiple_candidates_requires_legacy_id(make_repo, tmp_path, monkeypatch, capsys):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    repo = make_repo("repo", "https://git.example.com/team/hexincloud.git")
    for oldid in ("old1", "old2"):
        legacy = repo / ".data-tools" / "projects" / oldid
        legacy.mkdir(parents=True)
        (legacy / "adapter.yaml").write_text("version: 1\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 2
    captured = capsys.readouterr()
    out = captured.out + captured.err
    assert "old1" in out and "old2" in out
    assert main(["--project-dir", str(repo), "--legacy-project-id", "old1"]) == 0
    assets = repo / ".data-tools"
    assert (assets / "adapter.yaml").exists()
    assert (assets / "projects" / "old2").exists()


def test_migrate_rejects_bad_workspace(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    assert main(["--project-dir", str(repo), "--workspace", "../escape"]) == 2
    assert main(["--project-dir", str(repo), "--workspace", "a/b"]) == 2
    assert main(["--project-dir", str(repo), "--workspace", ""]) == 2


def test_migrate_removes_agents_block_and_custom_gitignore_kept(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    (repo / "AGENTS.md").write_text(
        "# Team\n\n<!-- data-tools:begin -->\n## 数据工具\n- x\n<!-- data-tools:end -->\n",
        encoding="utf-8",
    )
    guard = repo / ".data-tools" / ".gitignore"
    guard.write_text("custom.txt\n.env\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    agents = (repo / "AGENTS.md").read_text(encoding="utf-8")
    assert "# Team" in agents and "data-tools:begin" not in agents
    text = guard.read_text(encoding="utf-8")
    assert text.startswith("custom.txt\n.env\n")
    assert "personal.yaml" in text and ".token.json" in text and "ledger.csv" in text


def test_migrate_removes_legacy_data_tools_gitignore_lines(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    (repo / ".gitignore").write_text(
        "node_modules/\n\n### old tool\n.data-tools/\n.claude/skills/data-tools/\n",
        encoding="utf-8",
    )
    assert main(["--project-dir", str(repo)]) == 0
    ig = (repo / ".gitignore").read_text(encoding="utf-8")
    assert ".data-tools/" not in ig
    assert "node_modules/" in ig and ".claude/skills/data-tools/" in ig
    assert (repo / ".data-tools" / "adapter.yaml").exists()


def test_migrate_converts_report_repos_placeholder_and_literal_paths(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    other = make_repo("other", "git@git.example.com:team/other.git")
    legacy = repo / ".data-tools" / "projects" / "oldid"
    (legacy / "report.yaml").write_text(
        "git:\n  repos: ${REPORT_REPOS}\n  authors: ${GIT_AUTHORS}\n", encoding="utf-8")
    (legacy / "personal.yaml").write_text(
        f"REPORT_REPOS: ['{other.as_posix()}']\nGIT_AUTHORS: [tester]\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    report = yaml.safe_load((repo / ".data-tools" / "report.yaml").read_text(encoding="utf-8"))
    assert report["git"]["repos"] == ["git.example.com/team/other"]
    personal = yaml.safe_load((tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud" / "personal.yaml").read_text(encoding="utf-8"))
    assert "REPORT_REPOS" not in personal and "REPO_PATH" not in personal


def test_migrate_removes_repo_path_from_git_hosts(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    (repo / ".data-tools" / "projects" / "oldid" / "git_hosts.yaml").write_text(
        "user_tag: ${USER_TAG}\nrepo_path: ${REPO_PATH}\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    data = yaml.safe_load((repo / ".data-tools" / "git_hosts.yaml").read_text(encoding="utf-8"))
    assert "repo_path" not in data and data["user_tag"] == "${USER_TAG}"


def test_migrate_reports_drift_and_withholds_commit_hint(make_repo, tmp_path, monkeypatch, capsys):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    (repo / ".data-tools" / "projects" / "oldid" / "git_hosts.yaml").write_text(
        "user_tag: lsh\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 3
    out = capsys.readouterr().out
    assert "user_tag" in out
    assert "git add" not in out and "提交并推送" not in out


def test_migrate_flags_secret_pattern(make_repo, tmp_path, monkeypatch, capsys):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    line = "token" + ': "abcdefgh"'
    (repo / ".data-tools" / "projects" / "oldid" / "adapter.yaml").write_text(
        "version: 1\nnote: '" + line + "'\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 3
    assert "疑似明文凭据" in capsys.readouterr().out


def test_migrate_clean_repo_prints_next_step(make_repo, tmp_path, monkeypatch, capsys):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    (repo / ".data-tools" / "projects" / "oldid" / "personal.example.yaml").write_text(
        "version: 1\nkeys:\n  USER_TAG: {}\n", encoding="utf-8")
    (repo / ".data-tools" / "projects" / "oldid" / ".env.example").write_text("TOKEN=\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    assert ".data-tools/" in capsys.readouterr().out


def test_migrate_tolerates_non_utf8_cleanup_files(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    (repo / ".gitignore").write_bytes(
        "旧注释\n".encode("gbk")
        + b"# data-tools:begin\n/data-tools/\n/.data-tools/\n# data-tools:end\n"
    )
    (repo / "AGENTS.md").write_bytes(
        "团队说明\n".encode("gbk")
        + b"<!-- data-tools:begin -->\n## data\n<!-- data-tools:end -->\n"
    )
    guard = repo / ".data-tools" / ".gitignore"
    guard.write_bytes("自定义\n".encode("gbk") + b".env\n")
    assert main(["--project-dir", str(repo)]) == 0
    ig = (repo / ".gitignore").read_bytes()
    assert b"data-tools:begin" not in ig
    assert "旧注释".encode("gbk") in ig
    agents = (repo / "AGENTS.md").read_bytes()
    assert b"data-tools:begin" not in agents
    assert "团队说明".encode("gbk") in agents
    guard_bytes = guard.read_bytes()
    assert "自定义".encode("gbk") in guard_bytes
    assert b"personal.yaml" in guard_bytes and b".token.json" in guard_bytes


@pytest.mark.parametrize(
    "repos_yaml,forbidden",
    [
        (
            "  repos:\n    - 'https://alice:s3cr3t@'\n",
            ("alice", "s3cr3t"),
        ),
        (
            "  repos:\n    - 'alice:s3cr3t@host:repo'\n",
            ("alice", "s3cr3t", "host:repo"),
        ),
        (
            "  repos: 'https://alice:pa/ss@host/x:y'\n",
            ("alice", "pa/ss", "ss@host", "x:y"),
        ),
    ],
)
def test_migrate_unconvertible_repo_warning_hides_entry(
    make_repo, tmp_path, monkeypatch, capsys, repos_yaml, forbidden
):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    legacy = repo / ".data-tools" / "projects" / "oldid"
    (legacy / "report.yaml").write_text("git:\n" + repos_yaml, encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    out = capsys.readouterr().out
    assert "无法转换为项目 key" in out
    assert "请人工检查 report.yaml" in out
    for fragment in forbidden:
        assert fragment not in out


def test_migrate_converts_scalar_report_repo_path(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    other = make_repo("other", "git@git.example.com:team/other.git")
    legacy = repo / ".data-tools" / "projects" / "oldid"
    (legacy / "report.yaml").write_text(
        f"git:\n  repos: '{other.as_posix()}'\n", encoding="utf-8"
    )
    assert main(["--project-dir", str(repo)]) == 0
    report = yaml.safe_load(
        (repo / ".data-tools" / "report.yaml").read_text(encoding="utf-8")
    )
    assert report["git"]["repos"] == ["git.example.com/team/other"]


def test_migrate_does_not_coerce_non_string_report_repo_entries(
    make_repo, tmp_path, monkeypatch, capsys
):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    other = make_repo("other", "git@git.example.com:team/other.git")
    legacy = repo / ".data-tools" / "projects" / "oldid"
    (legacy / "report.yaml").write_text(
        f"git:\n  repos:\n    - '{other.as_posix()}'\n    - null\n    - true\n",
        encoding="utf-8",
    )

    assert main(["--project-dir", str(repo)]) == 0

    out = capsys.readouterr().out
    assert "无法转换为项目 key" in out
    assert "none" not in out
    report = yaml.safe_load(
        (repo / ".data-tools" / "report.yaml").read_text(encoding="utf-8")
    )
    assert report["git"]["repos"] == ["git.example.com/team/other", None, True]


def test_migrate_invalid_shared_yaml_blocks_commit_hint(
    make_repo, tmp_path, monkeypatch, capsys
):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    legacy = repo / ".data-tools" / "projects" / "oldid"
    (legacy / "git_hosts.yaml").write_text("user_tag: [unclosed\n", encoding="utf-8")

    assert main(["--project-dir", str(repo)]) == 3

    out = capsys.readouterr().out
    assert "git_hosts.yaml" in out
    assert "不要提交" in out
    assert "提交并推送" not in out


def test_migrate_invalid_personal_yaml_still_scans_shared_drift(
    make_repo, tmp_path, monkeypatch, capsys
):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    key_dir = tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud"
    key_dir.mkdir(parents=True)
    (key_dir / "personal.yaml").write_bytes(b"USER_TAG: \xff\n")
    legacy = repo / ".data-tools" / "projects" / "oldid"
    (legacy / "git_hosts.yaml").write_text("user_tag: lsh\n", encoding="utf-8")

    assert main(["--project-dir", str(repo)]) == 3

    out = capsys.readouterr().out
    assert "无法读取或不是 UTF-8" in out
    assert "user_tag" in out
    assert "不要提交" in out


def test_migrate_archives_invalid_old_config_out_of_assets(
    make_repo, tmp_path, monkeypatch, capsys
):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    old_config = repo / ".data-tools" / "config.yaml"
    old_config.write_text("default_project: [\n", encoding="utf-8")

    assert main(["--project-dir", str(repo)]) == 0

    assert not old_config.exists()
    key_dir = tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud"
    ws = next((key_dir / "workspaces").iterdir())
    archive = ws / ".migrated" / "config.yaml"
    assert archive.read_text(encoding="utf-8") == "default_project: [\n"
    out = capsys.readouterr().out
    assert "已从共享目录移出并备份" in out
    assert not (repo / ".data-tools" / "config.yaml").exists()


def test_migrate_keeps_old_config_when_global_config_write_fails(
    make_repo, tmp_path, monkeypatch, capsys
):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    target = tmp_path / "home" / "config.yaml"
    original_write_text = Path.write_text

    def failing_write_text(self, *args, **kwargs):
        if self == target:
            raise OSError("disk full")
        return original_write_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", failing_write_text)

    assert main(["--project-dir", str(repo)]) == 0

    old_config = repo / ".data-tools" / "config.yaml"
    assert old_config.exists()
    assert "update_check: false" in old_config.read_text(encoding="utf-8")
    assert not target.exists()
    assert "无法写入全局配置" in capsys.readouterr().out
