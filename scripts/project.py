"""项目身份与路径解析命令行入口。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from runtime.project import ProjectError, resolve_project  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="查看当前项目身份与路径")
    sub = parser.add_subparsers(dest="cmd", required=True)
    show = sub.add_parser("show", help="显示当前项目的 key 与路径")
    show.add_argument("--json", action="store_true")
    show.add_argument("--project", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.cmd != "show":
        return 2
    try:
        project = resolve_project(args.project)
    except ProjectError as exc:
        print(f"[配置] {exc}")
        return 2
    if args.json:
        payload = {
            "key": project.key,
            "root": str(project.root),
            "assets": str(project.assets),
            "local": str(project.local),
            "workspace": str(project.workspace),
            "assets_exists": project.assets.is_dir(),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"key: {project.key}")
        print(f"root: {project.root}")
        print(f"assets: {project.assets}")
        print(f"local: {project.local}")
        print(f"workspace: {project.workspace}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
