"""本地数据目录与 .env 解析。"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any

import yaml


class ConfigError(Exception):
    pass


_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_FULL_VAR = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


def substitute(value: Any, env: dict[str, Any]) -> Any:
    if isinstance(value, str):
        whole = _FULL_VAR.fullmatch(value)
        if whole:
            key = whole.group(1)
            if key not in env:
                raise ConfigError(f"未定义变量 {key}")
            return env[key]

        def repl(match: re.Match[str]) -> str:
            key = match.group(1)
            if key not in env:
                raise ConfigError(f"未定义变量 {key}")
            raw = env[key]
            if not isinstance(raw, str):
                raise ConfigError(f"变量 {key} 不是字符串，不能嵌入字符串")
            return raw

        return _VAR.sub(repl, value)
    if isinstance(value, dict):
        return {k: substitute(v, env) for k, v in value.items()}
    if isinstance(value, list):
        return [substitute(v, env) for v in value]
    return value


def tool_root() -> Path:
    """LazyKing 工具仓库根目录（runtime/ 的上一级）。"""
    return Path(__file__).resolve().parents[1]


def data_home() -> Path:
    """本机私有根目录：DATA_TOOLS_HOME 优先，默认 <工具仓库>/.local（不进 git）。"""
    env = os.getenv("DATA_TOOLS_HOME")
    if env:
        return Path(env)
    return tool_root() / ".local"


def global_config_path() -> Path:
    return data_home() / "config.yaml"


def load_global_config() -> dict[str, Any]:
    path = global_config_path()
    if not path.exists():
        return {}
    if not path.is_file():
        raise ConfigError(f"全局配置不是文件：{path}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"全局配置无法读取或不是 UTF-8：{path}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"全局配置不是合法 YAML：{path}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"全局配置顶层必须是映射：{path}")
    return data


def save_global_config(data: dict[str, Any]) -> Path:
    path = global_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            yaml.safe_dump(data, handle, allow_unicode=True, sort_keys=False)
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise
    return path


def assets_root() -> Path:
    """测试资产包根目录：DATA_TOOLS_ASSETS_DIR > config.yaml 的 assets_dir > <工具仓库>/packs。"""
    env = os.getenv("DATA_TOOLS_ASSETS_DIR")
    if env and env.strip():
        return Path(env).expanduser().resolve()
    raw = load_global_config().get("assets_dir")
    if isinstance(raw, str) and raw.strip():
        return Path(raw).expanduser().resolve()
    return tool_root() / "packs"


def set_assets_dir(value: str | Path) -> Path:
    path = Path(value).expanduser().resolve()
    data = load_global_config()
    data["assets_dir"] = str(path)
    save_global_config(data)
    return path


def load_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f".env 无法读取或不是 UTF-8：{path}") from exc
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip()
    return values


def load_values(project_dir: Path) -> dict[str, Any]:
    """读取个人值：personal.yaml 提供非敏感值，.env 覆盖同名键。"""
    base = Path(project_dir)
    values: dict[str, Any] = {}
    personal = base / "personal.yaml"
    if personal.exists():
        try:
            text = personal.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigError(f"personal.yaml 无法读取或不是 UTF-8：{personal}") from exc
        try:
            data = yaml.safe_load(text) or {}
        except yaml.YAMLError as exc:
            raise ConfigError(f"personal.yaml 不是合法 YAML：{personal}") from exc
        if not isinstance(data, dict):
            raise ConfigError(f"personal.yaml 顶层必须是映射：{personal}")
        values.update(data)
    values.update(load_env(base / ".env"))
    return values


def write_env_key(path: Path, key: str, value: str) -> None:
    """按 KEY= 覆盖或追加，保留其他行；POSIX 下把文件权限设为 0600。"""
    path = Path(path)
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    entry = f"{key}={value}"
    replaced = False
    out: list[str] = []
    for line in lines:
        if "=" in line and line.split("=", 1)[0].strip() == key:
            if not replaced:
                out.append(entry)
                replaced = True
            continue
        out.append(line)
    if not replaced:
        out.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    if os.name == "posix":
        path.chmod(0o600)
