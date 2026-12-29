"""浏览器关键结果截图（证据图）：在截图上叠加标题、说明和编号高亮框。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .report import flow_evidence_dir, timestamp

OVERLAY_ID = "__lk-evidence-overlay"

_OVERLAY_JS_TEMPLATE = """
({title, desc, boxes}) => {
  const id = '__LK_OVERLAY_ID__';
  const old = document.getElementById(id);
  if (old) old.remove();
  const root = document.createElement('div');
  root.id = id;
  root.style.cssText = 'position:fixed;inset:0;z-index:2147483646;pointer-events:none;font-family:"Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif;color:#fff';
  const accents = ['#49decb', '#fecd59'];

  const footer = document.createElement('div');
  footer.style.cssText = 'position:absolute;left:0;right:0;bottom:0;background:#10243b;box-sizing:border-box;border-top:4px solid #21958c;padding:14px 30px 16px;display:flex;flex-direction:column;gap:10px';
  const heading = document.createElement('div');
  heading.textContent = title;
  heading.style.cssText = 'font-size:22px;line-height:32px;font-weight:700;letter-spacing:.5px;word-break:break-word';
  footer.appendChild(heading);
  if (desc) {
    const detail = document.createElement('div');
    detail.textContent = desc;
    detail.style.cssText = 'font-size:16px;line-height:26px;color:#cbdef2;word-break:break-word;white-space:pre-wrap';
    footer.appendChild(detail);
  }
  if (boxes.length) {
    const legend = document.createElement('div');
    legend.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px 26px;align-items:flex-start';
    footer.appendChild(legend);
    boxes.forEach((box, index) => {
      const color = accents[index % accents.length];
      const outline = document.createElement('div');
      outline.style.cssText = 'position:absolute;left:' + (box.x - 3) + 'px;top:' + (box.y - 3) + 'px;width:' + (box.width + 6) + 'px;height:' + (box.height + 6) + 'px;border:3px solid ' + color + ';border-radius:8px;box-sizing:border-box;box-shadow:0 0 1px #10243b';
      const badge = document.createElement('div');
      badge.textContent = String(index + 1);
      badge.style.cssText = 'position:absolute;right:-13px;top:-21px;width:28px;height:28px;border-radius:50%;background:' + color + ';color:#10243b;font-size:17px;font-weight:800;line-height:28px;text-align:center;box-shadow:0 1px 3px #0004';
      outline.appendChild(badge);
      root.appendChild(outline);

      const item = document.createElement('div');
      item.style.cssText = 'display:flex;align-items:flex-start;gap:9px;min-height:26px';
      const num = document.createElement('div');
      num.textContent = String(index + 1);
      num.style.cssText = 'flex:none;width:24px;height:24px;border-radius:50%;background:' + color + ';color:#10243b;font-size:15px;font-weight:800;line-height:24px;text-align:center;margin-top:1px';
      item.appendChild(num);
      const text = document.createElement('div');
      text.style.cssText = 'font-size:15px;line-height:24px;word-break:break-word';
      const label = document.createElement('span');
      label.textContent = box.label;
      label.style.cssText = 'font-weight:700;color:' + color;
      text.appendChild(label);
      if (box.desc) {
        const note = document.createElement('span');
        note.textContent = '  ' + box.desc;
        note.style.cssText = 'color:#fff';
        text.appendChild(note);
      }
      item.appendChild(text);
      legend.appendChild(item);
    });
  }
  root.appendChild(footer);
  document.body.appendChild(root);

  const vw = innerWidth;
  const vh = innerHeight;
  const footerTop = footer.getBoundingClientRect().top;
  for (let i = 0; i < boxes.length; i++) {
    const box = boxes[i];
    const name = box.label || ('高亮项 ' + (i + 1));
    if (box.x < 0 || box.y < 0 || box.x + box.width > vw || box.y + box.height > vh) {
      root.remove();
      return '标注目标不在视野内：' + name + '（先把目标滚到可见区域再截图）';
    }
    if (box.y + box.height > footerTop - 4) {
      root.remove();
      return '标注目标被底部说明条遮挡：' + name + '（把目标滚到页面上方再截图，或减少高亮项）';
    }
  }
  return null;
}
"""

_REMOVE_JS_TEMPLATE = """
() => {
  const el = document.getElementById('__LK_OVERLAY_ID__');
  if (el) el.remove();
}
"""

_OVERLAY_JS = _OVERLAY_JS_TEMPLATE.replace("__LK_OVERLAY_ID__", OVERLAY_ID)
_REMOVE_JS = _REMOVE_JS_TEMPLATE.replace("__LK_OVERLAY_ID__", OVERLAY_ID)

_SETTLE_JS = """
() => new Promise((resolve) => {
  const ready = document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve();
  let finite = [];
  try {
    if (document.getAnimations) {
      finite = document.getAnimations()
        .filter((a) => {
          try {
            if (a.playState !== 'running') return false;
            const timing = a.effect && a.effect.getComputedTiming ? a.effect.getComputedTiming() : null;
            return !timing || timing.iterations !== Infinity;
          } catch (e) { return false; }
        })
        .map((a) => a.finished.catch(() => null));
    }
  } catch (e) { finite = []; }
  const timeout = new Promise((r) => setTimeout(r, 1000));
  Promise.race([Promise.all([ready, ...finite]), timeout]).then(() => {
    requestAnimationFrame(() => requestAnimationFrame(() => resolve(true)));
  });
})
"""

_FRAME_JS = "() => new Promise((resolve) => requestAnimationFrame(() => resolve(true)))"

_BAD_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]+')
_SPACES = re.compile(r"\s+")


class EvidenceError(Exception):
    pass


def _file_stem(value: str) -> str:
    stem = _BAD_CHARS.sub("-", value).strip()
    stem = _SPACES.sub("-", stem).strip("-. ")
    return stem[:40] or "shot"


class EvidenceCollector:
    """一次流程运行的截图收集器：统一目录、编号和报告记录。"""

    def __init__(
        self,
        workspace: Path,
        flow_name: str,
        *,
        enabled: bool = True,
        carried: list[dict[str, str]] | None = None,
    ) -> None:
        self.workspace = workspace
        self.flow_name = flow_name
        self.enabled = enabled
        self.carried: list[dict[str, str]] = list(carried or [])
        self.fresh: list[dict[str, str]] = []
        self.directory: Path | None = None

    @property
    def shots(self) -> list[dict[str, str]]:
        """包含断点续跑带回的旧截图和本次新截的图，按产出顺序排列。"""
        return [*self.carried, *self.fresh]

    def _next_path(self, name: str) -> Path:
        if self.directory is None:
            root = flow_evidence_dir(self.workspace)
            stem = f"{self.flow_name}-{timestamp()}"
            out = root / stem
            index = 2
            while out.exists():
                out = root / f"{stem}-{index}"
                index += 1
            out.mkdir(parents=True)
            self.directory = out
        return self.directory / f"{len(self.fresh) + 1:02d}-{_file_stem(name)}.png"

    def capture(
        self,
        page: Any,
        *,
        title: str,
        desc: str = "",
        name: str | None = None,
        highlights: list[dict[str, Any]] | None = None,
        kind: str = "key",
    ) -> str | None:
        if not self.enabled:
            return None
        title = str(title or "").strip()
        if not title:
            raise EvidenceError("截图标题不能为空")
        desc = str(desc or "")
        try:
            page.evaluate(_SETTLE_JS)
        except Exception as exc:
            raise EvidenceError(f"等待页面稳定失败：{exc}") from exc
        boxes: list[dict[str, Any]] = []
        for item in highlights or []:
            locator = item["locator"]
            label = str(item.get("label") or "")
            detail = str(item.get("desc") or "")
            shown = label or "高亮项"
            try:
                count = locator.count()
            except Exception as exc:
                raise EvidenceError(f"标注目标无法定位：{shown}：{exc}") from exc
            if count == 0:
                raise EvidenceError(f"标注目标不存在：{shown}")
            try:
                box = locator.bounding_box()
            except Exception as exc:
                raise EvidenceError(f"标注目标无法测量：{shown}：{exc}") from exc
            if box is None or box["width"] <= 0 or box["height"] <= 0:
                raise EvidenceError(f"标注目标不可见：{shown}")
            boxes.append(
                {
                    "x": round(float(box["x"]), 2),
                    "y": round(float(box["y"]), 2),
                    "width": round(float(box["width"]), 2),
                    "height": round(float(box["height"]), 2),
                    "label": label,
                    "desc": detail,
                }
            )

        try:
            error = page.evaluate(
                _OVERLAY_JS, {"title": title, "desc": desc, "boxes": boxes}
            )
            if error:
                raise EvidenceError(str(error))
            page.evaluate(_FRAME_JS)
            path = self._next_path(name or title)
            page.screenshot(path=str(path), animations="disabled")
        finally:
            try:
                page.evaluate(_REMOVE_JS)
            except Exception:
                pass

        recorded = {"path": str(path), "title": title, "kind": kind}
        self.fresh.append(recorded)
        return str(path)
