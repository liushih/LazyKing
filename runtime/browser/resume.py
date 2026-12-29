"""浏览器流程断点续跑的状态文件。

只保存步骤产出的业务变量，不保存日志里的密钥；流程文件、输入或环境变化后断点自动失效。
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

_SECRET_HINTS = ("password", "passwd", "secret", "token", "credential")
_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def _fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def flow_fingerprint(path: Path) -> str:
    try:
        return _fingerprint(Path(path).read_text(encoding="utf-8"))
    except OSError:
        return ""


def seed_fingerprint(values: dict[str, str]) -> str:
    payload = json.dumps(sorted(values.items()), ensure_ascii=False)
    return _fingerprint(payload)


def state_path(workspace: Path, env: str, flow: str) -> Path:
    name = _UNSAFE.sub("_", f"{env}-{flow}")
    return Path(workspace) / "browser" / "state" / f"{name}.json"


def _is_secret(key: str) -> bool:
    lowered = key.lower()
    return any(hint in lowered for hint in _SECRET_HINTS)


def save_state(
    path: Path,
    *,
    flow_hash: str,
    seed_hash: str,
    env: str,
    completed: int,
    produced: dict[str, str],
    screenshots: list[dict[str, str]] | None = None,
) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "flow_hash": flow_hash,
        "seed_hash": seed_hash,
        "env": env,
        "completed": int(completed),
        "produced": {
            str(key): str(value)
            for key, value in produced.items()
            if not _is_secret(str(key))
        },
    }
    cleaned_shots = [
        {
            "path": str(item.get("path", "")),
            "title": str(item.get("title", "")),
            "kind": str(item.get("kind", "key")),
        }
        for item in (screenshots or [])
        if isinstance(item, dict)
    ]
    if cleaned_shots:
        payload["screenshots"] = cleaned_shots
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_state(
    path: Path,
    *,
    flow_hash: str,
    seed_hash: str,
    env: str,
    step_count: int,
) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("version") != 1:
        return None
    if (
        data.get("flow_hash") != flow_hash
        or data.get("seed_hash") != seed_hash
        or data.get("env") != env
    ):
        return None
    completed = data.get("completed")
    if not isinstance(completed, int) or completed <= 0 or completed >= step_count:
        return None
    produced = data.get("produced")
    if not isinstance(produced, dict) or not all(
        isinstance(key, str) and isinstance(value, str)
        for key, value in produced.items()
    ):
        return None
    state = {"completed": completed, "produced": dict(produced)}
    screenshots = data.get("screenshots")
    if isinstance(screenshots, list):
        shots = [
            item
            for item in screenshots
            if isinstance(item, dict)
            and all(isinstance(item.get(key), str) for key in ("path", "title", "kind"))
        ]
        if shots:
            state["screenshots"] = [dict(item) for item in shots]
    return state


def clear_state(path: Path) -> None:
    try:
        Path(path).unlink()
    except OSError:
        pass
