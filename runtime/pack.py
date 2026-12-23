"""测试资产包的打包、校验与导入。"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from .project import PACK_FILE, ProjectError, load_pack_manifest

_BROWSER_RUNTIME_DIRS = {
    "profiles",
    "reports",
    "artifacts",
    "probes",
    "state",
    "traces",
    "evidence",
}
_STATE_NAME = re.compile(r"(?:^|_)state(?:_[^/]*)?\.json$", re.IGNORECASE)


class PackError(Exception):
    pass


def _is_forbidden_file(rel: PurePosixPath) -> bool:
    name = rel.name
    lower = name.lower()
    if lower == ".env":
        return True
    if lower.startswith(".env.") and lower != ".env.example":
        return True
    if lower == "personal.yaml":
        return True
    if lower.startswith(".token") and lower.endswith(".json"):
        return True
    if lower in {"ledger.csv", "state.json"}:
        return True
    if _STATE_NAME.search(lower):
        return True
    if lower.endswith(".pyc") or lower.endswith(".log"):
        return True
    return False


def is_shared_pack_path(rel: PurePosixPath) -> bool:
    parts = rel.parts
    if not parts:
        return False
    if any(part in {"__pycache__", ".tmp", ".git", ".venv"} for part in parts):
        return False
    if any(part in {"reports", "profiles"} for part in parts[:-1]):
        return False
    if "browser" in parts[:-1]:
        index = parts.index("browser")
        if index + 1 < len(parts) - 1 and parts[index + 1] in _BROWSER_RUNTIME_DIRS:
            return False
    if _is_forbidden_file(rel):
        return False
    return True


def pack_assets(assets: Path, output: Path) -> dict:
    assets = Path(assets).resolve()
    try:
        manifest = load_pack_manifest(assets)
    except ProjectError as exc:
        raise PackError(str(exc)) from exc
    output = Path(output).expanduser().resolve()
    if output.exists() and output.is_dir():
        raise PackError(f"输出路径是目录，请指定 zip 文件：{output}")
    output.parent.mkdir(parents=True, exist_ok=True)

    members: list[tuple[str, Path]] = []
    skipped = 0
    for path in sorted(assets.rglob("*"), key=lambda item: item.as_posix()):
        if not path.is_file() or path.is_symlink():
            continue
        if path.resolve() == output:
            continue
        rel = PurePosixPath(path.relative_to(assets).as_posix())
        if not is_shared_pack_path(rel):
            skipped += 1
            continue
        members.append((rel.as_posix(), path))

    fd = None
    tmp_path: Path | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{output.stem}.", suffix=".zip.tmp", dir=str(output.parent)
        )
        tmp_path = Path(tmp_name)
        with os.fdopen(fd, "wb") as handle:
            fd = None
            with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for arcname, path in members:
                    archive.write(path, arcname=f"{manifest['key']}/{arcname}")
        os.replace(tmp_path, output)
        tmp_path = None
    except OSError as exc:
        raise PackError(f"打包失败：{exc}") from exc
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_path is not None:
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return {
        "output": str(output),
        "key": manifest["key"],
        "files": len(members),
        "skipped": skipped,
    }


def _safe_member_path(name: str) -> PurePosixPath:
    if not name or "\x00" in name or "\\" in name:
        raise PackError(f"压缩包包含非法路径：{name!r}")
    rel = PurePosixPath(name)
    if rel.is_absolute() or any(part in {"", ".", ".."} for part in rel.parts):
        raise PackError(f"压缩包包含非法路径：{name!r}")
    if any(":" in part for part in rel.parts):
        raise PackError(f"压缩包包含非法路径：{name!r}")
    return rel


def import_pack(archive: Path, assets_root: Path, *, replace: bool = False) -> Path:
    archive = Path(archive).expanduser().resolve()
    if not archive.is_file():
        raise PackError(f"找不到资产包压缩文件：{archive}")
    assets_root = Path(assets_root).expanduser().resolve()
    assets_root.mkdir(parents=True, exist_ok=True)
    temp_dir = Path(tempfile.mkdtemp(prefix=".pack-import-", dir=str(assets_root)))
    moved = False
    try:
        with zipfile.ZipFile(archive, "r") as zf:
            entries: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
            for info in zf.infolist():
                rel = _safe_member_path(info.filename)
                if info.is_dir():
                    continue
                entries.append((info, rel))
            if not entries:
                raise PackError(f"压缩包为空，缺少 {PACK_FILE}")
            prefix_parts: tuple[str, ...] = ()
            if not any(rel.as_posix() == PACK_FILE for _, rel in entries):
                candidates = sorted(
                    {rel.parent for _, rel in entries if rel.name == PACK_FILE},
                    key=lambda item: item.as_posix(),
                )
                if not candidates:
                    raise PackError(
                        f"压缩包缺少 {PACK_FILE}，请使用 scripts/project.py pack 生成"
                    )
                if len(candidates) > 1:
                    raise PackError(f"压缩包包含多个 {PACK_FILE}，请只打包一个项目")
                candidate = candidates[0]
                if not candidate.parts:
                    raise PackError(f"压缩包缺少 {PACK_FILE}")
                prefix_parts = candidate.parts
                for _, rel in entries:
                    if rel.parts[: len(prefix_parts)] != prefix_parts or len(rel.parts) <= len(prefix_parts):
                        raise PackError("压缩包必须只包含一个项目包目录")
            files: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
            for info, rel in entries:
                stripped = (
                    PurePosixPath(*rel.parts[len(prefix_parts):])
                    if prefix_parts
                    else rel
                )
                if not is_shared_pack_path(stripped):
                    raise PackError(f"压缩包包含个人或运行文件，已拒绝导入：{info.filename}")
                files.append((info, stripped))
            if not any(rel.as_posix() == PACK_FILE for _, rel in files):
                raise PackError(f"压缩包缺少 {PACK_FILE}")
            for info, rel in files:
                target = temp_dir.joinpath(*rel.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
        try:
            manifest = load_pack_manifest(temp_dir)
        except ProjectError as exc:
            raise PackError(str(exc)) from exc
        dest = assets_root.joinpath(*manifest["key"].split("/"))
        if dest.exists():
            if not dest.is_dir() or any(dest.iterdir()):
                if not replace:
                    raise PackError(f"目标项目包已存在：{dest}；如确认覆盖请加 --replace")
                if dest.is_dir():
                    shutil.rmtree(dest)
                else:
                    dest.unlink()
            else:
                dest.rmdir()
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(temp_dir), str(dest))
        moved = True
        return dest
    except zipfile.BadZipFile as exc:
        raise PackError(f"不是合法的 zip 压缩包：{archive}") from exc
    finally:
        if not moved and temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)
