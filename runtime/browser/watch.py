"""观看模式：页面悬浮控制条与可调慢放。"""

from __future__ import annotations

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from functools import wraps
import time
from typing import Any, Callable, Iterator

SPEEDS_MS = (200, 500, 800, 1500, 2500)
DEFAULT_SPEED_INDEX = 3
DEFAULT_SPEED_MS = SPEEDS_MS[DEFAULT_SPEED_INDEX]
READING_MS_PER_CHAR = 120
READING_MIN_MS = 1200
READING_MAX_MS = 5000
HIGHLIGHT_HOLD_SECONDS = 0.9
HIGHLIGHT_READ_SECONDS_PER_CHAR = 0.1
HIGHLIGHT_HOLD_MAX_SECONDS = 4.0
POLL_INTERVAL = 0.1
_MAX_DRAIN_FAILURES = 20
_DRAIN_WAIT_MS = 20
_SET_WAIT_MS = 50
_WAIT_POLL_MS = 10
_TOGGLE_DEBOUNCE_MS = 300

_IMPL_PACER: ContextVar[Any | None] = ContextVar("data_tools_impl_pacer", default=None)
_IMPL_SKIP_AUTO: ContextVar[bool] = ContextVar("data_tools_impl_skip_auto", default=False)

_LOCATOR_ACTION_VERBS = {
    "click": "点击",
    "dblclick": "双击",
    "fill": "输入",
    "clear": "清空",
    "press": "按键",
    "press_sequentially": "输入",
    "type": "输入",
    "select_option": "选择",
    "check": "勾选",
    "uncheck": "取消勾选",
    "hover": "悬停",
    "tap": "点击",
    "set_input_files": "上传文件",
    "drag_to": "拖拽",
}
_PAGE_ACTION_VERBS = {
    "click": "点击",
    "dblclick": "双击",
    "fill": "输入",
    "press": "按键",
    "type": "输入",
    "select_option": "选择",
    "check": "勾选",
    "uncheck": "取消勾选",
    "hover": "悬停",
    "tap": "点击",
    "set_input_files": "上传文件",
    "drag_and_drop": "拖拽",
}

_INSTALL_JS = """
() => {
  if (window.__dataToolsWatch) return;
  const host = document.createElement('div');
  host.id = '__data-tools-watch';
  host.style.cssText = 'all:initial;position:fixed;top:12px;right:12px;z-index:2147483647;' +
    'touch-action:none;';
  // 用 closed shadow root：页面自己的 Playwright 定位器穿透不进来，
  // 控制条文案和按钮不会污染页面选择器（否则非 exact 文本定位会多命中）。
  const root = host.attachShadow({ mode: 'closed' });
  root.innerHTML = `
    <style>
      .bar{font:13px/1.4 "Microsoft YaHei",system-ui,sans-serif;background:rgba(23,23,28,.92);color:#fff;
           border-radius:8px;padding:8px 10px;box-shadow:0 6px 20px rgba(0,0,0,.35);
           display:flex;flex-direction:column;gap:6px;min-width:230px;max-width:440px;user-select:none;cursor:move}
      .row{display:flex;gap:6px;align-items:flex-start;flex-wrap:nowrap}
      .label{font-weight:600;max-width:400px;flex:1 1 auto;min-width:0;line-height:1.45;
             white-space:normal;overflow-wrap:anywhere}
      .speed{opacity:.75;margin-left:auto;white-space:nowrap;flex:none}
      .hint{opacity:.75;font-size:12px;white-space:nowrap}
      button{font:inherit;color:#fff;background:#3b3b46;border:0;border-radius:6px;padding:4px 10px;cursor:pointer;white-space:nowrap}
      button:hover{background:#50505e}
      button.primary{background:#2f6fed}
      button.primary:hover{background:#3f7ffd}
      button.close{background:#c0392b}
      button.close:hover{background:#d64535}
    </style>
    <div class="bar">
      <div class="row"><span class="label">准备中…</span><span class="speed"></span></div>
      <div class="row controls">
        <button type="button" data-act="toggle" class="primary">暂停</button>
        <button type="button" data-act="slower">慢一点</button>
        <button type="button" data-act="faster">快一点</button>
      </div>
      <div class="row end" style="display:none">
        <button type="button" data-act="close" class="close">关闭浏览器</button>
        <span class="hint">看完再关</span>
      </div>
    </div>`;

  const api = {
    root,
    events: [],
    speeds: [],
    speedIndex: 0,
    paused: false,
    lastToggleAt: 0,
    previewSpeed(act) {
      if (!api.speeds.length) return;
      if (act === 'slower') api.speedIndex = Math.min(api.speedIndex + 1, api.speeds.length - 1);
      else if (act === 'faster') api.speedIndex = Math.max(api.speedIndex - 1, 0);
      else return;
      root.querySelector('.speed').textContent =
        (api.speeds[api.speedIndex] / 1000).toFixed(1) + 's';
    },
    speedMs() {
      if (!api.speeds.length) return 0;
      return api.speeds[api.speedIndex] || 0;
    },
    set(state) {
      state = state || {};
      const ended = !!state.ended;
      if (Array.isArray(state.speeds_ms) && state.speeds_ms.length) {
        api.speeds = state.speeds_ms.slice();
      }
      if (typeof state.speed_index === 'number') {
        api.speedIndex = state.speed_index;
      }
      if (typeof state.paused === 'boolean') {
        api.paused = state.paused;
      }
      root.querySelector('.label').textContent = state.label || '';
      root.querySelector('.speed').textContent = ended ? '' : (state.speed || '');
      root.querySelector('[data-act=toggle]').textContent = api.paused ? '继续' : '暂停';
      root.querySelector('.controls').style.display = ended ? 'none' : 'flex';
      root.querySelector('.end').style.display = ended ? 'flex' : 'none';
    },
    hide() { host.style.display = 'none'; },
    show() { host.style.display = ''; },
  };

  // 控制条默认固定在右上角，可以拖到任意位置；位置按站点记在 localStorage，
  // 演示跨页面跳转时控制条不会跳回角落。
  const POS_KEY = '__data-tools-watch-pos';
  const clamp = (value, max) => Math.max(0, Math.min(value, max));
  const place = (left, top) => {
    const maxLeft = Math.max(0, window.innerWidth - host.offsetWidth);
    const maxTop = Math.max(0, window.innerHeight - host.offsetHeight);
    host.style.left = clamp(left, maxLeft) + 'px';
    host.style.top = clamp(top, maxTop) + 'px';
    host.style.right = 'auto';
    host.style.bottom = 'auto';
  };
  const remember = (left, top) => {
    try { localStorage.setItem(POS_KEY, JSON.stringify({ left, top })); } catch (e) {}
  };
  const restore = () => {
    try {
      const saved = JSON.parse(localStorage.getItem(POS_KEY) || 'null');
      if (saved && isFinite(saved.left) && isFinite(saved.top)) place(saved.left, saved.top);
    } catch (e) {}
  };
  window.addEventListener('resize', () => {
    const left = parseFloat(host.style.left);
    const top = parseFloat(host.style.top);
    if (isFinite(left) && isFinite(top)) place(left, top);
  });

  let drag = null;
  let swallowClick = false;
  const onMove = (event) => {
    if (!drag) return;
    drag.moved = true;
    place(event.clientX - drag.dx, event.clientY - drag.dy);
  };
  const endDrag = (event) => {
    if (!drag) return;
    window.removeEventListener('pointermove', onMove, true);
    window.removeEventListener('pointerup', endDrag, true);
    window.removeEventListener('pointercancel', endDrag, true);
    if (drag.moved) {
      if (!event || event.type !== 'pointercancel') {
        armSwallowClick();
      }
      remember(parseFloat(host.style.left) || 0, parseFloat(host.style.top) || 0);
    }
    drag = null;
  };
  const armSwallowClick = () => {
    swallowClick = true;
    setTimeout(() => { swallowClick = false; }, 0);
  };
  const startDrag = (event) => {
    const rect = host.getBoundingClientRect();
    drag = { dx: event.clientX - rect.left, dy: event.clientY - rect.top, moved: false };
    host.style.left = rect.left + 'px';
    host.style.top = rect.top + 'px';
    host.style.right = 'auto';
    window.addEventListener('pointermove', onMove, true);
    window.addEventListener('pointerup', endDrag, true);
    window.addEventListener('pointercancel', endDrag, true);
  };

  // closed shadow root 里的事件在 window 上看不到内部节点，按坐标判定点到了哪个按钮。
  const buttons = Array.from(root.querySelectorAll('[data-act]'));
  const buttonAt = (x, y) => {
    for (const button of buttons) {
      const r = button.getBoundingClientRect();
      if (r.width > 0 && r.height > 0 &&
          x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) {
        return button;
      }
    }
    return null;
  };
  const activate = (button) => {
    const act = button.dataset.act;
    if (act === 'toggle') {
      const now = Date.now();
      if (now - api.lastToggleAt < __TOGGLE_DEBOUNCE_MS__) return;
      api.lastToggleAt = now;
      api.paused = !api.paused;
      button.textContent = api.paused ? '继续' : '暂停';
      api.events.push(api.paused ? 'pause' : 'resume');
    } else {
      api.previewSpeed(act);
      api.events.push(act);
    }
  };
  const clickedButton = (event) => {
    const hit = buttonAt(event.clientX, event.clientY);
    if (hit) return hit;
    // 键盘 Enter/空格触发的 click 没有鼠标坐标，取 shadow root 内当前聚焦的按钮。
    const active = event.detail === 0 ? root.activeElement : null;
    return active && active.dataset && active.dataset.act ? active : null;
  };
  buttons.forEach((button) => {
    // 程序化 .click() 没有坐标，窗口上的守卫放行后由按钮自己处理。
    button.addEventListener('click', (event) => {
      if (event.isTrusted) return;
      event.stopPropagation();
      activate(button);
    });
  });

  // 控制条写在宿主页面里：点它不能触发页面的「点外部关闭」实现，也不能把焦点从
  // 已展开的下拉框上抢走。window 捕获阶段比 document 上的监听更早，先在这里截住。
  const pathOf = (event) => (typeof event.composedPath === 'function' ? event.composedPath() : []);
  const fromBar = (event) => pathOf(event).indexOf(host) !== -1;
  const guard = (event) => {
    // 新的按下是下一次独立手势：之前的拖动残留不能吞掉它的点击。
    if (event.type === 'pointerdown') swallowClick = false;
    if (!fromBar(event)) return;
    if (event.type === 'click' && !event.isTrusted) return;
    event.stopImmediatePropagation();
    if (event.type === 'pointerdown' || event.type === 'mousedown') {
      event.preventDefault();
    }
    if (event.type === 'pointerdown') {
      if (!buttonAt(event.clientX, event.clientY)) startDrag(event);
    }
    if (event.type === 'pointerup' || event.type === 'pointercancel') {
      endDrag(event);
    }
    if (event.type === 'click') {
      if (swallowClick) {
        swallowClick = false;
        return;
      }
      const button = clickedButton(event);
      if (button) activate(button);
    }
  };
  ['pointerdown', 'pointerup', 'pointercancel', 'mousedown', 'mouseup', 'click'].forEach((type) =>
    window.addEventListener(type, guard, true)
  );
  // 拖动后在控制条外松开产生的 click 也要吞掉，不能落到页面上。
  window.addEventListener('click', (event) => {
    if (!swallowClick) return;
    swallowClick = false;
    event.stopImmediatePropagation();
    event.preventDefault();
  }, true);

  window.__dataToolsWatch = api;
  const mount = () => {
    (document.body || document.documentElement).appendChild(host);
    restore();
  };
  if (document.body) mount();
  else document.addEventListener('DOMContentLoaded', mount, { once: true });
}
"""

_INSTALL_JS = _INSTALL_JS.replace("__TOGGLE_DEBOUNCE_MS__", str(_TOGGLE_DEBOUNCE_MS))

_DRAIN_JS = """
() => {
  const watch = window.__dataToolsWatch;
  if (!watch) return [];
  const events = watch.events.slice();
  watch.events.length = 0;
  return events;
}
"""

_DRAIN_WAIT_JS = """
() => {
  const watch = window.__dataToolsWatch;
  if (!watch || !watch.events.length) return null;
  return watch.events.splice(0).map(String);
}
"""

_SET_JS = """
(state) => {
  const watch = window.__dataToolsWatch;
  if (watch) watch.set(state);
}
"""

_SET_WAIT_JS = """
(state) => {
  const watch = window.__dataToolsWatch;
  if (!watch) return null;
  watch.set(state);
  return true;
}
"""

_HIDE_JS = """
() => {
  const watch = window.__dataToolsWatch;
  if (watch) watch.hide();
}
"""

_SHOW_JS = """
() => {
  const watch = window.__dataToolsWatch;
  if (watch) watch.show();
}
"""

_HIDE_HOST_IF_OVERLAP_JS = """
(box) => {
  const host = document.getElementById('__data-tools-watch');
  if (!host || host.style.display === 'none') return null;
  const rect = host.getBoundingClientRect();
  if (!rect || rect.width <= 0 || rect.height <= 0) return null;
  const pad = 4;
  const overlaps = !(
    box.x + box.width <= rect.left - pad ||
    box.x >= rect.right + pad ||
    box.y + box.height <= rect.top - pad ||
    box.y >= rect.bottom + pad
  );
  if (!overlaps) return null;
  const previous = host.style.display;
  host.style.display = 'none';
  return previous;
}
"""

_RESTORE_HOST_JS = """
(previous) => {
  const host = document.getElementById('__data-tools-watch');
  if (host) host.style.display = previous;
}
"""

_SUMMARY_JS = """
(el) => {
  const oneLine = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
  const text = oneLine(el.innerText);
  const placeholder = oneLine(el.getAttribute && el.getAttribute('placeholder'));
  const testid = oneLine(el.getAttribute && el.getAttribute('data-testid'));
  const id = oneLine(el.id);
  const tag = el.tagName ? el.tagName.toLowerCase() : '';
  return (text || placeholder || testid || id || tag).slice(0, 40);
}
"""

_HIGHLIGHT_JS = """
(state) => {
  const old = document.getElementById('__data-tools-highlight');
  if (old) old.remove();
  const host = document.createElement('div');
  host.id = '__data-tools-highlight';
  host.style.cssText = 'all:initial;position:fixed;left:0;top:0;right:0;bottom:0;' +
    'z-index:2147483646;pointer-events:none;';
  // 同样用 closed shadow root，页面定位器看不到高亮文字，不会和原按钮重复命中。
  const root = host.attachShadow({ mode: 'closed' });
  host.__root = root;
  root.innerHTML = `
    <style>
      .box{position:fixed;border:2px solid #ff5a1f;border-radius:4px;pointer-events:none;
           box-shadow:0 0 0 2px rgba(255,90,31,.22),0 0 14px rgba(255,90,31,.45);}
      .label{position:fixed;font:600 13px/1.4 "Microsoft YaHei",system-ui,sans-serif;color:#fff;
             background:#ff5a1f;border-radius:5px;padding:3px 8px;white-space:normal;
             max-width:480px;overflow-wrap:anywhere;pointer-events:none;
             box-shadow:0 3px 10px rgba(0,0,0,.28);}
    </style>
    <div class="box"></div><div class="label"></div>`;
  const box = root.querySelector('.box');
  const label = root.querySelector('.label');
  const pad = 3;
  const left = Math.max(0, state.x - pad);
  box.style.left = left + 'px';
  box.style.top = Math.max(0, state.y - pad) + 'px';
  box.style.width = (state.width + pad * 2) + 'px';
  box.style.height = (state.height + pad * 2) + 'px';
  label.textContent = state.text;
  label.style.left = left + 'px';
  const room = Math.max(120, Math.min(480, window.innerWidth - left - 8));
  label.style.maxWidth = room + 'px';
  const above = state.y - pad - 26;
  label.style.top = (above >= 4 ? above : state.y + state.height + pad + 4) + 'px';
  (document.body || document.documentElement).appendChild(host);
  setTimeout(() => { if (host.parentNode) host.parentNode.removeChild(host); }, state.hold_ms);
  return true;
}
"""


class WatchController:
    """观看模式的速度与暂停状态；只在步骤边界生效。"""

    def __init__(
        self,
        page: Any,
        *,
        speeds_ms: tuple[int, ...] = SPEEDS_MS,
        speed_index: int = DEFAULT_SPEED_INDEX,
        sleep: Callable[[float], None] = time.sleep,
        poll_interval: float = POLL_INTERVAL,
    ) -> None:
        self.page = page
        self.speeds_ms = tuple(speeds_ms)
        self.speed_index = max(0, min(speed_index, len(self.speeds_ms) - 1))
        self.paused = False
        self.ended = False
        self.label = "准备中…"
        self.poll_interval = poll_interval
        self._sleep = sleep
        self._drain_failures = 0

    @property
    def delay_ms(self) -> int:
        return self.speeds_ms[self.speed_index]

    @property
    def speed_text(self) -> str:
        return f"{self.delay_ms / 1000:.1f}s"

    @property
    def lead_seconds(self) -> float:
        """动作前留给观众看清高亮的提前量：不超过档速的一半，最快档也不省到看不见。"""
        return max(0.1, min(0.5, self.delay_ms / 2000))

    def status_text(self) -> str:
        return f"已暂停 · {self.label}" if self.paused else self.label

    def attach(self) -> None:
        """注入控制条；之后每个新页面加载都会自动重建。"""
        try:
            self.page.context.add_init_script(f"({_INSTALL_JS})()")
        except Exception:
            pass
        self._evaluate(_INSTALL_JS)
        self._refresh()

    def pace(self, label: str) -> None:
        """在步骤开始前按当前速度停顿；暂停时一直等到用户点继续。"""
        self.label = label
        was_paused = self.paused
        self._apply(self._drain())
        self._refresh()
        self._wait_turn(was_paused, label)

    def beat(self) -> None:
        """按当前档速停顿一拍，不改控制条文案；暂停时等到用户点继续。"""
        self._wait_turn(self.paused)

    def _reading_delay_ms(self, label: str) -> int:
        """按文案长度补足阅读时间，并随档速同比例缩放，快慢按钮依然有效。"""
        needed = max(READING_MIN_MS, len(label) * READING_MS_PER_CHAR)
        scaled = min(READING_MAX_MS, needed * self.delay_ms / DEFAULT_SPEED_MS)
        return max(self.delay_ms, int(scaled))

    def _wait_turn(self, was_paused: bool, label: str | None = None) -> None:
        self._apply(self._drain())
        if self.paused:
            while self.paused and not self._closed():
                self._refresh()
                self._sleep(self.poll_interval)
                self._apply(self._drain())
            self._refresh()
            return
        if was_paused:
            # 刚点「继续」：本次直接放行，不再叠加一档停顿。
            return
        delay_ms = self._reading_delay_ms(label) if label is not None else self.delay_ms
        self._sleep(delay_ms / 1000)

    @contextmanager
    def shield(self, locator: Any) -> Iterator[None]:
        """目标被控制条挡住时，动作期间临时隐藏控制条，避免拦截页面点击。"""
        previous = None
        try:
            box = locator.bounding_box()
            if box:
                previous = self.page.evaluate(
                    _HIDE_HOST_IF_OVERLAP_JS,
                    {
                        "x": float(box["x"]),
                        "y": float(box["y"]),
                        "width": float(box["width"]),
                        "height": float(box["height"]),
                    },
                )
        except Exception:
            previous = None
        try:
            yield
        finally:
            if previous is not None:
                try:
                    self.page.evaluate(_RESTORE_HOST_JS, previous)
                except Exception:
                    pass

    def highlight(self, locator: Any, verb: str) -> None:
        """动作前在页面上框出目标，并停顿一小会儿让观众看清。

        取不到元素位置、页面已关闭等情况下静默跳过，只是没有高亮，不能影响流程本身。
        """
        try:
            locator.scroll_into_view_if_needed(timeout=1500)
        except Exception:
            pass
        try:
            box = locator.bounding_box()
            if box is None:
                return
            summary = str(locator.evaluate(_SUMMARY_JS) or "")
            text = f"{verb} · {summary}" if summary else verb
            hold_seconds = max(
                HIGHLIGHT_HOLD_SECONDS,
                min(HIGHLIGHT_HOLD_MAX_SECONDS, len(text) * HIGHLIGHT_READ_SECONDS_PER_CHAR),
            )
            self._evaluate(
                _HIGHLIGHT_JS,
                {
                    "x": float(box["x"]),
                    "y": float(box["y"]),
                    "width": float(box["width"]),
                    "height": float(box["height"]),
                    "text": text,
                    "hold_ms": int((self.lead_seconds + hold_seconds) * 1000),
                },
            )
        except Exception:
            return
        self._sleep(self.lead_seconds)

    def hide(self) -> None:
        self._evaluate(_HIDE_JS)

    def show(self) -> None:
        self._evaluate(_SHOW_JS)

    def finish(self, label: str) -> None:
        """演示结束：控制条切到结束态，浏览器保持打开等用户自己关。"""
        self.ended = True
        self.paused = False
        self.label = label
        self.show()
        self._refresh()

    def wait_close(self) -> None:
        """等用户点控制条上的「关闭浏览器」或手动关窗口；只等待，不改流程结果。"""
        while not self._closed():
            if "close" in self._drain():
                return
            # 页面异常时不能把命令永久挂住：连续取不到事件就当作结束。
            if self._drain_failures >= _MAX_DRAIN_FAILURES:
                return
            self._sleep(self.poll_interval)

    def _apply(self, events: list[str]) -> None:
        for event in events:
            if event == "toggle":
                self.paused = not self.paused
            elif event == "pause":
                self.paused = True
            elif event == "resume":
                self.paused = False
            elif event == "slower":
                self.speed_index = min(self.speed_index + 1, len(self.speeds_ms) - 1)
            elif event == "faster":
                self.speed_index = max(self.speed_index - 1, 0)

    def _drain(self) -> list[str]:
        wait_fn = getattr(self.page, "wait_for_function", None)
        if callable(wait_fn):
            try:
                handle = wait_fn(
                    _DRAIN_WAIT_JS, timeout=_DRAIN_WAIT_MS, polling=_WAIT_POLL_MS
                )
                try:
                    events = handle.json_value()
                finally:
                    try:
                        handle.dispose()
                    except Exception:
                        pass
                self._drain_failures = 0
                return [str(event) for event in events or []]
            except Exception as exc:
                if type(exc).__name__ == "TimeoutError":
                    self._drain_failures = 0
                    return []
                self._drain_failures += 1
                # 页面异常时不能让暂停把流程永久卡死；连续失败就自动恢复。
                if self._drain_failures >= _MAX_DRAIN_FAILURES:
                    self.paused = False
                return []
        try:
            events = self.page.evaluate(_DRAIN_JS)
            self._drain_failures = 0
        except Exception:
            self._drain_failures += 1
            # 页面异常时不能让暂停把流程永久卡死；连续失败就自动恢复。
            if self._drain_failures >= _MAX_DRAIN_FAILURES:
                self.paused = False
            return []
        return [str(event) for event in events or []]

    def _refresh(self) -> None:
        state = {
            "label": self.status_text(),
            "speed": self.speed_text,
            "paused": self.paused,
            "ended": self.ended,
            "speed_index": self.speed_index,
            "speeds_ms": list(self.speeds_ms),
        }
        wait_fn = getattr(self.page, "wait_for_function", None)
        if callable(wait_fn):
            # 页面导航期间 evaluate 可能一直阻塞；带超时的等待避免把暂停循环卡死。
            try:
                handle = wait_fn(
                    _SET_WAIT_JS, arg=state, timeout=_SET_WAIT_MS, polling=_WAIT_POLL_MS
                )
                try:
                    handle.dispose()
                except Exception:
                    pass
            except Exception:
                pass
            return
        self._evaluate(_SET_JS, state)

    def _evaluate(self, script: str, arg: Any = None) -> Any:
        try:
            if arg is None:
                return self.page.evaluate(script)
            return self.page.evaluate(script, arg)
        except Exception:
            return None

    def _closed(self) -> bool:
        try:
            return bool(self.page.is_closed())
        except Exception:
            return False


def shield_action(pacer: Any, locator: Any):
    """自动动作执行期间避开观看模式控制条；非观看模式直接放行。"""
    if pacer is None:
        return nullcontext()
    shield = getattr(pacer, "shield", None)
    if not callable(shield):
        return nullcontext()
    return shield(locator)


def _wrap_playwright_action(original: Callable, verb: str, page_level: bool) -> Callable:
    @wraps(original)
    def wrapped(self: Any, *args: Any, **kwargs: Any) -> Any:
        pacer = _IMPL_PACER.get()
        if pacer is not None and not _IMPL_SKIP_AUTO.get():
            target: Any = self
            if page_level:
                selector = args[0] if args else kwargs.get("selector")
                if isinstance(selector, str):
                    try:
                        target = self.locator(selector).first
                    except Exception:
                        target = None
                else:
                    target = None
            try:
                pacer.beat()
                if target is not None:
                    pacer.highlight(target, verb)
            except Exception:
                pass
            if target is not None:
                with shield_action(pacer, target):
                    return original(self, *args, **kwargs)
        return original(self, *args, **kwargs)

    wrapped._data_tools_watch_hook = True
    return wrapped


def _install_playwright_hooks() -> None:
    """让 impl 里直接调用的 Playwright 动作也走观看模式停顿与高亮。"""
    try:
        from playwright.sync_api import Locator, Page
    except Exception:
        return
    targets = (
        (Locator, _LOCATOR_ACTION_VERBS, False),
        (Page, _PAGE_ACTION_VERBS, True),
    )
    for cls, verbs, page_level in targets:
        for name, verb in verbs.items():
            original = getattr(cls, name, None)
            if not callable(original) or getattr(original, "_data_tools_watch_hook", False):
                continue
            try:
                setattr(cls, name, _wrap_playwright_action(original, verb, page_level))
            except Exception:
                continue


@contextmanager
def pace_impl_actions(pacer: WatchController | None) -> Iterator[None]:
    """在 impl 执行期间自动拦截原生 Playwright 页面动作；无头模式直接放行。"""
    if pacer is None:
        yield
        return
    _install_playwright_hooks()
    token = _IMPL_PACER.set(pacer)
    try:
        yield
    finally:
        _IMPL_PACER.reset(token)


_IMPL_VERBS = {
    "click": "点击",
    "fill": "输入",
    "select": "选择",
    "check": "勾选",
    "hover": "悬停",
}


class ImplWatch:
    """暴露给 impl 步骤的观看模式助手：动作前按档速停顿并高亮目标。

    非观看模式下 controller 为 None，动作照常执行，只是不暂停、不高亮，
    所以项目脚本可以无条件使用这套方法，无头回归和演示共用一份代码。
    """

    def __init__(self, controller: WatchController | None, page: Any) -> None:
        self._controller = controller
        self._page = page

    @property
    def enabled(self) -> bool:
        return self._controller is not None

    def pace(self, label: str) -> None:
        if self._controller is not None:
            self._controller.pace(label)

    def highlight(self, locator: Any, verb: str) -> None:
        if self._controller is not None:
            self._controller.highlight(locator, verb)

    def click(self, target: Any, **kwargs: Any) -> Any:
        return self._act(target, "click", **kwargs)

    def fill(self, target: Any, value: str, **kwargs: Any) -> Any:
        return self._act(target, "fill", value, **kwargs)

    def select(self, target: Any, value: str, **kwargs: Any) -> Any:
        return self._act(target, "select", value, **kwargs)

    def check(self, target: Any, **kwargs: Any) -> Any:
        return self._act(target, "check", **kwargs)

    def hover(self, target: Any, **kwargs: Any) -> Any:
        return self._act(target, "hover", **kwargs)

    def _act(self, target: Any, action: str, *args: Any, **kwargs: Any) -> Any:
        locator = self._page.locator(target) if isinstance(target, str) else target
        if self._controller is not None:
            self._controller.beat()
            self._controller.highlight(locator, _IMPL_VERBS[action])
        method = "select_option" if action == "select" else action
        token = _IMPL_SKIP_AUTO.set(True)
        try:
            if self._controller is not None:
                with shield_action(self._controller, locator):
                    return getattr(locator, method)(*args, **kwargs)
            return getattr(locator, method)(*args, **kwargs)
        finally:
            _IMPL_SKIP_AUTO.reset(token)
