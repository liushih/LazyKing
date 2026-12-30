from pathlib import Path

import pytest

from runtime.browser.config import (
    BrowserConfigError,
    list_flows,
    load_browser_config,
    load_flow,
    profile_path,
    find_unresolved,
    resolve_variables,
)


def test_loads_env_login_and_defaults(project):
    cfg = load_browser_config(project)
    assert cfg.project == "demo"
    assert cfg.default_env == "dev"
    assert cfg.timeout_ms == 12000
    assert cfg.headless is True
    assert cfg.envs["dev"].base_url == "http://localhost"
    assert cfg.envs["dev"].values["api"] == "http://localhost/api"
    assert cfg.login.username == "admin"
    assert cfg.login.success_url_path == "/index"
    assert cfg.login.success_localstorage == {"Admin-Token": ".+"}


def test_headless_defaults_to_true_when_omitted(project):
    path = project.assets / "browser" / "browser.yaml"
    text = path.read_text(encoding="utf-8").replace("  headless: true\n", "")
    assert "headless:" not in text
    path.write_text(text, encoding="utf-8")
    assert load_browser_config(project).headless is True


def test_explicit_headless_false_is_respected(project):
    path = project.assets / "browser" / "browser.yaml"
    text = path.read_text(encoding="utf-8").replace("  headless: true\n", "  headless: false\n")
    assert "headless: false" in text
    path.write_text(text, encoding="utf-8")
    assert load_browser_config(project).headless is False


def test_browser_yaml_project_field_is_ignored(project):
    path = project.assets / "browser" / "browser.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("project: demo", "project: some-old-name"),
        encoding="utf-8",
    )
    cfg = load_browser_config(project)
    assert cfg.project == project.key == "demo"


def test_unknown_browser_field_raises(project):
    path = project.assets / "browser" / "browser.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "\nunknown: 1\n", encoding="utf-8")
    with pytest.raises(BrowserConfigError, match="unknown"):
        load_browser_config(project)


def test_login_steps_and_impl_conflict_raises(project):
    path = project.assets / "browser" / "browser.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "  steps:\n", "  impl: scripts/login.py:run\n  steps:\n"
        ),
        encoding="utf-8",
    )
    with pytest.raises(BrowserConfigError, match="steps"):
        load_browser_config(project)


def test_resolve_variables_precedence(project):
    cfg = load_browser_config(project)
    flow = load_flow(project, "smoke")
    values = resolve_variables(cfg, flow, "dev", {"order_no": "A1"}, {"EXTRA": "x"})
    assert values["order_no"] == "A1"
    assert values["BASE_URL"] == "http://localhost"
    assert values["api"] == "http://localhost/api"
    assert values["EXTRA"] == "x"


def test_missing_required_variable_lists_name(project):
    cfg = load_browser_config(project)
    flow = load_flow(project, "smoke")
    with pytest.raises(BrowserConfigError, match="order_no"):
        resolve_variables(cfg, flow, "dev", {})


def test_flow_name_must_match_filename(project):
    path = project.assets / "browser" / "flows" / "smoke.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("flow: smoke", "flow: other"), encoding="utf-8")
    with pytest.raises(BrowserConfigError, match="flow"):
        load_flow(project, "smoke")


def test_unknown_step_field_raises(project):
    path = project.assets / "browser" / "flows" / "smoke.yaml"
    path.write_text(
        path.read_text(encoding="utf-8") + "    sleep: 1\n",
        encoding="utf-8",
    )
    with pytest.raises(BrowserConfigError, match="sleep"):
        load_flow(project, "smoke")


def test_login_url_can_use_base_url_placeholder(project):
    path = project.assets / "browser" / "browser.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("${WEB}/login", "${BASE_URL}/login"),
        encoding="utf-8",
    )
    cfg = load_browser_config(project)
    assert cfg.login.url == "${BASE_URL}/login"


def test_profile_path_defaults_to_workspace(project):
    cfg = load_browser_config(project)
    assert profile_path(project, cfg, "dev") == project.workspace / "browser" / "profiles" / "dev"
    assert profile_path(project, cfg, "dev", Path("custom")) == Path("custom")


def test_list_flows(project):
    flows = list_flows(project)
    assert [flow.name for flow in flows] == ["smoke"]
    assert flows[0].vars["order_no"].required is True


def test_find_unresolved_lists_undeclared_placeholders(project):
    path = project.assets / "browser" / "flows" / "smoke.yaml"
    path.write_text(
        path.read_text(encoding="utf-8") + "  - name: 断言\n    expect_url: {contains: \"${MISSING_ONE}/${order_no}/${MISSING_TWO}\"}\n",
        encoding="utf-8",
    )
    cfg = load_browser_config(project)
    flow = load_flow(project, "smoke")
    variables = resolve_variables(cfg, flow, "dev", {"order_no": "A1"}, {})
    assert find_unresolved(flow, variables) == ["MISSING_ONE", "MISSING_TWO"]


def test_find_unresolved_tolerates_impl_provided_names(project):
    path = project.assets / "browser" / "flows" / "smoke.yaml"
    path.write_text(
        path.read_text(encoding="utf-8")
        + "  - name: 调用\n    impl: scripts/x.py:go\n  - name: 用结果\n    expect_url: {contains: \"${from_impl}\"}\n",
        encoding="utf-8",
    )
    cfg = load_browser_config(project)
    flow = load_flow(project, "smoke")
    variables = resolve_variables(cfg, flow, "dev", {"order_no": "A1"}, {})
    assert find_unresolved(flow, variables) == []


def test_api_watch_defaults(project):
    cfg = load_browser_config(project)
    assert cfg.api_watch.enabled is True
    assert cfg.api_watch.ignore == ()
    assert cfg.api_watch.grace_ms == 1500


def test_api_watch_custom_settings(project):
    path = project.assets / "browser" / "browser.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "  headless: true\n",
            "  headless: true\n  api_watch:\n    enabled: false\n    ignore: [/api/heartbeat]\n"
            "    success_codes: [1, \"OK\"]\n    grace_ms: 500\n",
        ),
        encoding="utf-8",
    )
    cfg = load_browser_config(project)
    assert cfg.api_watch.enabled is False
    assert cfg.api_watch.ignore == ("/api/heartbeat",)
    assert cfg.api_watch.success_codes == ("1", "ok")
    assert cfg.api_watch.grace_ms == 500


def test_api_watch_unknown_field_raises(project):
    path = project.assets / "browser" / "browser.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "  headless: true\n", "  headless: true\n  api_watch:\n    nope: 1\n"
        ),
        encoding="utf-8",
    )
    with pytest.raises(BrowserConfigError, match="nope"):
        load_browser_config(project)


def test_api_watch_grace_must_be_non_negative_int(project):
    path = project.assets / "browser" / "browser.yaml"
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "  headless: true\n", "  headless: true\n  api_watch:\n    grace_ms: -1\n"
        ),
        encoding="utf-8",
    )
    with pytest.raises(BrowserConfigError, match="grace_ms"):
        load_browser_config(project)


def test_allow_api_error_accepts_bool_or_url_list(project):
    path = project.assets / "browser" / "flows" / "smoke.yaml"
    path.write_text(
        path.read_text(encoding="utf-8")
        + "  - name: 允许\n    goto: ${BASE_URL}/x\n    allow_api_error: true\n"
        + "  - name: 部分允许\n    goto: ${BASE_URL}/y\n    allow_api_error: [/api/a]\n",
        encoding="utf-8",
    )
    flow = load_flow(project, "smoke")
    assert flow.steps[1]["allow_api_error"] is True
    assert flow.steps[2]["allow_api_error"] == ["/api/a"]


def test_allow_api_error_rejects_other_types(project):
    path = project.assets / "browser" / "flows" / "smoke.yaml"
    path.write_text(
        path.read_text(encoding="utf-8") + "  - name: 非法\n    goto: ${BASE_URL}/x\n    allow_api_error: 1\n",
        encoding="utf-8",
    )
    with pytest.raises(BrowserConfigError, match="allow_api_error"):
        load_flow(project, "smoke")


def test_personal_yaml_supplies_login_username(project):
    (project.local / ".env").write_text(
        "WEB=http://localhost\nAPI=http://localhost/api\nPASS=secret\n",
        encoding="utf-8",
    )
    (project.local / "personal.yaml").write_text(
        "USER: personal-admin\n", encoding="utf-8"
    )
    cfg = load_browser_config(project)
    assert cfg.login.username == "personal-admin"


def test_missing_personal_guides_setup(project):
    (project.local / ".env").unlink()
    personal = project.local / "personal.yaml"
    if personal.exists():
        personal.unlink()
    with pytest.raises(BrowserConfigError, match="project-setup"):
        load_browser_config(project)


def add_step(project, yaml_step: str):
    path = project.assets / "browser" / "flows" / "smoke.yaml"
    path.write_text(path.read_text(encoding="utf-8") + yaml_step, encoding="utf-8")


def test_expect_display_valid_spec_loads(project):
    add_step(project, """  - name: 显示检查
    expect_display:
      locator: {testid: order-detail}
      fields:
        - 委托单号
        - {label: 客户名称, value: "${order_no}"}
      scan: false
      allow_truncate: [备注, {css: ".tag"}]
""")
    flow = load_flow(project, "smoke")
    assert flow.steps[-1]["expect_display"]["locator"] == {"testid": "order-detail"}


def test_expect_display_locator_only_is_valid(project):
    add_step(project, "  - name: 扫描\n    expect_display:\n      locator: {testid: x}\n")
    flow = load_flow(project, "smoke")
    assert "expect_display" in flow.steps[-1]


@pytest.mark.parametrize("body, match", [
    ("fields: [客户名称]", "locator"),
    ("locator: {testid: x}\n      unknown: 1", "unknown"),
    ("locator: {testid: x}\n      fields: ['']", "非空"),
    ("locator: {testid: x}\n      fields: [{value: 1}]", "label"),
    ("locator: {testid: x}\n      scan: false", "fields"),
    ("locator: {testid: x}\n      allow_truncate: [{role: button}]", "allow_truncate"),
    ("locator: {testid: x}\n      scan: 'yes'", "scan"),
    ("locator: {testid: x}\n      fields: null", "fields"),
    ("locator: {testid: x}\n      allow_truncate: null", "allow_truncate"),
])
def test_expect_display_rejects_invalid_spec(project, body, match):
    add_step(project, "  - name: 显示检查\n    expect_display:\n      " + body + "\n")
    with pytest.raises(BrowserConfigError, match=match):
        load_flow(project, "smoke")


def test_expect_layout_valid_spec_loads(project):
    add_step(project, """  - name: 布局检查
    expect_layout:
      locator: {testid: order-detail}
      overlap: true
      overflow: true
      min_gap: 8
      ignore: [".dropdown-menu"]
""")
    flow = load_flow(project, "smoke")
    assert flow.steps[-1]["expect_layout"]["min_gap"] == 8


@pytest.mark.parametrize("body, match", [
    ("overlap: true", "locator"),
    ("locator: {testid: x}\n      unknown: 1", "unknown"),
    ("locator: {testid: x}\n      overlap: 'yes'", "overlap"),
    ("locator: {testid: x}\n      overflow: 1", "overflow"),
    ("locator: {testid: x}\n      min_gap: -1", "min_gap"),
    ("locator: {testid: x}\n      min_gap: true", "min_gap"),
    ("locator: {testid: x}\n      min_gap: 1.5", "min_gap"),
    ("locator: {testid: x}\n      ignore: '.menu'", "ignore"),
    ("locator: {testid: x}\n      ignore: ['']", "ignore"),
    ("locator: {testid: x}\n      overlap: false\n      overflow: false", "至少需要"),
])
def test_expect_layout_rejects_invalid_spec(project, body, match):
    add_step(project, "  - name: 布局检查\n    expect_layout:\n      " + body + "\n")
    with pytest.raises(BrowserConfigError, match=match):
        load_flow(project, "smoke")


def test_shot_step_valid_spec_loads(project):
    add_step(project, """  - name: 结果截图
    shot:
      title: 订单已提交
      desc: 出库单 ${order_no} 进入待发货
      name: 核单结果
      highlight:
        - {locator: {testid: order-detail}, label: 当前页签, desc: 待发货}
        - {locator: {role: tab, name: 待发货}, label: 页签}
""")
    flow = load_flow(project, "smoke")
    shot = flow.steps[-1]["shot"]
    assert shot["title"] == "订单已提交"
    assert shot["highlight"][0]["label"] == "当前页签"
    assert shot["highlight"][0]["locator"] == {"testid": "order-detail"}


@pytest.mark.parametrize("body, match", [
    ("desc: 说明", "title"),
    ("title: '  '", "title"),
    ("title: 结果\n      unknown: 1", "unknown"),
    ("title: 结果\n      name: ' '", "name"),
    ("title: 结果\n      highlight: {locator: {testid: x}, label: x}", "highlight"),
    ("title: 结果\n      highlight: [{label: 标签}]", "locator"),
    ("title: 结果\n      highlight: [{locator: {bogus: x}, label: 标签}]", "locator"),
    ("title: 结果\n      highlight: [{locator: {testid: x}}]", "label"),
    ("title: 结果\n      highlight: [{locator: {testid: x}, label: 标签, desc: 1}]", "desc"),
])
def test_shot_step_rejects_invalid_spec(project, body, match):
    add_step(project, "  - name: 结果截图\n    shot:\n      " + body + "\n")
    with pytest.raises(BrowserConfigError, match=match):
        load_flow(project, "smoke")


def test_shot_step_rejects_wait_response(project):
    add_step(project, "  - name: 结果截图\n    shot: {title: 结果}\n    wait_response: /api/x\n")
    with pytest.raises(BrowserConfigError, match="wait_response"):
        load_flow(project, "smoke")


def test_login_steps_reject_shot(project):
    path = project.assets / "browser" / "browser.yaml"
    text = path.read_text(encoding="utf-8").replace(
        "  steps:\n",
        "  steps:\n    - shot: {title: 登录截图}\n",
    )
    path.write_text(text, encoding="utf-8")
    with pytest.raises(BrowserConfigError, match="login.steps\\[1\\].*shot"):
        load_browser_config(project)
