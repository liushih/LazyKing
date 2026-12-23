import json
import zipfile
from pathlib import Path

import pytest
import yaml

from runtime import config
from runtime.pack import PackError, import_pack, pack_all, pack_assets
from runtime.project import (
    ProjectError,
    list_packs,
    load_pack_manifest,
    resolve_project,
)


def _write_pack(root: Path, key: str, remotes: list[str] | None = None, name: str = "演示") -> Path:
    pack = root.joinpath(*key.split("/"))
    (pack / "browser" / "flows").mkdir(parents=True, exist_ok=True)
    (pack / "scripts").mkdir(parents=True, exist_ok=True)
    manifest = {"version": 1, "key": key, "name": name}
    if remotes is not None:
        manifest["remotes"] = remotes
    (pack / "pack.yaml").write_text(
        yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return pack


def test_assets_root_env_precedence_and_config_preserves_tools_dir(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    (home).mkdir()
    (home / "config.yaml").write_text("tools_dir: D:/tools\n", encoding="utf-8")
    configured = tmp_path / "assets-config"
    assert config.set_assets_dir(configured) == configured.resolve()
    saved = yaml.safe_load((home / "config.yaml").read_text(encoding="utf-8"))
    assert saved["tools_dir"] == "D:/tools"
    assert saved["assets_dir"] == str(configured.resolve())
    assert config.assets_root() == configured.resolve()

    override = tmp_path / "assets-env"
    monkeypatch.setenv("DATA_TOOLS_ASSETS_DIR", str(override))
    assert config.assets_root() == override.resolve()


def test_resolve_repo_matches_short_pack_key_and_isolates_workspaces(make_repo, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    monkeypatch.delenv("DATA_TOOLS_PROJECT_KEY", raising=False)
    assets_root = tmp_path / "assets"
    pack = _write_pack(assets_root, "hexincloud", ["http://git.example.com:36359/hexincloud/hexincloud.git"])
    config.set_assets_dir(assets_root)
    repo_a = make_repo("main", "http://git.example.com:36359/hexincloud/hexincloud.git")
    repo_b = make_repo("fixbug", "git@git.example.com:hexincloud/hexincloud.git")

    a = resolve_project(cwd=repo_a)
    b = resolve_project(cwd=repo_b)

    assert a.key == b.key == "hexincloud"
    assert a.assets == b.assets == pack.resolve()
    assert a.assets_source == "pack"
    assert a.root == repo_a.resolve()
    assert b.root == repo_b.resolve()
    assert a.local == home.resolve() / "projects" / "hexincloud"
    assert a.workspace != b.workspace
    assert a.workspace.parent == a.local / "workspaces"


def test_resolve_falls_back_to_repo_assets_when_no_external_pack(make_repo, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    assets_root = tmp_path / "assets"
    assets_root.mkdir()
    config.set_assets_dir(assets_root)
    repo = make_repo("legacy", "https://github.com/demo/legacy.git")
    (repo / ".data-tools").mkdir()

    project = resolve_project(cwd=repo)

    assert project.key == "github.com/demo/legacy"
    assert project.assets == (repo / ".data-tools").resolve()
    assert project.assets_source == "repo"


def test_resolve_from_pack_dir_without_git(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    monkeypatch.delenv("DATA_TOOLS_PROJECT_KEY", raising=False)
    assets_root = tmp_path / "assets"
    pack = _write_pack(assets_root, "legacy-erp", ["http://git.example.com/ai-devops/erp_us_code.git"])
    config.set_assets_dir(assets_root)
    scripts = pack / "scripts"
    scripts.mkdir(exist_ok=True)

    from_pack = resolve_project(cwd=scripts)
    explicit = resolve_project("legacy-erp", cwd=tmp_path)

    assert from_pack.key == "legacy-erp"
    assert from_pack.assets == pack.resolve()
    assert from_pack.root == pack.resolve()
    assert explicit.key == from_pack.key
    assert explicit.assets == from_pack.assets
    assert explicit.workspace == from_pack.workspace


def test_pack_manifest_validation_and_duplicate_remote(make_repo, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "pack.yaml").write_text("version: 2\nkey: demo\n", encoding="utf-8")
    with pytest.raises(ProjectError, match="版本"):
        load_pack_manifest(bad)
    (bad / "pack.yaml").write_text("version: 1\nkey: ../x\n", encoding="utf-8")
    with pytest.raises(ProjectError, match="key"):
        load_pack_manifest(bad)
    (bad / "pack.yaml").write_text("version: 1\nkey: demo\nremotes: [https://user:secret@host/x]\n", encoding="utf-8")
    with pytest.raises(ProjectError) as exc_info:
        load_pack_manifest(bad)
    assert "secret" not in str(exc_info.value)

    assets_root = tmp_path / "assets"
    remote = "http://git.example.com/team/repo.git"
    _write_pack(assets_root, "one", [remote])
    _write_pack(assets_root, "two", [remote])
    config.set_assets_dir(assets_root)
    repo = make_repo("repo", remote)
    with pytest.raises(ProjectError, match="多个项目包"):
        resolve_project(cwd=repo)


def test_list_packs_reports_manifest_and_local(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    assets_root = tmp_path / "assets"
    _write_pack(assets_root, "hexincloud", ["https://host/hexincloud.git"], name="鑫云")
    _write_pack(assets_root, "legacy-erp", [])
    (home / "projects" / "hexincloud").mkdir(parents=True)
    config.set_assets_dir(assets_root)

    items = list_packs()
    assert [item["key"] for item in items] == ["hexincloud", "legacy-erp"]
    assert items[0]["name"] == "鑫云"
    assert items[0]["remotes"] == ["https://host/hexincloud.git"]
    assert items[0]["path"] == str((assets_root / "hexincloud").resolve())


def test_pack_assets_excludes_personal_and_runtime_files(tmp_path):
    pack = _write_pack(tmp_path / "assets", "demo", ["https://host/demo.git"])
    (pack / "adapter.yaml").write_text("version: 1\n", encoding="utf-8")
    (pack / "personal.yaml").write_text("USER=alice\n", encoding="utf-8")
    (pack / ".env").write_text("PASS=secret\n", encoding="utf-8")
    (pack / ".env.example").write_text("PASS=\n", encoding="utf-8")
    (pack / ".token.json").write_text("{}", encoding="utf-8")
    (pack / "scripts" / "state.json").write_text("{}", encoding="utf-8")
    (pack / "scripts" / "t1_state_2.json").write_text("{}", encoding="utf-8")
    (pack / "reports").mkdir()
    (pack / "reports" / "r.md").write_text("private", encoding="utf-8")
    (pack / "browser" / "profiles" / "dev").mkdir(parents=True)
    (pack / "browser" / "profiles" / "dev" / "Cookie").write_text("secret", encoding="utf-8")
    (pack / "scripts" / "__pycache__").mkdir()
    (pack / "scripts" / "__pycache__" / "a.pyc").write_bytes(b"x")

    output = tmp_path / "share.zip"
    result = pack_assets(pack, output)

    assert result["files"] >= 2
    assert result["skipped"] >= 1
    with zipfile.ZipFile(output) as zf:
        names = set(zf.namelist())
    assert {"packs/demo/pack.yaml", "packs/demo/adapter.yaml", "packs/demo/.env.example"} <= names
    for name in names:
        assert name.startswith("packs/demo/")
        assert name not in {
            "packs/demo/personal.yaml",
            "packs/demo/.env",
            "packs/demo/.token.json",
            "packs/demo/scripts/state.json",
        }
        assert not name.endswith(".pyc")
        assert "/reports/" not in f"/{name}"
        assert "/profiles/" not in f"/{name}"


def test_import_pack_roundtrip_and_rejects_unsafe_archives(tmp_path):
    source = _write_pack(tmp_path / "source", "demo", ["https://host/demo.git"])
    (source / "adapter.yaml").write_text("version: 1\n", encoding="utf-8")
    (source / "personal.yaml").write_text("USER=alice\n", encoding="utf-8")
    archive = tmp_path / "demo.zip"
    pack_assets(source, archive)

    assets_root = tmp_path / "target"
    dest = import_pack(archive, assets_root)
    assert dest == (assets_root / "demo").resolve()
    assert (dest / "pack.yaml").is_file()
    assert (dest / "adapter.yaml").is_file()
    assert not (dest / "personal.yaml").exists()

    with pytest.raises(PackError, match="已存在"):
        import_pack(archive, assets_root)
    assert import_pack(archive, assets_root, replace=True) == dest

    secret_zip = tmp_path / "secret.zip"
    with zipfile.ZipFile(secret_zip, "w") as zf:
        zf.writestr("pack.yaml", "version: 1\nkey: demo\n")
        zf.writestr(".env", "PASS=secret\n")
    with pytest.raises(PackError, match="个人或运行文件"):
        import_pack(secret_zip, tmp_path / "target2")

    traversal_zip = tmp_path / "traversal.zip"
    with zipfile.ZipFile(traversal_zip, "w") as zf:
        zf.writestr("pack.yaml", "version: 1\nkey: demo\n")
        zf.writestr("../escape.txt", "x")
    with pytest.raises(PackError, match="非法路径"):
        import_pack(traversal_zip, tmp_path / "target3")

    missing_manifest = tmp_path / "missing.zip"
    with zipfile.ZipFile(missing_manifest, "w") as zf:
        zf.writestr("adapter.yaml", "version: 1\n")
    with pytest.raises(PackError, match="pack.yaml"):
        import_pack(missing_manifest, tmp_path / "target4")


def test_cli_assets_commands(make_repo, tmp_path, monkeypatch, capsys):
    from scripts import project as project_cli

    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    monkeypatch.delenv("DATA_TOOLS_PROJECT_KEY", raising=False)
    assets_root = tmp_path / "assets"
    assert project_cli.main(["set-assets-dir", str(assets_root)]) == 0
    assert assets_root.is_dir()
    capsys.readouterr()

    assert project_cli.main(["list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []

    assert project_cli.main(["import-pack", str(tmp_path / "missing.zip")]) == 2
    assert "[错误]" in capsys.readouterr().out

    src_root = tmp_path / "src"
    pack = _write_pack(src_root, "demo", ["https://host/demo.git"], name="演示项目")
    (src_root / "personal.yaml").write_text("USER=alice\n", encoding="utf-8")
    monkeypatch.setenv("DATA_TOOLS_ASSETS_DIR", str(src_root))
    repo = make_repo("repo", "https://host/demo.git")
    monkeypatch.chdir(repo)
    archive = tmp_path / "share.zip"
    assert project_cli.main(["pack", "--output", str(archive)]) == 0
    assert archive.is_file()
    capsys.readouterr()

    monkeypatch.setenv("DATA_TOOLS_ASSETS_DIR", str(assets_root))
    assert project_cli.main(["import-pack", str(archive)]) == 0
    capsys.readouterr()
    assert project_cli.main(["list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [item["key"] for item in listed] == ["demo"]
    assert listed[0]["name"] == "演示项目"

    assert project_cli.main(["show", "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["key"] == "demo"
    assert shown["assets"] == str((assets_root / "demo").resolve())
    assert shown["assets_source"] == "pack"
    assert shown["pack_manifest"] == str((assets_root / "demo" / "pack.yaml").resolve())


def test_data_tools_home_cannot_overlap_assets_dir(make_repo, tmp_path, monkeypatch):
    assets_root = tmp_path / "assets"
    _write_pack(assets_root, "hexincloud", ["http://git.example.com/hexincloud.git"])
    monkeypatch.setenv("DATA_TOOLS_HOME", str(assets_root))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    config.set_assets_dir(assets_root)
    repo = make_repo("main", "http://git.example.com/hexincloud.git")
    with pytest.raises(ProjectError, match="DATA_TOOLS_HOME"):
        resolve_project(cwd=repo)


def test_import_pack_accepts_manually_zipped_project_folder(tmp_path):
    source = _write_pack(tmp_path / "source", "demo", ["https://host/demo.git"])
    manual = tmp_path / "manual.zip"
    with zipfile.ZipFile(manual, "w") as zf:
        for path in source.rglob("*"):
            if path.is_file():
                zf.write(path, arcname="demo/" + path.relative_to(source).as_posix())

    dest = import_pack(manual, tmp_path / "target")
    assert dest == (tmp_path / "target" / "demo").resolve()
    assert (dest / "pack.yaml").is_file()

    extra = tmp_path / "extra.zip"
    with zipfile.ZipFile(extra, "w") as zf:
        zf.writestr("demo/pack.yaml", "version: 1\nkey: demo\n")
        zf.writestr("other/file.txt", "x")
    with pytest.raises(PackError, match="只包含一个项目包目录"):
        import_pack(extra, tmp_path / "target2")


def test_set_assets_dir_refuses_to_overwrite_malformed_global_config(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    config_path = home / "config.yaml"
    original = "tools_dir: D:/tools\ndata_tools:\n  check_interval_hours: 24\nbroken: [oops\n"
    config_path.write_text(original, encoding="utf-8")
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)

    with pytest.raises(config.ConfigError, match="config.yaml"):
        config.assets_root()
    with pytest.raises(config.ConfigError, match="config.yaml"):
        config.set_assets_dir(tmp_path / "assets")
    assert config_path.read_text(encoding="utf-8") == original


def test_cli_set_assets_dir_reports_malformed_config_without_overwrite(tmp_path, monkeypatch, capsys):
    from scripts import project as project_cli

    home = tmp_path / "home"
    home.mkdir()
    config_path = home / "config.yaml"
    original = "tools_dir: D:/tools\nbroken: [oops\n"
    config_path.write_text(original, encoding="utf-8")
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)

    assert project_cli.main(["set-assets-dir", str(tmp_path / "assets")]) == 2
    out = capsys.readouterr().out
    assert "[配置]" in out and "config.yaml" in out
    assert config_path.read_text(encoding="utf-8") == original


def test_cli_reports_filesystem_error_from_set_assets_dir(tmp_path, monkeypatch, capsys):
    from scripts import project as project_cli

    home_file = tmp_path / "home-file"
    home_file.write_text("not a directory", encoding="utf-8")
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home_file))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)

    assert project_cli.main(["set-assets-dir", str(tmp_path / "assets")]) == 2
    assert "[错误]" in capsys.readouterr().out


def test_import_pack_rejects_oversized_files_and_archives(tmp_path, monkeypatch):
    import runtime.pack as pack_module

    archive = tmp_path / "big.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("pack.yaml", "version: 1\nkey: demo\n")
        zf.writestr("big.txt", "x" * 128)

    monkeypatch.setattr(pack_module, "_MAX_IMPORT_FILE_BYTES", 64)
    with pytest.raises(PackError, match="大小|过大|限制"):
        import_pack(archive, tmp_path / "target1")

    monkeypatch.setattr(pack_module, "_MAX_IMPORT_FILE_BYTES", 1024)
    monkeypatch.setattr(pack_module, "_MAX_IMPORT_TOTAL_BYTES", 128)
    with pytest.raises(PackError, match="大小|过大|限制"):
        import_pack(archive, tmp_path / "target2")


def test_import_pack_rejects_too_many_entries(tmp_path, monkeypatch):
    import runtime.pack as pack_module

    archive = tmp_path / "many.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("pack.yaml", "version: 1\nkey: demo\n")
        for index in range(4):
            zf.writestr(f"file{index}.txt", "x")
    monkeypatch.setattr(pack_module, "_MAX_IMPORT_ENTRIES", 3)

    with pytest.raises(PackError, match="数量|过多|限制"):
        import_pack(archive, tmp_path / "target")


def test_import_pack_rejects_conflicting_and_duplicate_entries(tmp_path):
    conflict = tmp_path / "conflict.zip"
    with zipfile.ZipFile(conflict, "w") as zf:
        zf.writestr("demo/pack.yaml", "version: 1\nkey: demo\n")
        zf.writestr("demo/a", "file")
        zf.writestr("demo/a/b", "nested")
    with pytest.raises(PackError, match="路径冲突"):
        import_pack(conflict, tmp_path / "target1")

    duplicate = tmp_path / "duplicate.zip"
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with zipfile.ZipFile(duplicate, "w") as zf:
            zf.writestr("pack.yaml", "version: 1\nkey: demo\n")
            zf.writestr("adapter.yaml", "first")
            zf.writestr("adapter.yaml", "second")
    with pytest.raises(PackError, match="重复路径"):
        import_pack(duplicate, tmp_path / "target2")


def test_import_pack_wraps_filesystem_errors(tmp_path, monkeypatch):
    import runtime.pack as pack_module

    source = _write_pack(tmp_path / "source", "demo", ["https://host/demo.git"])
    archive = tmp_path / "demo.zip"
    pack_assets(source, archive)

    def failing_move(*args, **kwargs):
        raise OSError("磁盘已满")

    monkeypatch.setattr(pack_module.shutil, "move", failing_move)
    with pytest.raises(PackError, match="磁盘已满"):
        import_pack(archive, tmp_path / "target")
    assert not (tmp_path / "target" / "demo").exists()


def test_cli_import_pack_reports_filesystem_errors(tmp_path, monkeypatch, capsys):
    from scripts import project as project_cli
    import runtime.pack as pack_module

    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    assets_root = tmp_path / "assets"
    config.set_assets_dir(assets_root)

    source = _write_pack(tmp_path / "source", "demo", ["https://host/demo.git"])
    archive = tmp_path / "demo.zip"
    pack_assets(source, archive)

    def failing_move(*args, **kwargs):
        raise OSError("磁盘已满")

    monkeypatch.setattr(pack_module.shutil, "move", failing_move)
    assert project_cli.main(["import-pack", str(archive)]) == 2
    out = capsys.readouterr().out
    assert "[错误]" in out and "磁盘已满" in out


def test_git_repo_remote_wins_over_pack_yaml_in_repo_or_parent(make_repo, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    monkeypatch.delenv("DATA_TOOLS_PROJECT_KEY", raising=False)
    assets_root = tmp_path / "assets"
    external = _write_pack(
        assets_root, "hexincloud", ["http://git.example.com/hexincloud/hexincloud.git"]
    )
    config.set_assets_dir(assets_root)
    repo = make_repo("main", "http://git.example.com/hexincloud/hexincloud.git")
    (repo / "pack.yaml").write_text(
        yaml.safe_dump({"version": 1, "key": "stray", "name": "stray"}, allow_unicode=True),
        encoding="utf-8",
    )
    nested = repo / "sub"
    nested.mkdir()

    for cwd in (repo, nested):
        project = resolve_project(cwd=cwd)
        assert project.key == "hexincloud"
        assert project.assets == external.resolve()
        assert project.assets_source == "pack"
        assert project.root == repo.resolve()


def test_invalid_pack_manifest_is_listed_and_not_silently_ignored(make_repo, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    monkeypatch.delenv("DATA_TOOLS_PROJECT_KEY", raising=False)
    assets_root = tmp_path / "assets"
    config.set_assets_dir(assets_root)
    broken = assets_root / "broken"
    broken.mkdir(parents=True)
    (broken / "pack.yaml").write_text("version: 99\nkey: broken\n", encoding="utf-8")

    items = list_packs()
    assert len(items) == 1
    assert items[0]["path"] == str(broken.resolve())
    assert "版本" in items[0]["error"]

    repo = make_repo("other", "https://host/other.git")
    with pytest.raises(ProjectError, match="清单无效|无效"):
        resolve_project(cwd=repo)


def test_cli_list_marks_invalid_pack(tmp_path, monkeypatch, capsys):
    from scripts import project as project_cli

    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    assets_root = tmp_path / "assets"
    config.set_assets_dir(assets_root)
    broken = assets_root / "broken"
    broken.mkdir(parents=True)
    (broken / "pack.yaml").write_text("version: 99\nkey: broken\n", encoding="utf-8")

    assert project_cli.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "[无效]" in out and "版本" in out

    assert project_cli.main(["list", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload[0]["path"] == str(broken.resolve())
    assert "版本" in payload[0]["error"]
    assert payload[0]["key"] is None
    assert payload[0]["name"] == ""
    assert payload[0]["remotes"] == []
    assert payload[0]["local"] is None
    assert payload[0]["local_exists"] is False


def test_resolve_project_wraps_malformed_global_config_as_project_error(
    make_repo, tmp_path, monkeypatch
):
    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text("tools_dir: D:/tools\nbroken: [oops\n", encoding="utf-8")
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    monkeypatch.delenv("DATA_TOOLS_PROJECT_KEY", raising=False)
    repo = make_repo("repo", "https://host/demo.git")

    with pytest.raises(ProjectError, match="config.yaml"):
        resolve_project(cwd=repo)


def test_cli_config_and_collect_report_malformed_global_config(make_repo, tmp_path, monkeypatch, capsys):
    from scripts import collect as collect_cli
    from scripts import config as config_cli

    home = tmp_path / "home"
    home.mkdir()
    (home / "config.yaml").write_text("tools_dir: D:/tools\nbroken: [oops\n", encoding="utf-8")
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    monkeypatch.delenv("DATA_TOOLS_PROJECT_KEY", raising=False)
    repo = make_repo("repo", "https://host/demo.git")
    monkeypatch.chdir(repo)

    assert config_cli.main(["check"]) == 2
    assert "[配置]" in capsys.readouterr().out
    assert collect_cli.main([]) == 2
    assert "config.yaml" in capsys.readouterr().err


def test_import_pack_rejects_unsupported_compression_as_pack_error(tmp_path):
    archive = tmp_path / "unsupported.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("pack.yaml", "version: 1\nkey: demo\n")
    raw = bytearray(archive.read_bytes())
    local = raw.find(b"PK\x03\x04")
    central = raw.find(b"PK\x01\x02")
    assert local >= 0 and central >= 0
    raw[local + 8 : local + 10] = (93).to_bytes(2, "little")
    raw[central + 10 : central + 12] = (93).to_bytes(2, "little")
    archive.write_bytes(raw)

    with pytest.raises(PackError, match="导入资产包失败"):
        import_pack(archive, tmp_path / "target")


def test_import_pack_replace_restores_existing_pack_when_move_fails(tmp_path, monkeypatch):
    import runtime.pack as pack_module

    source = _write_pack(tmp_path / "source", "demo", ["https://host/demo.git"])
    (source / "adapter.yaml").write_text("new\n", encoding="utf-8")
    archive = tmp_path / "demo.zip"
    pack_assets(source, archive)

    target = tmp_path / "target"
    existing = _write_pack(target, "demo", ["https://host/demo.git"])
    (existing / "marker.txt").write_text("old", encoding="utf-8")

    def failing_move(*args, **kwargs):
        raise OSError("磁盘已满")

    monkeypatch.setattr(pack_module.shutil, "move", failing_move)
    with pytest.raises(PackError, match="磁盘已满"):
        import_pack(archive, target, replace=True)
    assert (existing / "marker.txt").read_text(encoding="utf-8") == "old"
    assert not list(target.glob(".pack-backup-*"))


def test_pack_all_bundles_every_pack_under_tool_packs_layout(tmp_path):
    assets_root = tmp_path / "packs"
    one = _write_pack(assets_root, "one", ["https://host/one.git"])
    two = _write_pack(assets_root, "two", ["https://host/two.git"])
    (one / "adapter.yaml").write_text("version: 1\n", encoding="utf-8")
    (two / "browser" / "flows" / "smoke.yaml").write_text("version: 1\nflow: smoke\n", encoding="utf-8")
    (two / ".env").write_text("PASS=secret\n", encoding="utf-8")

    output = tmp_path / "all.zip"
    result = pack_all(assets_root, output)

    assert result["keys"] == ["one", "two"]
    assert result["skipped"] >= 1
    with zipfile.ZipFile(output) as zf:
        names = set(zf.namelist())
    assert "packs/one/pack.yaml" in names
    assert "packs/one/adapter.yaml" in names
    assert "packs/two/pack.yaml" in names
    assert "packs/two/browser/flows/smoke.yaml" in names
    assert not any(name.endswith("/.env") for name in names)

    extracted = tmp_path / "extracted"
    with zipfile.ZipFile(output) as zf:
        zf.extractall(extracted)
    assert (extracted / "packs" / "one" / "pack.yaml").is_file()
    assert (extracted / "packs" / "two" / "pack.yaml").is_file()


def test_pack_all_reports_invalid_or_empty_root(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(PackError, match="没有可打包"):
        pack_all(empty, tmp_path / "a.zip")

    broken_root = tmp_path / "broken"
    bad = broken_root / "bad"
    bad.mkdir(parents=True)
    (bad / "pack.yaml").write_text("version: 99\nkey: bad\n", encoding="utf-8")
    with pytest.raises(PackError, match="清单无效"):
        pack_all(broken_root, tmp_path / "b.zip")


def test_pack_rejects_local_absolute_paths(tmp_path):
    pack = _write_pack(tmp_path / "assets", "demo", ["https://host/demo.git"])
    (pack / "scripts" / "run.py").write_text(
        "OUT = r'D:\\project\\demo\\out'\n", encoding="utf-8"
    )
    with pytest.raises(PackError, match="绝对路径"):
        pack_assets(pack, tmp_path / "share.zip")

    (pack / "scripts" / "run.py").write_text(
        "OUT = r'D:\\project\\demo\\out'  # noqa: abs-path\n", encoding="utf-8"
    )
    assert pack_assets(pack, tmp_path / "share.zip")["files"] >= 2


def test_pack_allows_system_font_paths_and_placeholders(tmp_path):
    pack = _write_pack(tmp_path / "assets", "demo", ["https://host/demo.git"])
    (pack / "scripts" / "font.py").write_text(
        'FONT = "C:/Windows/Fonts/msyh.ttc"\n', encoding="utf-8"
    )
    (pack / "pitfalls.md").write_text(
        "- 现象：报错 at d:/.../wms/returns/returnList\n", encoding="utf-8"
    )
    assert pack_assets(pack, tmp_path / "share.zip")["files"] >= 2


def test_import_pack_rejects_local_absolute_paths(tmp_path):
    archive = tmp_path / "abs.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("pack.yaml", "version: 1\nkey: demo\n")
        zf.writestr("scripts/run.py", "PATH = '/Users/alice/config/.env'\n")
    with pytest.raises(PackError, match="绝对路径"):
        import_pack(archive, tmp_path / "target")
    assert not (tmp_path / "target" / "demo").exists()


def test_import_pack_accepts_tool_packs_prefix_archive(tmp_path):
    source = _write_pack(tmp_path / "source", "demo", ["https://host/demo.git"])
    (source / "adapter.yaml").write_text("version: 1\n", encoding="utf-8")
    archive = tmp_path / "demo.zip"
    pack_assets(source, archive)

    dest = import_pack(archive, tmp_path / "target")
    assert dest == (tmp_path / "target" / "demo").resolve()
    assert (dest / "pack.yaml").is_file()
    assert (dest / "adapter.yaml").is_file()


def test_cli_pack_all(tmp_path, monkeypatch, capsys):
    from scripts import project as project_cli

    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    assets_root = tmp_path / "packs"
    _write_pack(assets_root, "demo", ["https://host/demo.git"])
    monkeypatch.setenv("DATA_TOOLS_ASSETS_DIR", str(assets_root))
    output = tmp_path / "share.zip"
    assert project_cli.main(["pack", "--all", "--output", str(output)]) == 0
    out = capsys.readouterr().out
    assert "demo" in out and output.name in out
    with zipfile.ZipFile(output) as zf:
        assert "packs/demo/pack.yaml" in zf.namelist()

    assert project_cli.main(["pack", "--all", "--project", "demo"]) == 2
    assert "--all" in capsys.readouterr().out


def test_nested_pack_yaml_inside_valid_pack_is_ignored(make_repo, tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    monkeypatch.delenv("DATA_TOOLS_ASSETS_DIR", raising=False)
    monkeypatch.delenv("DATA_TOOLS_PROJECT_KEY", raising=False)
    assets_root = tmp_path / "assets"
    demo = _write_pack(assets_root, "demo", ["https://host/demo.git"])
    fixtures = demo / "scripts" / "fixtures"
    fixtures.mkdir(parents=True)
    (fixtures / "pack.yaml").write_text("version: 99\nkey: fixture\n", encoding="utf-8")
    config.set_assets_dir(assets_root)

    items = list_packs()
    assert [item["key"] for item in items] == ["demo"]
    assert all("error" not in item for item in items)

    repo = make_repo("other", "https://host/other.git")
    (repo / ".data-tools").mkdir()
    project = resolve_project(cwd=repo)
    assert project.key == "host/other"
    assert project.assets == (repo / ".data-tools").resolve()
    assert project.assets_source == "repo"
