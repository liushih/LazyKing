"""页面布局检查：控件重叠、容器溢出与最小间距。"""

from __future__ import annotations

import time
from typing import Any

from .apiwatch import ApiWatch
from .locator import find

MAX_PROBLEMS = 50
MAX_CONTROLS = 300
MAX_TEXT_ELEMENTS = 2000
POLL_INTERVAL = 0.1

LAYOUT_JS = r"""
(container, args) => {
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'SVG', 'CANVAS',
                        'IMG', 'INPUT', 'TEXTAREA', 'SELECT', 'OPTION', 'BR', 'HR']);
  const CONTROL_SELECTOR = [
    'button', 'a[href]', 'input:not([type="hidden"])', 'select', 'textarea',
    '[role="button"]', '[role="link"]', '[role="checkbox"]', '[role="radio"]',
    '[role="switch"]', '[role="tab"]', '[role="menuitem"]', '[role="option"]',
  ].join(',');
  const EPS = 1;
  const MAX_PROBLEMS = 50;
  const MAX_CONTROLS = 300;
  const MAX_TEXT_ELEMENTS = 2000;
  const problems = [];
  let scanLimited = false;

  const normalize = (value) => String(value === null || value === undefined ? '' : value)
    .replace(/\s+/g, ' ').trim();
  const round = (value) => Math.round(value * 10) / 10;
  const classOf = (el) => (typeof el.className === 'string' ? el.className.trim() : '');

  const visible = (el) => {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || cs.visibility === 'collapse') return false;
    if (parseFloat(cs.opacity) === 0) return false;
    const rect = el.getBoundingClientRect();
    return rect.width > EPS && rect.height > EPS;
  };

  const ignored = (el) => (args.ignore || []).some((selector) => {
    try { return el.matches(selector) || Boolean(el.closest(selector)); } catch (err) { return false; }
  });

  const inSkippedSubtree = (el) => {
    for (let node = el; node; node = node.parentElement) {
      if (SKIP.has(node.tagName.toUpperCase())) return true;
    }
    return false;
  };

  const describe = (el) => {
    const text = normalize(el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || '');
    return {
      tag: el.tagName ? el.tagName.toLowerCase() : null,
      testid: el.getAttribute ? el.getAttribute('data-testid') : null,
      class: classOf(el) || null,
      text: text.slice(0, 60) || null,
    };
  };

  const add = (problem) => {
    if (problems.length >= MAX_PROBLEMS) return;
    problems.push(problem);
  };

  const insideControl = (el) => {
    for (let p = el.parentElement; p && p !== container; p = p.parentElement) {
      if (p.matches(CONTROL_SELECTOR)) return true;
    }
    return false;
  };

  const controls = [];
  const targets = [];
  const targetSet = new Set();
  let textElements = 0;
  for (const el of container.querySelectorAll('*')) {
    const isControl = el.matches(CONTROL_SELECTOR);
    if (isControl) {
      if (!visible(el)) continue;
      if (ignored(el)) continue;
      if (controls.length < MAX_CONTROLS) controls.push(el);
      else scanLimited = true;
      if (!targetSet.has(el)) {
        targets.push(el);
        targetSet.add(el);
      }
      continue;
    }
    if (inSkippedSubtree(el)) continue;
    if (!visible(el)) continue;
    let hasText = false;
    for (const node of el.childNodes) {
      if (node.nodeType === 3 && node.textContent.trim()) { hasText = true; break; }
    }
    if (!hasText) continue;
    if (ignored(el) || insideControl(el)) continue;
    textElements += 1;
    if (textElements <= MAX_TEXT_ELEMENTS) {
      if (!targetSet.has(el)) {
        targets.push(el);
        targetSet.add(el);
      }
    } else {
      scanLimited = true;
    }
  }

  const boxes = new Map();
  const boxOf = (el) => {
    if (!boxes.has(el)) boxes.set(el, el.getBoundingClientRect());
    return boxes.get(el);
  };

  const checkOverlap = args.overlap !== false;
  const minGap = Number(args.min_gap || 0);
  if (checkOverlap || minGap > 0) {
    for (let i = 0; i < controls.length; i += 1) {
      const a = controls[i];
      const ra = boxOf(a);
      for (let j = i + 1; j < controls.length; j += 1) {
        if (problems.length >= MAX_PROBLEMS) break;
        const b = controls[j];
        if (a.contains(b) || b.contains(a)) continue;
        const rb = boxOf(b);
        const overlapX = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
        const overlapY = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
        const overlaps = overlapX > EPS && overlapY > EPS;
        if (overlaps) {
          if (checkOverlap) {
            add({
              kind: 'overlap',
              first: describe(a),
              second: describe(b),
              reason: `控件重叠 ${round(overlapX)}×${round(overlapY)}px`,
            });
          }
          continue;
        }
        if (minGap <= 0) continue;
        if (overlapY > EPS && overlapX <= EPS) {
          const gap = Math.max(rb.left - ra.right, ra.left - rb.right);
          if (gap >= -EPS && gap < minGap - 0.5) {
            add({
              kind: 'gap',
              first: describe(a),
              second: describe(b),
              gap: round(gap),
              min_gap: minGap,
              reason: `水平间距 ${round(gap)}px，小于最小间距 ${minGap}px`,
            });
          }
        } else if (overlapX > EPS && overlapY <= EPS) {
          const gap = Math.max(rb.top - ra.bottom, ra.top - rb.bottom);
          if (gap >= -EPS && gap < minGap - 0.5) {
            add({
              kind: 'gap',
              first: describe(a),
              second: describe(b),
              gap: round(gap),
              min_gap: minGap,
              reason: `垂直间距 ${round(gap)}px，小于最小间距 ${minGap}px`,
            });
          }
        }
      }
    }
  }

  const scrollableAncestor = (el) => {
    for (let p = el.parentElement; p; p = p.parentElement) {
      const cs = getComputedStyle(p);
      const scrollX = cs.overflowX === 'auto' || cs.overflowX === 'scroll';
      const scrollY = cs.overflowY === 'auto' || cs.overflowY === 'scroll';
      if (scrollX || scrollY) return true;
      if (p === container) break;
    }
    return false;
  };

  if (args.overflow !== false && problems.length < MAX_PROBLEMS) {
    const box = container.getBoundingClientRect();
    for (const el of targets) {
      if (problems.length >= MAX_PROBLEMS) break;
      if (scrollableAncestor(el)) continue;
      const rect = boxOf(el);
      const edges = [];
      const over = {
        left: Math.max(0, box.left - rect.left),
        right: Math.max(0, rect.right - box.right),
        top: Math.max(0, box.top - rect.top),
        bottom: Math.max(0, rect.bottom - box.bottom),
      };
      if (over.left > EPS) edges.push(`左侧 ${round(over.left)}px`);
      if (over.right > EPS) edges.push(`右侧 ${round(over.right)}px`);
      if (over.top > EPS) edges.push(`上方 ${round(over.top)}px`);
      if (over.bottom > EPS) edges.push(`下方 ${round(over.bottom)}px`);
      if (!edges.length) continue;
      add({
        kind: 'overflow',
        element: describe(el),
        reason: `超出容器 ${edges.join('、')}`,
      });
    }
  }

  return {problems, scan_limited: scanLimited};
}
"""


def _summarize(problems: list[dict], scan_limited: bool) -> str:
    overlap = [p for p in problems if p.get("kind") == "overlap"]
    overflow = [p for p in problems if p.get("kind") == "overflow"]
    gaps = [p for p in problems if p.get("kind") == "gap"]
    parts: list[str] = []
    if overlap:
        parts.append(f"{len(overlap)} 处控件重叠")
    if overflow:
        parts.append(f"{len(overflow)} 处超出容器")
    if gaps:
        min_gap = gaps[0].get("min_gap")
        suffix = f"（小于 {min_gap}px）" if min_gap is not None else ""
        parts.append(f"{len(gaps)} 处间距过小{suffix}")
    if scan_limited:
        parts.append("扫描已达上限")
    if not parts:
        parts.append(str(problems[0].get("reason") or "发现问题"))
    return "布局检查未通过：" + "；".join(parts)


def check_layout(
    page: Any,
    spec: dict,
    aliases: dict[str, Any],
    timeout_ms: int,
    watch: ApiWatch | None = None,
) -> None:
    from .flow import StepAssertion

    locator = find(page, spec["locator"], aliases)
    args = {
        "overlap": spec.get("overlap", True),
        "overflow": spec.get("overflow", True),
        "min_gap": spec.get("min_gap", 0),
        "ignore": spec.get("ignore") or [],
    }
    deadline = time.monotonic() + timeout_ms / 1000
    problems: list[dict] | None = None
    scan_limited = False

    while True:
        try:
            if locator.is_visible():
                result = locator.evaluate(LAYOUT_JS, args)
                if result is not None:
                    problems = result.get("problems") or []
                    scan_limited = bool(result.get("scan_limited"))
                    if not problems:
                        return
        except Exception as exc:
            # 浏览器被关闭时立即上抛；页面尚未渲染完的普通异常继续轮询。
            if type(exc).__name__ == "TargetClosedError":
                raise
        if watch is not None:
            watch.check()
        if time.monotonic() >= deadline:
            break
        time.sleep(POLL_INTERVAL)

    if not problems:
        problems = [{
            "kind": "missing_container",
            "reason": "检查容器未出现或不可见",
        }]
    raise StepAssertion(
        _summarize(problems, scan_limited),
        "无控件重叠、无超出容器、间距满足要求",
        f"{len(problems)} 个问题",
        {"layout_problems": problems, "scan_limited": scan_limited},
    )
