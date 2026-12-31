import pytest

from pathlib import Path

from runtime.browser.config import BrowserConfig, EnvConfig, FlowDef, LoginConfig, VarDef
from runtime.browser.flow import FlowRunError, ensure_login, run_flow


class TargetClosedError(Exception):
    """与 Playwright 同名的替身：_wait_until 按类名识别。"""


def test_wait_until_stops_immediately_when_browser_is_closed():
    import time

    from runtime.browser.flow import _wait_until

    def predicate():
        raise TargetClosedError("Target page, context or browser has been closed")

    started = time.monotonic()
    with pytest.raises(TargetClosedError):
        _wait_until(predicate, timeout_ms=10000)
    assert time.monotonic() - started < 1


def test_wait_stable_does_not_wait_for_missing_element(page):
    import time

    from runtime.browser.flow import _wait_stable

    page.set_default_timeout(2000)
    started = time.monotonic()
    _wait_stable(page.locator("#missing-element"), 3000)
    assert time.monotonic() - started < 1


def test_wait_until_still_retries_ordinary_errors():
    from runtime.browser.flow import _wait_until

    calls = []

    def predicate():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("元素还没出现")
        return True

    assert _wait_until(predicate, timeout_ms=2000) is True
    assert len(calls) == 3


def make_flow(*steps):
    return FlowDef(
        name="test",
        description="",
        env="dev",
        vars={"order_no": VarDef(True, None, "")},
        steps=list(steps),
        path=Path("test.yaml"),
    )


def run(page, project, flow, variables=None, timeout_ms=1000):
    return run_flow(
        page, flow, "dev", {"order_no": "WO001", **(variables or {})},
        project, timeout_ms=timeout_ms,
    )


def test_run_flow_skips_completed_steps_for_resume(page, fixture_url, project):
    page.goto(fixture_url + "/index.html")
    flow = make_flow(
        {"name": "不该执行", "click": {"css": "#missing-element"}, "timeout": 500},
        {"name": "检查行数", "expect_count": {"locator": {"css": "table tbody tr"}, "eq": 2}},
        {"name": "检查按钮", "expect_visible": {"testid": "save"}},
    )
    checkpoints = []
    result = run_flow(
        page, flow, "dev", {}, project, timeout_ms=2000,
        skip_steps=1,
        checkpoint=lambda index, produced: checkpoints.append((index, dict(produced))),
    )
    assert result.result == "pass"
    assert [step.status for step in result.steps] == ["skipped", "pass", "pass"]
    assert [index for index, _ in checkpoints] == [2, 3]


def test_run_flow_checkpoint_collects_vars_and_keeps_carried(page, fixture_url, project):
    (project.assets / "scripts" / "impl_mod.py").write_text(
        "def produce(ctx):\n    return {'plan_no': 'P1'}\n", encoding="utf-8"
    )
    page.goto(fixture_url + "/index.html")
    flow = make_flow(
        {"name": "产出", "impl": "scripts/impl_mod.py:produce", "expect_visible": {"testid": "save"}},
    )
    checkpoints = []
    result = run_flow(
        page, flow, "dev", {}, project, timeout_ms=2000,
        carried={"out_no": "WO1"},
        checkpoint=lambda index, produced: checkpoints.append((index, dict(produced))),
    )
    assert result.result == "pass"
    assert checkpoints == [(1, {"out_no": "WO1", "plan_no": "P1"})]


def test_click_fill_wait_and_expect(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "保存", "click": {"testid": "save"}, "wait_response": "/api/save",
         "expect_visible": {"css": ".el-message"}},
        {"name": "填手机号", "fill": {"placeholder": "手机号"}, "value": "13800000000"},
        {"name": "断言", "expect_text": {"locator": {"css": ".el-message"}, "contains": "保存成功"}},
    )
    result = run(page, project, flow)
    assert result.result == "pass"
    assert [step.status for step in result.steps] == ["pass", "pass", "pass", "pass"]


def test_wait_response_on_tab_click(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "切页签", "click": {"role": "tab", "name": "待发货"},
         "wait_response": "/api/list"},
        {"name": "检查", "expect_text": {"locator": {"css": "#log"}, "contains": "list-loaded"}},
    )
    assert run(page, project, flow).result == "pass"


def test_expect_url_hidden_and_count(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "地址", "expect_url": {"path": "/index.html"}},
        {"name": "隐藏", "expect_hidden": {"css": ".el-message"}},
        {"name": "计数", "expect_count": {"locator": {"css": "table tbody tr"}, "eq": 2}},
    )
    assert run(page, project, flow).result == "pass"


def test_use_row_scopes_actions(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "定位行", "use_row": {"text": "${order_no}", "checkbox": "input.standard-checkbox"},
         "as": "row", "wait_visible": True},
        {"name": "点更多", "click": {"in": "row", "role": "button", "name": "更多"}},
        {"name": "检查", "expect_text": {"locator": {"css": "#log"}, "contains": "WO001-更多"}},
    )
    assert run(page, project, flow).result == "pass"


def test_impl_merges_vars(page, fixture_url, project):
    (project.assets / "scripts" / "hook.py").write_text(
        "def go(ctx):\n"
        "    ctx.page.evaluate(\"document.querySelector('#log').textContent = 'impl-ok'\")\n"
        "    return {'impl_value': '42'}\n"
        "def check(ctx):\n"
        "    assert ctx.vars['impl_value'] == '42'\n",
        encoding="utf-8",
    )
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "调用", "impl": "scripts/hook.py:go"},
        {"name": "检查", "impl": "scripts/hook.py:check"},
        {"name": "看结果", "expect_text": {"locator": {"css": "#log"}, "contains": "impl-ok"}},
    )
    assert run(page, project, flow).result == "pass"


def test_impl_ctx_exposes_split_project_paths(page, fixture_url, project):
    (project.assets / "scripts" / "ctx_check.py").write_text(
        "from pathlib import Path\n"
        "def go(ctx):\n"
        f"    assert Path(ctx.project_dir) == Path({str(project.assets)!r})\n"
        f"    assert Path(ctx.assets_dir) == Path({str(project.assets)!r})\n"
        f"    assert Path(ctx.local_dir) == Path({str(project.local)!r})\n"
        f"    assert Path(ctx.workspace_dir) == Path({str(project.workspace)!r})\n"
        f"    assert Path(ctx.data_home) == Path({str(project.local)!r})\n",
        encoding="utf-8",
    )
    flow = make_flow({"name": "检查路径", "impl": "scripts/ctx_check.py:go"})
    assert run(page, project, flow).result == "pass"


class _Pacer:
    def __init__(self):
        self.labels = []
        self.highlights = []
        self.beats = 0

    def pace(self, label):
        self.labels.append(label)

    def beat(self):
        self.beats += 1

    def highlight(self, locator, verb):
        self.highlights.append(verb)


def test_flow_reports_each_step_to_pacer(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "断言", "expect_url": {"path": "/index.html"}},
    )
    pacer = _Pacer()

    result = run_flow(
        page,
        flow,
        "dev",
        {"order_no": "WO001"},
        project,
        timeout_ms=1000,
        pacer=pacer,
    )

    assert result.result == "pass"
    assert pacer.labels == ["步骤 1/2：打开", "步骤 2/2：断言"]


def test_pacer_highlights_each_locator_action(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "保存", "click": {"testid": "save"}, "wait_response": "/api/save"},
        {"name": "填手机号", "fill": {"placeholder": "手机号"}, "value": "13800000000"},
    )
    pacer = _Pacer()

    result = run_flow(
        page,
        flow,
        "dev",
        {"order_no": "WO001"},
        project,
        timeout_ms=1000,
        pacer=pacer,
    )

    assert result.result == "pass", result.failure
    assert pacer.highlights == ["点击", "输入"]


def test_yaml_click_works_when_watch_bar_covers_target(page, project):
    from runtime.browser.watch import WatchController

    page.set_content(
        '<button data-testid="covered" style="position:fixed;left:420px;top:240px;width:140px;height:40px">目标</button>'
    )
    page.evaluate(
        "() => { window.clicks = 0;"
        "document.querySelector('[data-testid=covered]').addEventListener('click', () => { window.clicks++; }); }"
    )
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()
    host = page.locator("#__data-tools-watch")
    start = host.bounding_box()
    page.mouse.move(start["x"] + 40, start["y"] + 12)
    page.mouse.down()
    page.mouse.move(420, 230, steps=5)
    page.mouse.up()
    bar = host.bounding_box()
    target = page.locator('[data-testid="covered"]').bounding_box()
    assert bar["x"] < target["x"] + target["width"]
    assert target["x"] < bar["x"] + bar["width"]

    flow = make_flow({"name": "点击被遮挡的目标", "click": {"testid": "covered"}})
    result = run_flow(
        page,
        flow,
        "dev",
        {"order_no": "WO001"},
        project,
        timeout_ms=2000,
        pacer=controller,
    )

    assert result.result == "pass", result.failure
    assert page.evaluate("() => window.clicks") == 1


def test_impl_step_actions_use_watch_helpers(page, fixture_url, project):
    (project.assets / "scripts" / "hook.py").write_text(
        "def go(ctx):\n"
        "    ctx.watch.click(ctx.page.locator('[data-testid=save]'))\n",
        encoding="utf-8",
    )
    page.goto(fixture_url + "/index.html")
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "加工", "impl": "scripts/hook.py:go"},
    )
    pacer = _Pacer()

    result = run_flow(
        page, flow, "dev", {"order_no": "WO001"}, project,
        timeout_ms=2000, pacer=pacer,
    )

    assert result.result == "pass", result.failure
    assert pacer.highlights == ["点击"]
    assert pacer.beats == 1


def test_impl_step_raw_page_actions_are_paced_in_watch_mode(page, fixture_url, project):
    (project.assets / "scripts" / "hook.py").write_text(
        "def go(ctx):\n"
        "    page = ctx.page\n"
        "    page.locator('[data-row=\"WO001\"]').filter(has_text='日志').click()\n"
        "    page.fill('input[placeholder=\"手机号\"]', '13800000000')\n"
        "    page.click('button[data-row=\"WO002\"]:has-text(\"日志\")')\n",
        encoding="utf-8",
    )
    page.goto(fixture_url + "/index.html")
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "加工", "impl": "scripts/hook.py:go"},
    )
    pacer = _Pacer()

    result = run_flow(
        page, flow, "dev", {"order_no": "WO001"}, project,
        timeout_ms=2000, pacer=pacer,
    )

    assert result.result == "pass", result.failure
    assert pacer.beats == 3
    assert pacer.highlights == ["点击", "输入", "点击"]
    assert page.locator("#log").inner_text() == "WO002-日志"


def test_impl_step_watch_helper_and_raw_action_do_not_double_pace(page, fixture_url, project):
    (project.assets / "scripts" / "hook.py").write_text(
        "def go(ctx):\n"
        "    ctx.watch.click(ctx.page.get_by_role('button', name='更多').first)\n"
        "    ctx.page.get_by_role('button', name='日志').first.click()\n",
        encoding="utf-8",
    )
    page.goto(fixture_url + "/index.html")
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "加工", "impl": "scripts/hook.py:go"},
    )
    pacer = _Pacer()

    result = run_flow(
        page, flow, "dev", {"order_no": "WO001"}, project,
        timeout_ms=2000, pacer=pacer,
    )

    assert result.result == "pass", result.failure
    assert pacer.beats == 2
    assert pacer.highlights == ["点击", "点击"]


def test_impl_step_raw_page_actions_work_without_pacer(page, fixture_url, project):
    (project.assets / "scripts" / "hook.py").write_text(
        "def go(ctx):\n"
        "    ctx.page.get_by_role('button', name='日志').first.click()\n",
        encoding="utf-8",
    )
    page.goto(fixture_url + "/index.html")
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "加工", "impl": "scripts/hook.py:go"},
    )

    assert run(page, project, flow).result == "pass"
    assert page.locator("#log").inner_text() == "WO001-日志"


def test_impl_step_watch_helpers_work_without_pacer(page, fixture_url, project):
    (project.assets / "scripts" / "hook.py").write_text(
        "def go(ctx):\n"
        "    ctx.watch.click(ctx.page.locator('[data-testid=save]'))\n",
        encoding="utf-8",
    )
    page.goto(fixture_url + "/index.html")
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "加工", "impl": "scripts/hook.py:go"},
    )

    assert run(page, project, flow).result == "pass"


def test_use_row_waits_for_layout_to_settle_before_next_click(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/jitter.html"},
        {"name": "定位", "use_row": {"row_css": "#host", "text": "日志"}, "as": "row", "wait_visible": True},
        {"name": "点击", "click": {"in": "row", "role": "button", "name": "日志"}},
        {"name": "断言", "expect_text": {"locator": {"css": "#result"}, "equals": "clicked-after-settle"}},
    )
    result = run(page, project, flow, timeout_ms=3000)
    assert result.result == "pass", result.failure


def test_optional_step_is_skipped(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "不存在", "click": {"testid": "nope"}, "optional": True},
        {"name": "继续", "expect_visible": {"css": "table"}},
    )
    result = run(page, project, flow)
    assert result.result == "pass"
    assert result.steps[1].status == "skipped"


def test_failure_reports_step_and_expected_actual(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "找不到", "expect_text": {"locator": {"css": "#log"}, "contains": "不存在"}},
    )
    result = run(page, project, flow, timeout_ms=300)
    assert result.result == "fail"
    assert result.failure.step_name == "找不到"
    assert "不存在" in result.failure.expected
    assert result.failure.actual is not None


def test_ensure_login_skips_when_already_logged_in(page, fixture_url, project):
    login = LoginConfig(
        url=fixture_url + "/index.html", username=None, password=None,
        steps=[{"click": {"testid": "nope"}}], impl=None,
        success_url_path="/index.html", success_localstorage={},
    )
    assert ensure_login(page, login, variables={}, project=project, timeout_ms=300) is True


def test_ensure_login_runs_steps_then_verifies(page, fixture_url, project):
    page.goto(fixture_url + "/login.html")
    login = LoginConfig(
        url=fixture_url + "/login.html", username=None, password=None,
        steps=[{"click": {"role": "button", "name": "登 录"}}], impl=None,
        success_url_path="/index.html", success_localstorage={"Admin-Token": r"token-\d+"},
    )
    assert ensure_login(page, login, variables={}, project=project, timeout_ms=1000) is True


def test_ensure_login_fails_when_success_missing(page, fixture_url, project):
    login = LoginConfig(
        url=fixture_url + "/login.html", username=None, password=None,
        steps=[{"click": {"role": "button", "name": "登 录"}}], impl=None,
        success_url_path="/never", success_localstorage={},
    )
    with pytest.raises(FlowRunError, match="登录"):
        ensure_login(page, login, variables={}, project=project, timeout_ms=300)


def test_login_impl_actions_use_watch_helpers(page, fixture_url, project):
    (project.assets / "scripts" / "hook.py").write_text(
        "def login(ctx):\n"
        "    ctx.watch.click(ctx.page.get_by_role('button', name='登 录'))\n"
        "    ctx.page.evaluate(\"localStorage.setItem('Admin-Token', 'token-1')\")\n",
        encoding="utf-8",
    )
    page.goto(fixture_url + "/login.html")
    login = LoginConfig(
        url=fixture_url + "/login.html", username=None, password=None,
        steps=[], impl="scripts/hook.py:login",
        success_url_path="/index.html", success_localstorage={"Admin-Token": r"token-\d+"},
    )
    pacer = _Pacer()

    assert ensure_login(
        page, login, variables={}, project=project, timeout_ms=1000, pacer=pacer
    ) is True
    assert pacer.highlights == ["点击"]
    assert pacer.beats == 1


def test_login_impl_raw_actions_are_paced_in_watch_mode(page, fixture_url, project):
    (project.assets / "scripts" / "hook.py").write_text(
        "def login(ctx):\n"
        "    ctx.page.get_by_role('button', name='登 录').click()\n"
        "    ctx.page.evaluate(\"localStorage.setItem('Admin-Token', 'token-1')\")\n",
        encoding="utf-8",
    )
    page.goto(fixture_url + "/login.html")
    login = LoginConfig(
        url=fixture_url + "/login.html", username=None, password=None,
        steps=[], impl="scripts/hook.py:login",
        success_url_path="/index.html", success_localstorage={"Admin-Token": r"token-\d+"},
    )
    pacer = _Pacer()

    assert ensure_login(
        page, login, variables={}, project=project, timeout_ms=1000, pacer=pacer
    ) is True
    assert pacer.highlights == ["点击"]
    assert pacer.beats == 1


def display_flow(fixture_url, case, fields=None, *, timeout=800, **display):
    spec = {"locator": {"testid": case}, **display}
    if fields is not None:
        spec["fields"] = fields
    return make_flow(
        {"name": "打开", "goto": fixture_url + "/display.html"},
        {"name": "显示检查", "expect_display": spec, "timeout": timeout},
    )


def test_expect_display_passes_when_fields_present(page, fixture_url, project):
    flow = display_flow(fixture_url, "ok", ["委托单号", {"label": "客户名称", "value": "上海某某公司"}])
    assert run(page, project, flow).result == "pass"


def test_expect_display_reports_missing_field(page, fixture_url, project):
    result = run(page, project, display_flow(fixture_url, "missing", ["客户名称"]))
    assert result.result == "fail"
    problems = result.failure.detail["display_problems"]
    assert [p["kind"] for p in problems] == ["missing_field"]
    assert problems[0]["field"] == "客户名称"
    assert "缺少字段 客户名称" in result.failure.message


def test_expect_display_reports_empty_value(page, fixture_url, project):
    result = run(page, project, display_flow(fixture_url, "empty", [{"label": "客户名称", "value": "上海某某公司"}]))
    assert result.result == "fail"
    assert result.failure.detail["display_problems"][0]["kind"] == "empty_value"


def test_expect_display_reports_hidden_value(page, fixture_url, project):
    result = run(page, project, display_flow(fixture_url, "hidden-value", [{"label": "客户名称", "value": "上海某某公司"}]))
    problem = result.failure.detail["display_problems"][0]
    assert problem["kind"] == "empty_value" and "不可见" in problem["reason"]


def test_expect_display_reports_truncated_declared_value(page, fixture_url, project):
    flow = display_flow(fixture_url, "ellipsis",
                        [{"label": "收货地址", "value": "上海市浦东新区某某路100号"}], scan=False)
    problem = run(page, project, flow).failure.detail["display_problems"][0]
    assert problem["kind"] == "truncated" and problem["field"] == "收货地址"


def test_expect_display_scan_finds_unlisted_truncation(page, fixture_url, project):
    result = run(page, project, display_flow(fixture_url, "ellipsis", scan=True))
    problem = result.failure.detail["display_problems"][0]
    assert problem["kind"] == "truncated" and problem["field"] is None


def test_expect_display_reports_ancestor_clip(page, fixture_url, project):
    result = run(page, project, display_flow(fixture_url, "ancestor", scan=True))
    assert any("祖先" in p["reason"] for p in result.failure.detail["display_problems"])


def test_expect_display_reports_line_clamp(page, fixture_url, project):
    result = run(page, project, display_flow(fixture_url, "clamp", scan=True))
    assert "line-clamp" in result.failure.detail["display_problems"][0]["reason"]


def test_expect_display_allow_truncate_passes(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/display.html"},
        {"name": "文字放行", "expect_display": {
            "locator": {"testid": "allow-text"}, "allow_truncate": ["备注"]}, "timeout": 800},
        {"name": "选择器放行", "expect_display": {
            "locator": {"testid": "allow"}, "allow_truncate": [{"css": ".tag"}]}, "timeout": 800},
    )
    assert run(page, project, flow).result == "pass"


def test_expect_display_scan_false_ignores_truncation(page, fixture_url, project):
    assert run(page, project, display_flow(fixture_url, "ellipsis", scan=False)).result == "pass"


def test_expect_display_does_not_flag_scrollable_overflow(page, fixture_url, project):
    flow = display_flow(fixture_url, "scroll", ["货物清单"], scan=True)
    assert run(page, project, flow).result == "pass"


def test_expect_display_waits_for_late_container(page, fixture_url, project):
    flow = display_flow(fixture_url, "late", ["委托单号"], timeout=1500)
    assert run(page, project, flow).result == "pass"


def test_expect_display_aggregates_problems(page, fixture_url, project):
    result = run(page, project, display_flow(fixture_url, "mixed", ["客户名称"]))
    kinds = {p["kind"] for p in result.failure.detail["display_problems"]}
    assert kinds == {"missing_field", "truncated"}
    assert "缺少字段 客户名称" in result.failure.message and "裁切" in result.failure.message


def test_expect_display_ignores_text_outside_container(page, fixture_url, project):
    result = run(page, project, display_flow(fixture_url, "outside", ["客户名称"]))
    assert result.failure.detail["display_problems"][0]["kind"] == "missing_field"


def test_expect_display_caps_problem_count_and_text(page, fixture_url, project):
    result = run(page, project, display_flow(fixture_url, "many", scan=True, timeout=1500))
    problems = result.failure.detail["display_problems"]
    assert len(problems) == 50
    assert all(len(p["text"] or "") <= 80 for p in problems)
    assert "50" in result.failure.message


def layout_flow(fixture_url, case, *, timeout=800, **layout):
    spec = {"locator": {"testid": case}, **layout}
    return make_flow(
        {"name": "打开", "goto": fixture_url + "/layout.html"},
        {"name": "布局检查", "expect_layout": spec, "timeout": timeout},
    )


def test_expect_layout_passes_when_controls_are_clean(page, fixture_url, project):
    assert run(page, project, layout_flow(fixture_url, "ok")).result == "pass"


def test_expect_layout_reports_overlapping_controls(page, fixture_url, project):
    result = run(page, project, layout_flow(fixture_url, "overlap"))
    assert result.result == "fail"
    problems = result.failure.detail["layout_problems"]
    assert [p["kind"] for p in problems] == ["overlap"]
    assert problems[0]["first"]["testid"] in {"ov-a", "ov-b"}
    assert problems[0]["second"]["testid"] in {"ov-a", "ov-b"}
    assert "控件重叠" in problems[0]["reason"]
    assert "1 处控件重叠" in result.failure.message


def test_expect_layout_reports_input_and_select_overlap(page, fixture_url, project):
    result = run(page, project, layout_flow(fixture_url, "input-overlap"))
    problem = result.failure.detail["layout_problems"][0]
    assert problem["kind"] == "overlap"
    assert {problem["first"]["testid"], problem["second"]["testid"]} == {"in-a", "in-b"}


def test_expect_layout_reports_overflow(page, fixture_url, project):
    result = run(page, project, layout_flow(fixture_url, "overflow"))
    problem = result.failure.detail["layout_problems"][0]
    assert problem["kind"] == "overflow"
    assert problem["element"]["testid"] == "wide"
    assert "超出容器" in problem["reason"]
    assert "右侧" in problem["reason"]


def test_expect_layout_reports_text_overflow(page, fixture_url, project):
    result = run(page, project, layout_flow(fixture_url, "text-overflow"))
    problem = result.failure.detail["layout_problems"][0]
    assert problem["kind"] == "overflow"
    assert problem["element"]["testid"] == "long-text"


def test_expect_layout_checks_min_gap_when_configured(page, fixture_url, project):
    assert run(page, project, layout_flow(fixture_url, "gap")).result == "pass"
    result = run(page, project, layout_flow(fixture_url, "gap", min_gap=8))
    problem = result.failure.detail["layout_problems"][0]
    assert problem["kind"] == "gap"
    assert problem["gap"] == 2 and problem["min_gap"] == 8
    assert "水平间距 2px" in problem["reason"]
    assert "小于 8px" in result.failure.message


def test_expect_layout_checks_vertical_min_gap(page, fixture_url, project):
    result = run(page, project, layout_flow(fixture_url, "v-gap", min_gap=8))
    problem = result.failure.detail["layout_problems"][0]
    assert problem["kind"] == "gap"
    assert "垂直间距 3px" in problem["reason"]


def test_expect_layout_can_disable_overlap_or_ignore_selectors(page, fixture_url, project):
    assert run(page, project, layout_flow(fixture_url, "overlap", overlap=False)).result == "pass"
    assert run(page, project, layout_flow(fixture_url, "overflow", overflow=False)).result == "pass"
    assert run(page, project, layout_flow(fixture_url, "ignored", ignore=[".allow-overlap"])).result == "pass"
    assert run(page, project, layout_flow(fixture_url, "ok", ignore=["[[["])).result == "pass"


def test_expect_layout_ignore_does_not_match_container_or_ancestor(page, fixture_url, project):
    container = run(page, project, layout_flow(
        fixture_url, "ignored-container", ignore=[".ignored-container"], timeout=300))
    assert container.result == "fail"
    assert container.failure.detail["layout_problems"][0]["kind"] == "overlap"
    ancestor = run(page, project, layout_flow(
        fixture_url, "ignored-container", ignore=[".ignored-ancestor"], timeout=300))
    assert ancestor.result == "pass"


def test_expect_layout_tolerates_subpixel_overlap(page, fixture_url, project):
    result = run(page, project, layout_flow(fixture_url, "tiny-overlap", min_gap=8, timeout=300))
    assert result.result == "pass"


def test_expect_layout_ignores_hidden_nested_and_scrollable_content(page, fixture_url, project):
    for case in ("hidden", "hidden-ancestor", "nested", "scroll", "inner-scroll"):
        assert run(page, project, layout_flow(fixture_url, case)).result == "pass", case


def test_expect_layout_waits_for_late_container(page, fixture_url, project):
    flow = layout_flow(fixture_url, "late", timeout=1500)
    assert run(page, project, flow).result == "pass"


def test_expect_layout_reports_missing_container(page, fixture_url, project):
    result = run(page, project, layout_flow(fixture_url, "missing", timeout=300))
    assert result.result == "fail"
    problem = result.failure.detail["layout_problems"][0]
    assert problem["kind"] == "missing_container"
    assert "容器未出现或不可见" in result.failure.message


def test_expect_layout_reports_empty_fixed_container(page, fixture_url, project):
    result = run(page, project, layout_flow(fixture_url, "empty-fixed", timeout=300))
    assert result.result == "fail"
    problem = result.failure.detail["layout_problems"][0]
    assert problem["kind"] == "empty_container"
    assert "没有可检查的控件或文本" in result.failure.message


def test_expect_layout_reports_evaluation_error(monkeypatch):
    from runtime.browser.flow import StepAssertion
    from runtime.browser.layout import check_layout

    class BrokenLocator:
        def is_visible(self):
            return True

        def evaluate(self, script, args):
            raise RuntimeError("boom")

    monkeypatch.setattr("runtime.browser.layout.find", lambda *args, **kwargs: BrokenLocator())
    with pytest.raises(StepAssertion) as excinfo:
        check_layout(None, {"locator": {"testid": "x"}}, {}, 30)
    problem = excinfo.value.detail["layout_problems"][0]
    assert problem["kind"] == "missing_container"
    assert "评估异常" in problem["reason"] and "boom" in problem["reason"]


def test_expect_layout_caps_problem_count(page, fixture_url, project):
    result = run(page, project, layout_flow(fixture_url, "many", timeout=1500))
    problems = result.failure.detail["layout_problems"]
    assert len(problems) == 50
    assert result.failure.detail["scan_limited"] is True
    assert all(len((p.get("first") or p.get("element") or {}).get("text") or "") <= 60 for p in problems)
    assert "50" in result.failure.message and "扫描已达上限" in result.failure.message


def test_expect_layout_marks_scan_limited_when_controls_are_capped(page, fixture_url, project):
    result = run(page, project, layout_flow(fixture_url, "control-limit", timeout=1500))
    assert result.result == "fail"
    assert result.failure.detail["scan_limited"] is True
    assert "扫描已达上限" in result.failure.message


def test_expect_display_declared_value_uses_innermost_match(page, fixture_url, project):
    flow = display_flow(fixture_url, "wrapped",
                        [{"label": "收货地址", "value": "上海市浦东新区某某路100号"}], scan=False)
    problem = run(page, project, flow).failure.detail["display_problems"][0]
    assert problem["kind"] == "truncated" and problem["field"] == "收货地址"


def test_expect_display_allow_truncate_covers_declared_fields(page, fixture_url, project):
    flow = display_flow(fixture_url, "ellipsis",
                        [{"label": "收货地址", "value": "上海市浦东新区某某路100号"}],
                        scan=False, allow_truncate=["收货地址"])
    assert run(page, project, flow).result == "pass"


def test_expect_display_caps_expected_value_text(page, fixture_url, project):
    value = "长" * 120
    result = run(page, project, display_flow(fixture_url, "long-value",
                                              [{"label": "客户名称", "value": value}]))
    problem = result.failure.detail["display_problems"][0]
    assert problem["kind"] == "empty_value" and len(problem["text"]) == 80


def test_expect_display_dedupes_same_element_truncation(page, fixture_url, project):
    flow = display_flow(fixture_url, "same-element",
                        [{"label": "客户名称", "value": "上海某某公司很长很长的地址内容"}], scan=True)
    problems = run(page, project, flow).failure.detail["display_problems"]
    assert len(problems) == 1 and problems[0]["kind"] == "truncated"


def test_expect_display_normalizes_whitespace_in_fields(page, fixture_url, project):
    flow = display_flow(fixture_url, "spaced",
                        [" 客户名称 ", {"label": "客户名称", "value": "上海\n某某公司"}])
    assert run(page, project, flow).result == "pass"


def test_expect_display_ignores_whitespace_only_value(page, fixture_url, project):
    flow = display_flow(fixture_url, "ok", [{"label": "客户名称", "value": "   "}])
    assert run(page, project, flow).result == "pass"


def test_expect_display_ignores_clipping_outside_container(page, fixture_url, project):
    flow = display_flow(fixture_url, "inner-text-body", ["这是一段容器自身的文字内容"], scan=False)
    assert run(page, project, flow).result == "pass"


def test_expect_display_skips_svg_text(page, fixture_url, project):
    flow = display_flow(fixture_url, "svg-case", scan=True)
    assert run(page, project, flow).result == "pass"


def test_expect_display_scan_limited_only_when_scanning(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/display-huge.html"},
        {"name": "显示检查", "expect_display": {
            "locator": {"testid": "huge"}, "fields": ["不存在的字段"], "scan": False}, "timeout": 300},
    )
    result = run(page, project, flow)
    assert result.result == "fail"
    assert "扫描已达上限" not in result.failure.message


def test_shot_step_captures_annotated_screenshot(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "记录结果", "shot": {
            "title": "首页加载完成",
            "desc": "已显示订单行",
            "highlight": [
                {"locator": {"testid": "save"}, "label": "保存按钮", "desc": "可点击"},
                {"locator": {"css": "table tbody tr", "last": True}, "label": "订单行"},
            ],
        }},
    )
    result = run(page, project, flow)

    assert result.result == "pass", result.failure
    keys = [shot for shot in result.screenshots if shot["kind"] == "key"]
    finals = [shot for shot in result.screenshots if shot["kind"] == "final"]
    assert len(keys) == 1 and len(finals) == 1
    assert keys[0]["title"] == "首页加载完成"
    path = Path(keys[0]["path"])
    assert path.exists()
    assert path.parent.name.startswith("test-")
    assert path.parent.parent.name == "flows"
    assert path.name.startswith("01-")
    assert path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert page.locator("#__lk-evidence-overlay").count() == 0


def test_shot_step_asserts_before_capturing(page, fixture_url, project):
    failing = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "截图并断言", "shot": {"title": "保存成功"},
         "expect_text": {"locator": {"css": "#log"}, "contains": "不会出现"}},
    )
    result = run(page, project, failing, timeout_ms=200)
    assert result.result == "fail"
    assert result.screenshots == []

    passing = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "截图并断言", "shot": {"title": "首页就绪"},
         "expect_visible": {"testid": "save"}},
    )
    result = run(page, project, passing)
    assert result.result == "pass", result.failure
    assert [shot["kind"] for shot in result.screenshots] == ["key", "final"]


def test_shot_step_uses_custom_name_and_variables(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "记录结果", "shot": {
            "title": "订单 ${order_no} 已加载",
            "name": "核单结果",
        }},
    )
    result = run(page, project, flow)

    assert result.result == "pass", result.failure
    shot = result.screenshots[0]
    assert shot["title"] == "订单 WO001 已加载"
    assert Path(shot["path"]).name == "01-核单结果.png"


def test_shot_step_missing_highlight_fails_step(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "记录结果", "shot": {
            "title": "首页",
            "highlight": [{"locator": {"testid": "nope"}, "label": "不存在的按钮"}],
        }},
    )
    result = run(page, project, flow)

    assert result.result == "fail"
    assert "不存在的按钮" in result.failure.message
    assert result.screenshots == []


def test_shot_step_rejects_highlight_outside_viewport(page, fixture_url, project):
    page.goto(fixture_url + "/index.html")
    page.evaluate(
        "() => { const b = document.createElement('button'); b.dataset.testid = 'far';"
        " b.textContent = '远处按钮';"
        " b.style.cssText = 'position:absolute;top:2000px;left:10px';"
        " document.body.appendChild(b); }"
    )
    flow = make_flow(
        {"name": "记录结果", "shot": {
            "title": "远目标",
            "highlight": [{"locator": {"testid": "far"}, "label": "远处按钮"}],
        }},
    )
    result = run(page, project, flow)

    assert result.result == "fail"
    assert "不在视野内" in result.failure.message and "远处按钮" in result.failure.message
    assert result.screenshots == []


def test_shot_step_rejects_hidden_highlight(page, fixture_url, project):
    page.goto(fixture_url + "/index.html")
    page.evaluate(
        "() => { const b = document.createElement('button'); b.dataset.testid = 'hidden-one';"
        " b.textContent = '隐藏按钮'; b.style.display = 'none'; document.body.appendChild(b); }"
    )
    flow = make_flow(
        {"name": "记录结果", "shot": {
            "title": "隐藏目标",
            "highlight": [{"locator": {"testid": "hidden-one"}, "label": "隐藏按钮"}],
        }},
    )
    result = run(page, project, flow)

    assert result.result == "fail"
    assert "不可见" in result.failure.message and "隐藏按钮" in result.failure.message
    assert result.screenshots == []


def test_shot_step_rejects_highlight_under_footer(page, fixture_url, project):
    page.goto(fixture_url + "/index.html")
    page.evaluate(
        "() => { const b = document.createElement('button'); b.dataset.testid = 'bottom-one';"
        " b.textContent = '底部按钮';"
        " b.style.cssText = 'position:fixed;left:12px;bottom:6px;width:90px;height:22px';"
        " document.body.appendChild(b); }"
    )
    flow = make_flow(
        {"name": "记录结果", "shot": {
            "title": "底部目标",
            "highlight": [{"locator": {"testid": "bottom-one"}, "label": "底部按钮"}],
        }},
    )
    result = run(page, project, flow)

    assert result.result == "fail"
    assert "遮挡" in result.failure.message and "底部按钮" in result.failure.message
    assert result.screenshots == []


def test_impl_evidence_helper_captures_screenshot(page, fixture_url, project):
    (project.assets / "scripts" / "hook.py").write_text(
        "def go(ctx):\n"
        "    path = ctx.evidence(\n"
        "        '结果已保存',\n"
        "        '保存成功提示已出现',\n"
        "        highlights=[\n"
        "            (ctx.page.locator('[data-testid=save]'), '保存按钮', '触发保存'),\n"
        "            ({'role': 'tab', 'name': '待发货'}, '页签'),\n"
        "        ],\n"
        "    )\n"
        "    return {'evidence_path': path}\n"
        "def check(ctx):\n"
        "    assert ctx.vars['evidence_path'].endswith('.png')\n",
        encoding="utf-8",
    )
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "截图", "impl": "scripts/hook.py:go"},
        {"name": "核对", "impl": "scripts/hook.py:check"},
    )
    result = run(page, project, flow, timeout_ms=2000)

    assert result.result == "pass", result.failure
    keys = [shot for shot in result.screenshots if shot["kind"] == "key"]
    assert len(keys) == 1
    assert keys[0]["title"] == "结果已保存"
    assert Path(keys[0]["path"]).exists()
    assert Path(keys[0]["path"]).name == "01-结果已保存.png"


def test_failed_flow_keeps_key_screenshots_without_final(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "记录结果", "shot": {"title": "中间结果"}},
        {"name": "失败断言", "expect_text": {"locator": {"css": "#log"}, "contains": "不会出现"}},
    )
    result = run(page, project, flow, timeout_ms=200)

    assert result.result == "fail"
    assert [shot["kind"] for shot in result.screenshots] == ["key"]
    assert Path(result.screenshots[0]["path"]).exists()


def test_passing_flow_without_shot_steps_gets_final_screenshot(page, fixture_url, project):
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "可见", "expect_visible": {"testid": "save"}},
    )
    result = run(page, project, flow)

    assert result.result == "pass", result.failure
    assert [shot["kind"] for shot in result.screenshots] == ["final"]
    shot = result.screenshots[0]
    assert shot["title"] == "test · 流程通过"
    assert Path(shot["path"]).exists()


def test_disabled_evidence_collector_skips_screenshots(page, fixture_url, project):
    from runtime.browser.evidence import EvidenceCollector

    collector = EvidenceCollector(project.workspace, "test", enabled=False)
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "记录结果", "shot": {"title": "不应出现"}},
    )
    result = run_flow(
        page, flow, "dev", {"order_no": "WO001"}, project,
        timeout_ms=1000, evidence=collector,
    )

    assert result.result == "pass", result.failure
    assert result.screenshots == []
    assert not (project.workspace / "browser" / "evidence").exists()


def test_impl_evidence_helper_accepts_dict_highlights(page, fixture_url, project):
    (project.assets / "scripts" / "hook.py").write_text(
        "def go(ctx):\n"
        "    return {'shot': ctx.evidence(\n"
        "        '字典高亮',\n"
        "        highlights=[{'locator': {'testid': 'save'}, 'label': '保存按钮', 'desc': '可点击'}],\n"
        "    )}\n"
        "def check(ctx):\n"
        "    assert ctx.vars['shot'].endswith('.png')\n",
        encoding="utf-8",
    )
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "截图", "impl": "scripts/hook.py:go"},
        {"name": "核对", "impl": "scripts/hook.py:check"},
    )
    result = run(page, project, flow, timeout_ms=2000)

    assert result.result == "pass", result.failure
    assert [shot["kind"] for shot in result.screenshots] == ["key", "final"]
    assert Path(result.screenshots[0]["path"]).exists()


def test_final_screenshot_failure_does_not_fail_flow(page, fixture_url, project):
    from runtime.browser.evidence import EvidenceCollector

    collector = EvidenceCollector(project.workspace, "test")

    def boom(*_args, **_kwargs):
        raise RuntimeError("截图失败")

    collector.capture = boom
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "可见", "expect_visible": {"testid": "save"}},
    )
    result = run_flow(
        page, flow, "dev", {"order_no": "WO001"}, project,
        timeout_ms=1000, evidence=collector,
    )

    assert result.result == "pass", result.failure
    assert result.screenshots == []


def test_carried_screenshots_are_kept_and_numbering_starts_fresh(page, fixture_url, project):
    from runtime.browser.evidence import EvidenceCollector

    carried = [{"path": "C:/tmp/01-前置.png", "title": "前置结果", "kind": "key"}]
    collector = EvidenceCollector(project.workspace, "test", carried=carried)
    flow = make_flow(
        {"name": "打开", "goto": fixture_url + "/index.html"},
        {"name": "记录结果", "shot": {"title": "本次结果"}},
    )
    result = run_flow(
        page, flow, "dev", {"order_no": "WO001"}, project,
        timeout_ms=1000, evidence=collector,
    )

    assert result.result == "pass", result.failure
    assert [shot["kind"] for shot in result.screenshots] == ["key", "key", "final"]
    assert result.screenshots[0] == carried[0]
    assert Path(result.screenshots[1]["path"]).name == "01-本次结果.png"


def test_login_impl_evidence_is_rejected(page, fixture_url, project):
    from runtime.browser.evidence import EvidenceError

    (project.assets / "scripts" / "hook.py").write_text(
        "def login(ctx):\n    ctx.evidence('登录截图')\n", encoding="utf-8"
    )
    page.goto(fixture_url + "/login.html")
    login = LoginConfig(
        url=fixture_url + "/login.html", username=None, password=None,
        steps=[], impl="scripts/hook.py:login",
        success_url_path="/index.html", success_localstorage={"Admin-Token": r"token-\d+"},
    )
    with pytest.raises(EvidenceError, match="登录阶段不支持截图"):
        ensure_login(page, login, variables={}, project=project, timeout_ms=1000)
