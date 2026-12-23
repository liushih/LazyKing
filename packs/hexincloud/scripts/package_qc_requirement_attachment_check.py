"""T-16603 质检要求附件 API 往返验证（上传→保存→查询→移除）。"""

from __future__ import annotations

import json
import os
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from hexin_client import HexinClient


def tiny_png() -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def attachment_roundtrip(ctx) -> None:
    package_id = int(ctx.vars["package_id"])
    os.environ["HEXIN_BASE_URL"] = ctx.vars["BASE_URL"].rstrip("/") + "/dev-api"
    c = HexinClient()
    c.login(force=True)

    up = c.post_multipart("/resource/oss/upload", files={"file": ("qc_requirement.png", tiny_png(), "image/png")})
    if not up.ok or not (up.data or {}).get("ossId"):
        raise AssertionError(f"上传附件失败：code={up.code} msg={up.msg}")
    oss_id = up.data["ossId"]

    cur = c.get("/oms/packageQc/requirement", {"packageId": package_id})
    if not cur.ok:
        raise AssertionError(f"查询质检要求失败：code={cur.code} msg={cur.msg}")
    data = cur.data or {}
    payload = {
        "packageId": package_id,
        "needQc": True,
        "inspectionCategory": "pkg_normal",
        "execution": data.get("execution") or "full_inspection",
        "rate": data.get("rate"),
        "remark": data.get("remark") or "T-16603 附件联调",
        "fileIds": [str(oss_id)],
        "transferred": False,
        "shortage": False,
    }
    saved = c.post("/oms/packageQc/requirement", payload)
    if not saved.ok:
        raise AssertionError(f"保存附件失败：code={saved.code} msg={saved.msg}")

    after = c.get("/oms/packageQc/requirement", {"packageId": package_id})
    files = (after.data or {}).get("files") or []
    if not any(f.get("ossId") == oss_id for f in files):
        raise AssertionError(f"保存后未查到附件：{json.dumps(after.data, ensure_ascii=False)[:400]}")

    payload["fileIds"] = []
    removed = c.post("/oms/packageQc/requirement", payload)
    if not removed.ok:
        raise AssertionError(f"移除附件失败：code={removed.code} msg={removed.msg}")
    final = c.get("/oms/packageQc/requirement", {"packageId": package_id})
    if (final.data or {}).get("files"):
        raise AssertionError(f"移除后附件仍在：{json.dumps(final.data, ensure_ascii=False)[:400]}")
