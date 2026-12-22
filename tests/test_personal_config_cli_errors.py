import pytest

from scripts import mongo, query, redis, run


@pytest.fixture
def missing_personal(project_env):
    adapter = "version: 1\nproject: demo\nenvs:\n  dev:\n    base_url: ${BASE}\n"
    (project_env.assets / "adapter.yaml").write_text(adapter, encoding="utf-8")
    # 过渡：Task 3 迁移脚本前，旧 load_adapter 仍按 config.project_dir(project.key) 读 local
    (project_env.local / "adapter.yaml").write_text(adapter, encoding="utf-8")
    return project_env


@pytest.mark.parametrize(
    "runner,args",
    [
        (run.main, ["--entity", "x"]),
        (query.main, ["--sql", "select 1"]),
        (mongo.main, ["--collection", "c", "--find", "{}"]),
        (redis.main, ["--cmd", "GET x"]),
    ],
)
def test_cli_reports_missing_personal_config(runner, args, missing_personal, capsys):
    assert runner(["--project", missing_personal.key, *args]) == 2
    out = capsys.readouterr().out
    assert "[配置]" in out and "project-setup" in out
