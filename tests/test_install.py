from pathlib import Path

import pytest

from scripts.install import (
    GENERATED,
    TARGETS,
    detect_targets,
    install,
    main,
    remove,
    render,
    skill_names,
)

NAMES = ("data-gen-core", "db-access", "adapter-bootstrap", "report-writer", "git-workflow")


@pytest.fixture
def tools(tmp_path):
    root = tmp_path / "tools"
    for name in NAMES:
        d = root / "skills" / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: {name} 测试\n---\n\n# {name}\n\n正文 <TOOLS_DIR>\n",
            encoding="utf-8",
        )
    return root


def test_targets_cover_all_ai_tools():
    assert TARGETS == ("claude", "dsh", "cursor", "codex")


def test_skill_names_discovers_browser_test(tmp_path):
    path = tmp_path / "skills" / "browser-test"
    path.mkdir(parents=True)
    (path / "SKILL.md").write_text("---\nname: browser-test\ndescription: 测试\n---\n", encoding="utf-8")
    assert "browser-test" in skill_names(tmp_path)


def test_install_writes_global_entries_for_all_targets(tmp_path, tools):
    paths = install(["claude", "dsh", "cursor", "codex"], tools, home=tmp_path)
    assert (tmp_path / ".claude/skills/data-gen-core/SKILL.md").exists()
    assert (tmp_path / ".dsh/skills/data-gen-core/SKILL.md").exists()
    assert (tmp_path / ".cursor/skills/data-gen-core/SKILL.md").exists()
    codex = (tmp_path / ".codex/AGENTS.md").read_text(encoding="utf-8")
    assert "data-gen-core" in codex and tools.as_posix() in codex
    text = (tmp_path / ".cursor/skills/data-gen-core/SKILL.md").read_text(encoding="utf-8")
    assert "<TOOLS_DIR>" not in text and text.startswith("---\n")
    assert all(str(path).startswith(str(tmp_path)) for path in paths)


def test_all_detects_installed_targets(tmp_path, tools, capsys, monkeypatch):
    (tmp_path / ".claude").mkdir()
    assert detect_targets(tmp_path) == ["claude"]
    assert main(["--target", "all", "--tools-dir", str(tools), "--home", str(tmp_path)]) == 0
    assert (tmp_path / ".claude/skills/data-gen-core/SKILL.md").exists()
    assert not (tmp_path / ".cursor").exists()


def test_remove_cleans_global_entries(tmp_path, tools):
    install(["claude", "codex"], tools, home=tmp_path)
    remove(["claude", "codex"], tools, home=tmp_path)
    assert not (tmp_path / ".claude/skills/data-gen-core").exists()
    assert "data-tools:begin" not in (tmp_path / ".codex/AGENTS.md").read_text(encoding="utf-8")


def test_install_prunes_stale_generated_skills_only(tmp_path, tools):
    install(["claude", "dsh", "cursor"], tools, home=tmp_path)
    for tool in ("claude", "dsh", "cursor"):
        stale = tmp_path / f".{tool}/skills/old-skill"
        stale.mkdir(parents=True)
        (stale / "SKILL.md").write_text(f"---\nname: old-skill\n---\n\n{GENERATED}old\n", encoding="utf-8")
    user = tmp_path / ".claude/skills/my-skill"
    user.mkdir(parents=True)
    (user / "SKILL.md").write_text("---\nname: my-skill\n---\n\nmine\n", encoding="utf-8")

    install(["claude", "dsh", "cursor"], tools, home=tmp_path)

    for tool in ("claude", "dsh", "cursor"):
        assert not (tmp_path / f".{tool}/skills/old-skill/SKILL.md").exists()
    assert (user / "SKILL.md").read_text(encoding="utf-8") == "---\nname: my-skill\n---\n\nmine\n"


def test_install_skips_undecodable_stale_skill_files(tmp_path, tools):
    broken = tmp_path / ".claude/skills/broken"
    broken.mkdir(parents=True)
    (broken / "SKILL.md").write_bytes(b"\xff\xfe\x00not-utf8")

    install(["claude"], tools, home=tmp_path)

    assert (tmp_path / ".claude/skills/data-gen-core/SKILL.md").exists()
    assert (broken / "SKILL.md").read_bytes() == b"\xff\xfe\x00not-utf8"
    remove(["claude"], tools, home=tmp_path)
    assert not (tmp_path / ".claude/skills/data-gen-core").exists()
    assert (broken / "SKILL.md").exists()


def test_remove_prunes_stale_generated_skills(tmp_path, tools):
    install(["dsh"], tools, home=tmp_path)
    stale = tmp_path / ".dsh/skills/old-skill"
    stale.mkdir(parents=True)
    (stale / "SKILL.md").write_text(f"---\nname: old-skill\n---\n\n{GENERATED}old\n", encoding="utf-8")
    user = tmp_path / ".dsh/skills/my-skill"
    user.mkdir(parents=True)
    (user / "SKILL.md").write_text("---\nname: my-skill\n---\n\nmine\n", encoding="utf-8")

    remove(["dsh"], tools, home=tmp_path)

    assert not (tmp_path / ".dsh/skills/old-skill").exists()
    assert (user / "SKILL.md").exists()


def test_detect_targets_returns_all_existing_in_target_order(tmp_path):
    for name in (".codex", ".cursor", ".claude", ".dsh"):
        (tmp_path / name).mkdir()
    assert detect_targets(tmp_path) == ["claude", "dsh", "cursor", "codex"]


def test_detect_targets_empty_when_none_installed(tmp_path):
    assert detect_targets(tmp_path) == []


def test_cli_all_without_detected_targets_prints_hint(tmp_path, tools, capsys):
    code = main(["--target", "all", "--tools-dir", str(tools), "--home", str(tmp_path)])
    assert code == 0
    out = capsys.readouterr().out
    assert (
        "未检测到已安装的 AI 工具（~/.claude 等），请用 --target 指定：claude,dsh,cursor,codex"
        in out
    )


def test_cli_scope_only_accepts_global(tmp_path, tools, capsys):
    code = main(
        [
            "--target",
            "claude",
            "--scope",
            "project",
            "--tools-dir",
            str(tools),
            "--home",
            str(tmp_path),
        ]
    )
    assert code == 2
    assert capsys.readouterr().err
    assert not (tmp_path / ".claude").exists()


@pytest.mark.parametrize("extra", [["--project-dir", "x"], ["--portable"]])
def test_cli_removed_flags_are_rejected(tmp_path, tools, extra):
    with pytest.raises(SystemExit) as exc:
        main(["--target", "claude", "--tools-dir", str(tools), "--home", str(tmp_path), *extra])
    assert exc.value.code == 2


def test_claude_skill_has_name_and_description(tmp_path, tools):
    paths = install(["claude"], tools, home=tmp_path)
    by_name = {p.parent.name: p for p in paths}
    text = by_name["data-gen-core"].read_text(encoding="utf-8")
    assert "name: data-gen-core" in text
    assert "description:" in text
    assert by_name["data-gen-core"].name == "SKILL.md"


def test_tools_dir_placeholder_is_replaced(tmp_path, tools):
    paths = install(["claude"], tools, home=tmp_path)
    text = paths[0].read_text(encoding="utf-8")
    assert "<TOOLS_DIR>" not in text
    assert tools.as_posix() in text


def test_render_always_replaces_tools_dir(tmp_path, tools):
    text = render("claude", "demo", "正文 <TOOLS_DIR>", "描述", tools)
    assert "<TOOLS_DIR>" not in text
    assert tools.as_posix() in text
    assert text.startswith("---\n")


def test_cursor_skill_is_global_frontmatter_file(tmp_path, tools):
    paths = install(["cursor"], tools, home=tmp_path)
    target = next(p for p in paths if p.parent.name == "data-gen-core")
    assert target == tmp_path / ".cursor" / "skills" / "data-gen-core" / "SKILL.md"
    text = target.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "<TOOLS_DIR>" not in text


def test_codex_block_is_not_duplicated(tmp_path, tools):
    install(["codex"], tools, home=tmp_path)
    install(["codex"], tools, home=tmp_path)
    text = (tmp_path / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
    assert text.count("data-tools:begin") == 1
    assert text.count("data-tools:end") == 1
    assert f"详细规则：{tools.as_posix()}/skills" in text


def test_codex_block_lists_discovered_skills(tmp_path):
    root = tmp_path / "tools"
    _make_skill(root, "alpha")
    _make_skill(root, "beta")
    install(["codex"], root, home=tmp_path)
    text = (tmp_path / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
    assert "alpha" in text
    assert "beta" in text


def test_codex_remove_keeps_user_content(tmp_path, tools):
    out = tmp_path / ".codex" / "AGENTS.md"
    out.parent.mkdir(parents=True)
    out.write_text("# 用户内容\n", encoding="utf-8")
    install(["codex"], tools, home=tmp_path)
    remove(["codex"], tools, home=tmp_path)
    text = out.read_text(encoding="utf-8")
    assert "# 用户内容" in text
    assert "data-tools:begin" not in text


def test_dsh_skill_lands_in_dsh_home(tmp_path, tools):
    paths = install(["dsh"], tools, home=tmp_path)
    target = tmp_path / ".dsh" / "skills" / "data-gen-core" / "SKILL.md"
    assert target.exists() and target in paths
    text = target.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "name: data-gen-core" in text
    assert "<TOOLS_DIR>" not in text


def test_dsh_remove_cleans_up(tmp_path, tools):
    install(["dsh"], tools, home=tmp_path)
    remove(["dsh"], tools, home=tmp_path)
    assert not (tmp_path / ".dsh" / "skills" / "data-gen-core").exists()


def test_cli_remove_cleans_entries(tmp_path, tools):
    assert main(["--target", "claude", "--tools-dir", str(tools), "--home", str(tmp_path)]) == 0
    assert (
        main(
            ["--target", "claude", "--remove", "--tools-dir", str(tools), "--home", str(tmp_path)]
        )
        == 0
    )
    assert not (tmp_path / ".claude" / "skills" / "data-gen-core").exists()


def test_cli_rejects_unknown_target(tmp_path, tools, capsys):
    code = main(["--target", "bogus", "--tools-dir", str(tools), "--home", str(tmp_path)])
    assert code == 2
    assert "bogus" in capsys.readouterr().err


def _make_skill(root: Path, name: str) -> None:
    d = root / "skills" / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {name} 测试\n---\n\n# {name}\n", encoding="utf-8"
    )


def test_new_skill_directory_is_installed_without_code_change(tmp_path):
    root = tmp_path / "tools"
    _make_skill(root, "brand-new")
    install(["dsh"], root, home=tmp_path)
    assert (tmp_path / ".dsh" / "skills" / "brand-new" / "SKILL.md").exists()


def test_underscore_directory_is_not_installed(tmp_path):
    root = tmp_path / "tools"
    _make_skill(root, "_TEMPLATE")
    paths = install(["dsh"], root, home=tmp_path)
    assert paths == []
    assert not (tmp_path / ".dsh" / "skills" / "_TEMPLATE").exists()


def test_skill_names_discovers_jenkins_deploy(tmp_path):
    path = tmp_path / "skills" / "jenkins-deploy"
    path.mkdir(parents=True)
    (path / "SKILL.md").write_text("---\nname: jenkins-deploy\ndescription: 测试\n---\n", encoding="utf-8")
    assert "jenkins-deploy" in skill_names(tmp_path)
