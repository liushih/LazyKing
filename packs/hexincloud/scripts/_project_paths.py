"""项目路径解析：共享资产可在仓库 .data-tools/，也可在外部测试资产包（pack.yaml）。"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
ASSETS_DIR = _SCRIPTS_DIR.parent
SCRIPTS_DIR = _SCRIPTS_DIR
# 旧布局下是仓库根目录；外部资产包下用于兜底查找 pack.yaml
REPO_ROOT = ASSETS_DIR.parent


@lru_cache(maxsize=1)
def data_home() -> Path:
    raw = os.environ.get("DATA_TOOLS_HOME")
    if raw:
        return Path(raw)
    return Path.home() / ".data-tools"


@lru_cache(maxsize=1)
def tools_dir() -> Path:
    raw = os.environ.get("DATA_TOOLS_DIR")
    if raw:
        return Path(raw)
    config = data_home() / "config.yaml"
    if config.is_file():
        for line in config.read_text(encoding="utf-8", errors="ignore").splitlines():
            stripped = line.strip()
            if stripped.startswith("tools_dir:"):
                value = stripped.split(":", 1)[1].strip().strip("'\"")
                if value:
                    return Path(value)
    raise RuntimeError("未找到 data-tools 工具目录：请设置 DATA_TOOLS_DIR 或在 ~/.data-tools/config.yaml 配置 tools_dir")


def ensure_toolkit_path() -> Path:
    tools = tools_dir()
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    return tools


@lru_cache(maxsize=1)
def project():
    ensure_toolkit_path()
    from runtime.project import ProjectError, resolve_project

    # 优先按当前工作目录解析：在业务仓库里运行时，工作区与 browser flow 的 ctx 保持一致
    try:
        return resolve_project(cwd=Path.cwd())
    except ProjectError:
        if (ASSETS_DIR / "pack.yaml").is_file():
            return resolve_project(cwd=ASSETS_DIR)
        return resolve_project(cwd=REPO_ROOT)


def repo_root() -> Path:
    return project().root


def local_dir() -> Path:
    return project().local


def workspace_dir() -> Path:
    return project().workspace


def env_file() -> Path:
    return local_dir() / ".env"


def token_file(name: str = ".token.json") -> Path:
    return local_dir() / name


def toolkit_python() -> Path:
    tools = tools_dir()
    for rel in (Path(".venv") / "Scripts" / "python.exe", Path(".venv") / "bin" / "python"):
        candidate = tools / rel
        if candidate.is_file():
            return candidate
    return Path(sys.executable)


def query_script() -> Path:
    return tools_dir() / "scripts" / "query.py"


def workspace_scripts_dir() -> Path:
    path = workspace_dir() / "scripts"
    path.mkdir(parents=True, exist_ok=True)
    return path
