import pytest

from runtime.browser import watch as watch_mod
from runtime.browser.watch import ImplWatch, WatchController


class FakePage:
    def __init__(self):
        self.drains = []
        self.calls = []
        self.closed = False
        self.context = self

    def add_init_script(self, script):
        self.calls.append(("init", script))

    def evaluate(self, script, arg=None):
        self.calls.append((script, arg))
        if script is watch_mod._DRAIN_JS:
            return self.drains.pop(0) if self.drains else []
        return None

    def is_closed(self):
        return self.closed

    def states(self):
        return [arg for script, arg in self.calls if script is watch_mod._SET_JS and arg]


class FakeLocator:
    def __init__(self, box=(10, 20, 100, 30), summary="提交订单"):
        self.box = box
        self.summary = summary
        self.calls = []

    def scroll_into_view_if_needed(self, timeout=None):
        self.calls.append(("scroll", timeout))

    def bounding_box(self):
        if isinstance(self.box, Exception):
            raise self.box
        if self.box is None:
            return None
        x, y, width, height = self.box
        return {"x": x, "y": y, "width": width, "height": height}

    def evaluate(self, script):
        self.calls.append(("evaluate", script))
        if isinstance(self.summary, Exception):
            raise self.summary
        return self.summary


def _api_root(page, selector):
    return page.evaluate(
        f"() => window.__dataToolsWatch.root.querySelector({selector!r}).textContent"
    )


def _click_bar_button(page, act):
    box = page.evaluate(
        f"""() => {{
          const el = window.__dataToolsWatch.root.querySelector('[data-act={act}]');
          const r = el.getBoundingClientRect();
          return {{ x: r.left + r.width / 2, y: r.top + r.height / 2 }};
        }}"""
    )
    page.mouse.click(box["x"], box["y"])


def test_pace_waits_one_action_interval():
    page = FakePage()
    sleeps = []
    controller = WatchController(page, sleep=sleeps.append)

    controller.pace("步骤 1/3：打开")

    assert sleeps == [1.5]
    assert controller.delay_ms == 1500
    assert controller.speed_text == "1.5s"
    assert page.states()[-1] == {
        "label": "步骤 1/3：打开",
        "speed": "1.5s",
        "paused": False,
        "ended": False,
        "speed_index": 3,
        "speeds_ms": [200, 500, 800, 1500, 2500],
    }


def test_long_pace_label_gets_reading_time_that_still_follows_speed():
    page = FakePage()
    sleeps = []
    controller = WatchController(page, sleep=sleeps.append)
    long_label = "列表核对：新建申请状态待审核，数量列按申请/已领/已退还/已消耗/未结清展示"

    controller.pace(long_label)
    default_sleep = sleeps[-1]
    assert default_sleep > 1.5
    assert default_sleep <= watch_mod.READING_MAX_MS / 1000

    page.drains = [["faster"] * 2]
    controller.pace(long_label)
    faster_sleep = sleeps[-1]
    assert faster_sleep < default_sleep

    page.drains = [["slower"] * 4]
    controller.pace(long_label)
    slower_sleep = sleeps[-1]
    assert slower_sleep > faster_sleep
    assert slower_sleep <= watch_mod.READING_MAX_MS / 1000


def test_pace_uses_speed_event_drained_after_refresh():
    page = FakePage()
    sleeps = []
    controller = WatchController(page, sleep=sleeps.append)

    page.drains = [[], ["faster"]]
    controller.pace("步骤 1/1：打开")

    assert controller.speed_index == 2
    assert sleeps == [0.8]


def test_speed_buttons_change_pace_and_clamp():
    page = FakePage()
    sleeps = []
    controller = WatchController(page, sleep=sleeps.append)

    page.drains = [["slower"]]
    controller.pace("慢")
    page.drains = [["slower"] * 4]
    controller.pace("更慢")

    assert controller.speed_index == len(watch_mod.SPEEDS_MS) - 1
    assert controller.delay_ms == 2500

    page.drains = [["faster"] * 5]
    controller.pace("快")

    assert controller.speed_index == 0
    assert sleeps == [2.5, 2.5, 0.2]


def test_pause_waits_until_resume_without_extra_delay():
    page = FakePage()
    sleeps = []
    controller = WatchController(page, sleep=sleeps.append)
    controller.paused = True
    page.drains = [[], ["toggle"]]

    controller.pace("步骤 5/5：填单")

    assert controller.paused is False
    assert 0.8 not in sleeps
    assert sleeps == []
    assert any(state["label"] == "已暂停 · 步骤 5/5：填单" for state in page.states())


def test_pause_releases_when_page_is_closed():
    page = FakePage()
    page.closed = True
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.paused = True

    controller.pace("步骤 3/5：审核")

    assert controller.paused is True


def test_beat_waits_one_interval_without_changing_label():
    page = FakePage()
    sleeps = []
    controller = WatchController(page, sleep=sleeps.append)
    controller.label = "步骤 1/1：加工"

    controller.beat()

    assert sleeps == [1.5]
    assert controller.label == "步骤 1/1：加工"


def test_pause_and_resume_events_are_idempotent():
    page = FakePage()
    controller = WatchController(page, sleep=lambda seconds: None)

    controller._apply(["pause", "pause"])
    assert controller.paused is True
    controller._apply(["resume", "resume"])
    assert controller.paused is False
    controller._apply(["toggle"])
    assert controller.paused is True


def test_bounded_wait_timeout_does_not_block_or_count_as_failure():
    class BoundedTimeoutPage(FakePage):
        def __init__(self):
            super().__init__()
            self.wait_calls = []

        def wait_for_function(self, script, arg=None, timeout=None, polling=None):
            self.wait_calls.append((script, arg, timeout, polling))
            raise TimeoutError("Timeout exceeded")

    page = BoundedTimeoutPage()
    sleeps = []
    controller = WatchController(page, sleep=sleeps.append)

    controller.pace("步骤 1/1：等待")

    assert sleeps == [1.5]
    assert controller._drain_failures == 0
    assert page.wait_calls


def test_beat_waits_until_resume():
    page = FakePage()
    sleeps = []
    controller = WatchController(page, sleep=sleeps.append)
    controller.paused = True
    page.drains = [[], ["toggle"]]

    controller.beat()

    assert controller.paused is False
    assert sleeps == [controller.poll_interval]


def test_finish_switches_bar_to_end_state():
    page = FakePage()
    controller = WatchController(page, sleep=lambda seconds: None)

    controller.finish("演示结束 · 通过")

    assert controller.ended is True
    assert controller.paused is False
    assert page.states()[-1] == {
        "label": "演示结束 · 通过",
        "speed": "1.5s",
        "paused": False,
        "ended": True,
        "speed_index": 3,
        "speeds_ms": [200, 500, 800, 1500, 2500],
    }


def test_wait_close_returns_after_close_button_click():
    page = FakePage()
    sleeps = []
    page.drains = [[], ["close"]]
    controller = WatchController(page, sleep=sleeps.append)

    controller.wait_close()

    assert sleeps == [controller.poll_interval]


def test_wait_close_returns_immediately_when_window_is_closed():
    page = FakePage()
    page.closed = True
    sleeps = []
    controller = WatchController(page, sleep=sleeps.append)

    controller.wait_close()

    assert sleeps == []


def test_wait_close_gives_up_when_page_keeps_failing():
    class BrokenPage:
        def evaluate(self, script):
            raise RuntimeError("page crashed")

        def is_closed(self):
            return False

    sleeps = []
    controller = WatchController(BrokenPage(), sleep=sleeps.append)

    controller.wait_close()

    assert 0 < len(sleeps) <= watch_mod._MAX_DRAIN_FAILURES


def test_attach_installs_bar_now_and_on_future_navigation():
    page = FakePage()
    controller = WatchController(page, sleep=lambda seconds: None)

    controller.attach()

    assert any(kind == "init" for kind, _ in page.calls)
    assert (watch_mod._INSTALL_JS, None) in page.calls
    assert page.states()


def test_hide_and_show_update_the_bar():
    page = FakePage()
    controller = WatchController(page, sleep=lambda seconds: None)

    controller.hide()
    controller.show()

    scripts = [script for script, _ in page.calls]
    assert watch_mod._HIDE_JS in scripts
    assert watch_mod._SHOW_JS in scripts


def test_injected_ui_is_closed_shadow_dom():
    assert "attachShadow({ mode: 'closed' })" in watch_mod._INSTALL_JS
    assert "attachShadow({ mode: 'closed' })" in watch_mod._HIGHLIGHT_JS
    assert "attachShadow({ mode: 'open' })" not in watch_mod._INSTALL_JS
    assert "attachShadow({ mode: 'open' })" not in watch_mod._HIGHLIGHT_JS


def test_control_bar_is_injected_into_real_page(page, fixture_url):
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()
    page.goto(fixture_url + "/index.html")

    assert page.evaluate("() => !!window.__dataToolsWatch") is True
    label = _api_root(page, ".label")
    assert label  # 新页面加载后控制条自动重建


def _bar_speed(page):
    return _api_root(page, ".speed")


def test_slower_button_in_browser_is_picked_up(page, fixture_url):
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()
    page.goto(fixture_url + "/index.html")
    controller.pace("开始")

    _click_bar_button(page, "slower")

    assert _bar_speed(page) == "2.5s"

    sleeps = []
    controller._sleep = sleeps.append
    controller.pace("下一步")

    assert controller.delay_ms == 2500
    assert sleeps == [2.5]
    assert _bar_speed(page) == "2.5s"


def test_bar_exposes_current_speed_ms_for_project_scripts(page, fixture_url):
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()
    page.goto(fixture_url + "/index.html")
    controller.pace("开始")

    assert page.evaluate("() => window.__dataToolsWatch.speedMs()") == 1500
    _click_bar_button(page, "slower")
    assert page.evaluate("() => window.__dataToolsWatch.speedMs()") == 2500
    _click_bar_button(page, "faster")
    _click_bar_button(page, "faster")
    assert page.evaluate("() => window.__dataToolsWatch.speedMs()") == 800


def test_keyboard_enter_activates_focused_bar_buttons(page, fixture_url):
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()
    page.goto(fixture_url + "/index.html")
    controller.pace("开始")

    page.evaluate("() => window.__dataToolsWatch.root.querySelector('[data-act=slower]').focus()")
    page.keyboard.press("Enter")
    assert _bar_speed(page) == "2.5s"

    page.evaluate("() => window.__dataToolsWatch.root.querySelector('[data-act=toggle]').focus()")
    page.keyboard.press("Enter")
    assert _api_root(page, "[data-act=toggle]") == "继续"
    events = controller._drain()
    assert events == ["slower", "pause"]


def test_pause_button_updates_immediately_and_ignores_rapid_double_click(page, fixture_url):
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()
    page.goto(fixture_url + "/index.html")
    controller.pace("开始")

    toggle = lambda: _api_root(page, "[data-act=toggle]")  # noqa: E731
    assert toggle() == "暂停"

    _click_bar_button(page, "toggle")
    assert toggle() == "继续"
    page.evaluate(
        "() => window.__dataToolsWatch.root.querySelector('[data-act=toggle]').click()"
    )
    assert toggle() == "继续"

    events = controller._drain()
    assert events == ["pause"]
    controller._apply(events)
    assert controller.paused is True

    page.wait_for_timeout(watch_mod._TOGGLE_DEBOUNCE_MS + 50)
    _click_bar_button(page, "toggle")
    assert toggle() == "暂停"
    events = controller._drain()
    assert events == ["resume"]
    controller._apply(events)
    assert controller.paused is False


def test_speed_buttons_clamp_preview_text(page, fixture_url):
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()
    page.goto(fixture_url + "/index.html")
    controller.pace("开始")

    for _ in range(5):
        _click_bar_button(page, "slower")
    assert _bar_speed(page) == "2.5s"

    for _ in range(8):
        _click_bar_button(page, "faster")
    assert _bar_speed(page) == "0.2s"


def test_window_resize_keeps_untouched_bar_at_its_corner(page, fixture_url):
    page.goto(fixture_url + "/index.html")
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()

    start = page.locator("#__data-tools-watch").bounding_box()
    page.evaluate("() => window.dispatchEvent(new Event('resize'))")
    after = page.locator("#__data-tools-watch").bounding_box()

    assert after["x"] == start["x"]
    assert after["y"] == start["y"]


def test_control_bar_can_be_dragged_and_position_survives_reload(page, fixture_url):
    page.goto(fixture_url + "/index.html")
    page.evaluate("() => localStorage.removeItem('__data-tools-watch-pos')")
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()
    controller.pace("开始")

    host = page.locator("#__data-tools-watch")
    start = host.bounding_box()
    page.mouse.move(start["x"] + 40, start["y"] + 12)
    page.mouse.down()
    page.mouse.move(200, 300, steps=5)
    page.mouse.up()

    moved = host.bounding_box()
    assert moved["x"] < start["x"] - 100
    assert moved["y"] > start["y"] + 100

    page.reload()
    restored = host.bounding_box()
    assert abs(restored["x"] - moved["x"]) < 2
    assert abs(restored["y"] - moved["y"]) < 2


def _drag_bar_to(page, x, y):
    host = page.locator("#__data-tools-watch")
    start = host.bounding_box()
    page.mouse.move(start["x"] + 40, start["y"] + 12)
    page.mouse.down()
    page.mouse.move(x, y, steps=5)
    page.mouse.up()
    return host.bounding_box()


def test_page_click_right_after_dragging_bar_is_not_swallowed(page, fixture_url):
    page.goto(fixture_url + "/index.html")
    page.evaluate("() => localStorage.removeItem('__data-tools-watch-pos')")
    page.evaluate(
        """() => {
          window.clicks = 0;
          const btn = document.createElement('button');
          btn.id = 'target';
          btn.textContent = '目标';
          btn.style.cssText = 'position:fixed;left:40px;top:40px;width:120px;height:40px;z-index:5';
          btn.addEventListener('click', () => { window.clicks++; });
          document.body.appendChild(btn);
        }"""
    )
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()

    _drag_bar_to(page, 700, 300)
    page.mouse.click(100, 60)
    assert page.evaluate("() => window.clicks") == 1


def test_bar_button_click_right_after_dragging_works(page, fixture_url):
    page.goto(fixture_url + "/index.html")
    page.evaluate("() => localStorage.removeItem('__data-tools-watch-pos')")
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()

    _drag_bar_to(page, 200, 500)
    _click_bar_button(page, "slower")
    assert page.evaluate("() => window.__dataToolsWatch.events.slice()") == ["slower"]


def test_impl_action_temporarily_hides_overlapping_bar(page):
    page.set_content(
        '<button id="target" style="position:fixed;left:420px;top:240px;width:140px;height:40px">目标</button>'
    )
    page.evaluate(
        "() => { window.clicks = 0;"
        "document.querySelector('#target').addEventListener('click', () => { window.clicks++; }); }"
    )
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()

    bar = _drag_bar_to(page, 420, 230)
    target = page.locator("#target").bounding_box()
    assert bar["x"] < target["x"] + target["width"]
    assert target["x"] < bar["x"] + bar["width"]

    ImplWatch(controller, page).click(page.locator("#target"), timeout=2000)

    assert page.evaluate("() => window.clicks") == 1
    assert page.evaluate("() => document.getElementById('__data-tools-watch').style.display") != "none"


def test_bar_click_keeps_dropdown_open_and_focus(page):
    page.set_content(
        """
        <button id="opener">选择仓库</button>
        <div id="dropdown" hidden><div role="option" id="option">海洋研发样品仓</div></div>
        <script>
          const opener = document.querySelector('#opener');
          const dropdown = document.querySelector('#dropdown');
          opener.addEventListener('click', () => {
            dropdown.hidden = false;
          });
          document.addEventListener('click', (event) => {
            if (opener.contains(event.target) || dropdown.contains(event.target)) return;
            dropdown.hidden = true;
          }, true);
        </script>
        """
    )
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()

    page.click("#opener")
    assert page.evaluate("() => !document.querySelector('#dropdown').hidden") is True

    _click_bar_button(page, "slower")

    assert page.evaluate("() => !document.querySelector('#dropdown').hidden") is True
    assert page.evaluate(
        "() => document.activeElement && document.activeElement.id"
    ) == "opener"


def test_page_locators_do_not_see_bar_or_highlight_text(page):
    page.set_content('<button id="buy">提交订单</button>')
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()

    assert page.get_by_role("button", name="暂停").count() == 0
    assert page.get_by_role("button", name="慢一点").count() == 0
    assert page.get_by_role("button", name="快一点").count() == 0
    assert page.get_by_text("提交订单").count() == 1

    controller.highlight(page.locator("#buy"), "点击")

    assert page.get_by_text("提交订单").count() == 1
    assert page.get_by_text("点击 · 提交订单").count() == 0
    page.get_by_text("提交订单").click()  # 非 exact 定位在严格模式下仍然唯一、可点击


def test_highlight_label_shows_full_long_summary_and_wraps(page):
    page.set_content(
        '<button id="long" style="margin:40px;padding:10px">'
        "提交并进入下一环节等待审批结果返回后继续打印</button>"
    )
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()

    controller.highlight(page.locator("#long"), "点击")

    text = page.evaluate(
        "() => document.getElementById('__data-tools-highlight').__root"
        ".querySelector('.label').textContent"
    )
    assert text.startswith("点击 · 提交并进入下一环节")
    assert len(text) > len("点击 · ") + 16
    wrap = page.evaluate(
        "() => { const el = document.getElementById('__data-tools-highlight').__root"
        ".querySelector('.label'); const s = getComputedStyle(el);"
        "return { whiteSpace: s.whiteSpace, overflow: s.overflow, sw: el.scrollWidth, cw: el.clientWidth }; }"
    )
    assert wrap["whiteSpace"] != "nowrap"
    assert wrap["sw"] <= wrap["cw"] + 1


def test_bar_label_wraps_instead_of_truncating(page):
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()
    long_label = "列表核对：新建申请状态待审核，数量列按申请/已领/已退还/已消耗/未结清展示"
    controller.pace(long_label)

    result = page.evaluate(
        "() => { const el = window.__dataToolsWatch.root.querySelector('.label');"
        "const s = getComputedStyle(el);"
        "return { text: el.textContent, whiteSpace: s.whiteSpace,"
        "sw: el.scrollWidth, cw: el.clientWidth, h: el.getBoundingClientRect().height }; }"
    )
    assert result["text"] == long_label
    assert result["whiteSpace"] != "nowrap"
    assert result["sw"] <= result["cw"] + 1
    assert result["h"] > 24


def test_highlight_draws_box_and_waits_lead_before_action():
    page = FakePage()
    sleeps = []
    controller = WatchController(page, sleep=sleeps.append)
    locator = FakeLocator()

    controller.highlight(locator, "点击")

    assert locator.calls[0] == ("scroll", 1500)
    args = [arg for script, arg in page.calls if script is watch_mod._HIGHLIGHT_JS]
    assert args[-1] == {
        "x": 10.0,
        "y": 20.0,
        "width": 100.0,
        "height": 30.0,
        "text": "点击 · 提交订单",
        "hold_ms": 1400,
    }
    assert sleeps == [controller.lead_seconds]


def test_highlight_long_text_stays_readable_longer():
    page = FakePage()
    controller = WatchController(page, sleep=lambda seconds: None)

    controller.highlight(FakeLocator(summary="提交并进入下一环节等待审批结果返回后继续打印下一张单据"), "点击")

    args = [arg for script, arg in page.calls if script is watch_mod._HIGHLIGHT_JS]
    assert args[-1]["hold_ms"] > 2000


def test_highlight_lead_follows_speed():
    page = FakePage()
    sleeps = []
    controller = WatchController(page, speed_index=0, sleep=sleeps.append)

    controller.highlight(FakeLocator(), "输入")

    assert controller.delay_ms == 200
    assert sleeps == [0.1]


def test_highlight_falls_back_to_verb_without_element_text():
    page = FakePage()
    controller = WatchController(page, sleep=lambda seconds: None)

    controller.highlight(FakeLocator(summary=""), "点击")

    args = [arg for script, arg in page.calls if script is watch_mod._HIGHLIGHT_JS]
    assert args[-1]["text"] == "点击"


def test_highlight_failure_is_silent_and_does_not_delay_action():
    page = FakePage()
    sleeps = []
    controller = WatchController(page, sleep=sleeps.append)

    controller.highlight(FakeLocator(box=RuntimeError("element detached")), "点击")
    controller.highlight(FakeLocator(box=None), "点击")
    controller.highlight(FakeLocator(summary=RuntimeError("页面已关闭")), "点击")

    assert not [script for script, _ in page.calls if script is watch_mod._HIGHLIGHT_JS]
    assert sleeps == []


def test_highlight_overlay_is_click_through_and_disappears(page):
    page.set_content('<button id="buy" style="margin:40px;padding:10px">提交订单</button>')
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()

    controller.highlight(page.locator("#buy"), "点击")

    assert page.evaluate("() => !!document.querySelector('#__data-tools-highlight')") is True
    label = page.evaluate(
        "() => document.querySelector('#__data-tools-highlight')"
        ".__root.querySelector('.label').textContent"
    )
    assert label == "点击 · 提交订单"
    assert page.evaluate(
        "() => getComputedStyle(document.querySelector('#__data-tools-highlight')).pointerEvents"
    ) == "none"

    page.click("#buy")  # 高亮层不能拦住动作本身的点击
    page.wait_for_function(
        "() => !document.querySelector('#__data-tools-highlight')", timeout=3000
    )


def test_finish_shows_close_button_in_browser(page):
    page.set_content("<p>演示结果</p>")
    controller = WatchController(page, sleep=lambda seconds: None)
    controller.attach()

    controller.finish("演示结束 · 通过")

    label = _api_root(page, ".label")
    assert label == "演示结束 · 通过"
    assert page.evaluate(
        "() => window.__dataToolsWatch.root.querySelector('[data-act=close]').getBoundingClientRect().width > 0"
    )
    assert page.evaluate(
        "() => window.__dataToolsWatch.root.querySelector('[data-act=toggle]').getBoundingClientRect().width === 0"
    )

    _click_bar_button(page, "close")

    assert "close" in controller._drain()


class RecordingLocator:
    def __init__(self):
        self.calls = []

    def click(self, **kwargs):
        self.calls.append(("click", kwargs))
        return "clicked"

    def fill(self, value, **kwargs):
        self.calls.append(("fill", value, kwargs))
        return "filled"

    def select_option(self, value, **kwargs):
        self.calls.append(("select_option", value, kwargs))
        return "selected"

    def check(self, **kwargs):
        self.calls.append(("check", kwargs))
        return "checked"

    def hover(self, **kwargs):
        self.calls.append(("hover", kwargs))
        return "hovered"


class RecordingPage:
    def __init__(self, locator=None):
        self.locator_calls = []
        self.locator_obj = locator or RecordingLocator()

    def locator(self, selector):
        self.locator_calls.append(selector)
        return self.locator_obj


class RecordingController:
    def __init__(self):
        self.calls = []
        self.label = "步骤 1/1：加工"

    def pace(self, label):
        self.label = label
        self.calls.append(("pace", label))

    def beat(self):
        self.calls.append(("beat",))

    def highlight(self, locator, verb):
        self.calls.append(("highlight", locator, verb))


def test_impl_watch_click_beats_and_highlights_before_action():
    page = RecordingPage()
    controller = RecordingController()
    watch = ImplWatch(controller, page)

    result = watch.click("#save", timeout=1000)

    assert result == "clicked"
    assert page.locator_calls == ["#save"]
    assert controller.calls == [("beat",), ("highlight", page.locator_obj, "点击")]
    assert page.locator_obj.calls == [("click", {"timeout": 1000})]


@pytest.mark.parametrize(
    "invoke, expected_call, verb",
    [
        (lambda watch, target: watch.fill(target, "abc", timeout=5), ("fill", "abc", {"timeout": 5}), "输入"),
        (lambda watch, target: watch.select(target, "A"), ("select_option", "A", {}), "选择"),
        (lambda watch, target: watch.check(target, timeout=5), ("check", {"timeout": 5}), "勾选"),
        (lambda watch, target: watch.hover(target), ("hover", {}), "悬停"),
    ],
    ids=["fill", "select", "check", "hover"],
)
def test_impl_watch_maps_helper_to_playwright_action_and_verb(invoke, expected_call, verb):
    locator = RecordingLocator()
    page = RecordingPage(locator)
    controller = RecordingController()
    watch = ImplWatch(controller, page)

    invoke(watch, locator)

    assert locator.calls == [expected_call]
    assert controller.calls == [("beat",), ("highlight", locator, verb)]
    assert page.locator_calls == []


def test_impl_watch_without_controller_still_runs_actions():
    page = RecordingPage()
    watch = ImplWatch(None, page)

    assert watch.enabled is False
    assert watch.click("#save") == "clicked"
    assert page.locator_obj.calls == [("click", {})]


def test_impl_watch_manual_helpers_delegate_to_controller():
    page = RecordingPage()
    controller = RecordingController()
    watch = ImplWatch(controller, page)
    locator = page.locator_obj

    watch.pace("加工 · 等接口")
    watch.highlight(locator, "按键")

    assert watch.enabled is True
    assert controller.calls == [("pace", "加工 · 等接口"), ("highlight", locator, "按键")]


def test_impl_watch_manual_helpers_are_noop_without_controller():
    watch = ImplWatch(None, RecordingPage())

    watch.pace("加工")
    watch.highlight(object(), "点击")
