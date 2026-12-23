"""项目身份、路径解析与测试资产包管理命令行入口。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from runtime import config  # noqa: E402
from runtime.pack import PackError, import_pack, pack_all, pack_assets  # noqa: E402
from runtime.project import ProjectError, list_packs, resolve_project  # noqa: E402


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="查看项目身份、管理路径与测试资产包")
    sub = parser.add_subparsers(dest="cmd", required=True)

    show = sub.add_parser("show", help="显示当前项目的 key 与路径")
    show.add_argument("--json", action="store_true")
    show.add_argument("--project", default=None)

    set_dir = sub.add_parser("set-assets-dir", help="配置测试资产包根目录")
    set_dir.add_argument("path")

    list_cmd = sub.add_parser("list", help="列出已配置目录下的项目包")
    list_cmd.add_argument("--json", action="store_true")
    list_cmd.add_argument("--assets-dir", default=None)

    pack = sub.add_parser("pack", help="把当前项目或全部项目共享资产打包成 zip")
    pack.add_argument("--project", default=None)
    pack.add_argument("--all", action="store_true", help="打包资产目录下全部项目包")
    pack.add_argument("--output", default=None)

    import_cmd = sub.add_parser("import-pack", help="导入别人分享的项目资产包")
    import_cmd.add_argument("archive")
    import_cmd.add_argument("--assets-dir", default=None)
    import_cmd.add_argument("--replace", action="store_true")
    return parser


def _cmd_show(args: argparse.Namespace) -> int:
    try:
        project = resolve_project(args.project)
    except config.ConfigError as exc:
        print(f"[配置] {exc}")
        return 2
    except OSError as exc:
        print(f"[错误] {exc}")
        return 2
    manifest = project.assets / "pack.yaml"
    if args.json:
        payload = {
            "key": project.key,
            "root": str(project.root),
            "assets": str(project.assets),
            "local": str(project.local),
            "workspace": str(project.workspace),
            "assets_exists": project.assets.is_dir(),
            "assets_source": project.assets_source,
            "pack_manifest": str(manifest) if manifest.is_file() else None,
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"key: {project.key}")
        print(f"root: {project.root}")
        print(f"assets: {project.assets} ({project.assets_source})")
        print(f"local: {project.local}")
        print(f"workspace: {project.workspace}")
        if manifest.is_file():
            print(f"pack: {manifest}")
    return 0


def _cmd_set_assets_dir(args: argparse.Namespace) -> int:
    try:
        path = config.set_assets_dir(args.path)
        path.mkdir(parents=True, exist_ok=True)
    except config.ConfigError as exc:
        print(f"[配置] {exc}")
        return 2
    except OSError as exc:
        print(f"[错误] {exc}")
        return 2
    print(f"assets_dir: {path}")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    try:
        root = Path(args.assets_dir).expanduser().resolve() if args.assets_dir else config.assets_root()
        packs = list_packs(root)
        home = config.data_home().resolve()
    except config.ConfigError as exc:
        print(f"[配置] {exc}")
        return 2
    except OSError as exc:
        print(f"[错误] {exc}")
        return 2
    if args.json:
        payload = []
        for item in packs:
            if item.get("error") is not None:
                payload.append(
                    {
                        "key": None,
                        "name": "",
                        "path": item["path"],
                        "remotes": [],
                        "local": None,
                        "local_exists": False,
                        "error": item["error"],
                    }
                )
                continue
            local = home.joinpath("projects", *item["key"].split("/"))
            payload.append(
                {
                    "key": item["key"],
                    "name": item["name"],
                    "path": item["path"],
                    "remotes": item["remotes"],
                    "local": str(local),
                    "local_exists": local.is_dir(),
                }
            )
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif not packs:
        print(f"未找到项目包：{root}（每个项目目录需包含 pack.yaml）")
    else:
        for item in packs:
            if item.get("error") is not None:
                print(f"[无效] {item['path']}")
                print(f"  原因: {item['error']}")
                continue
            remotes = "、".join(item["remotes"]) if item["remotes"] else "未声明"
            print(f"{item['key']}  {item['name']}")
            print(f"  path: {item['path']}")
            print(f"  remotes: {remotes}")
    return 0


def _cmd_pack(args: argparse.Namespace) -> int:
    if args.all and args.project:
        print("[参数] --all 不能与 --project 同时使用")
        return 2
    try:
        if args.all:
            output = Path(args.output) if args.output else Path.cwd() / "data-tools-packs.zip"
            result = pack_all(config.assets_root(), output)
            keys = "、".join(result["keys"])
            print(
                f"已打包：{result['output']}（{keys}；{result['files']} 个文件，"
                f"跳过 {result['skipped']} 个个人/运行文件）"
            )
            return 0
        project = resolve_project(args.project)
        output = Path(args.output) if args.output else Path.cwd() / (
            project.key.replace("/", "-") + "-test-assets.zip"
        )
        result = pack_assets(project.assets, output)
    except (config.ConfigError, PackError, OSError) as exc:
        print(f"[错误] {exc}")
        return 2
    print(
        f"已打包：{result['output']}（{result['key']}；{result['files']} 个文件，"
        f"跳过 {result['skipped']} 个个人/运行文件）"
    )
    return 0


def _cmd_import_pack(args: argparse.Namespace) -> int:
    try:
        root = Path(args.assets_dir).expanduser().resolve() if args.assets_dir else config.assets_root()
    except config.ConfigError as exc:
        print(f"[配置] {exc}")
        return 2
    except OSError as exc:
        print(f"[错误] {exc}")
        return 2
    try:
        dest = import_pack(Path(args.archive), root, replace=args.replace)
    except (PackError, OSError) as exc:
        print(f"[错误] {exc}")
        return 2
    print(f"已导入：{dest}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    handlers = {
        "show": _cmd_show,
        "set-assets-dir": _cmd_set_assets_dir,
        "list": _cmd_list,
        "pack": _cmd_pack,
        "import-pack": _cmd_import_pack,
    }
    return handlers[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
