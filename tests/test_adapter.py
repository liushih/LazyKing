import pytest

from runtime import adapter

MINIMAL = """version: 1
project: demo
envs:
  dev:
    base_url: ${BASE}
    db_prefix: DEV
auth:
  type: none
entities:
  order:
    description: 测试单
    stop_at: DONE
    id_rule: "T{idx}"
    steps:
      - id: create
        call: POST /x
pitfalls: []
"""


def _write_adapter(project, body: str, env: str = "BASE=http://example\n"):
    (project.assets / "adapter.yaml").write_text(body, encoding="utf-8")
    (project.local / ".env").write_text(env, encoding="utf-8")
    return project


def test_missing_var_raises(project_env):
    _write_adapter(project_env, MINIMAL.replace("${BASE}", "${NOPE}"))
    with pytest.raises(adapter.AdapterError, match="NOPE"):
        adapter.load_adapter(project_env)


def test_step_with_two_modes_raises(project_env):
    _write_adapter(
        project_env,
        MINIMAL.replace("        call: POST /x", "        call: POST /x\n        poll: GET /y"),
    )
    with pytest.raises(adapter.AdapterError, match="exactly one"):
        adapter.load_adapter(project_env)


def test_entity_without_steps_raises(project_env):
    _write_adapter(project_env, MINIMAL.replace("      - id: create\n        call: POST /x\n", ""))
    with pytest.raises(adapter.AdapterError, match="steps"):
        adapter.load_adapter(project_env)


def test_loads_and_substitutes(project_env):
    _write_adapter(project_env, MINIMAL)
    a = adapter.load_adapter(project_env)
    assert a.project == "demo"
    assert a.envs["dev"]["base_url"] == "http://example"


def test_adapter_is_read_from_assets(project_env):
    (project_env.local / "adapter.yaml").write_text(MINIMAL, encoding="utf-8")
    (project_env.local / ".env").write_text("BASE=http://example\n", encoding="utf-8")
    with pytest.raises(adapter.AdapterError, match="未找到适配层") as caught:
        adapter.load_adapter(project_env)
    assert str(project_env.assets) in str(caught.value)


def test_unknown_before_target_raises(project_env):
    _write_adapter(
        project_env,
        MINIMAL.replace("        call: POST /x", "        call: POST /x\n        before: [nope]"),
    )
    with pytest.raises(adapter.AdapterError, match="nope"):
        adapter.load_adapter(project_env)


def test_boolean_like_body_key_raises(project_env):
    _write_adapter(
        project_env,
        MINIMAL.replace(
            "        call: POST /x",
            "        call: POST /x\n        body:\n          no: ${BASE}",
        ),
    )
    with pytest.raises(adapter.AdapterError, match="引号"):
        adapter.load_adapter(project_env)


def test_loads_value_from_personal_yaml(project_env):
    _write_adapter(project_env, MINIMAL, env="")
    (project_env.local / "personal.yaml").write_text(
        "BASE: http://personal\n", encoding="utf-8"
    )
    assert adapter.load_adapter(project_env).envs["dev"]["base_url"] == "http://personal"


def test_missing_personal_guides_setup(project_env):
    _write_adapter(project_env, MINIMAL, env="")
    with pytest.raises(adapter.AdapterError, match="project-setup"):
        adapter.load_adapter(project_env)


def test_invalid_personal_yaml_guides_setup(project_env):
    _write_adapter(project_env, MINIMAL)
    (project_env.local / "personal.yaml").write_text(
        "a: [\n", encoding="utf-8"
    )
    with pytest.raises(adapter.AdapterError, match="project-setup"):
        adapter.load_adapter(project_env)
