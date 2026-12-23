"""按环境执行发布 SQL 文件（多语句、含 DO $$ 块）。

用法：python run_release_sql.py --env test script/sql/releases/.../xx.sql [...]
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import psycopg
from psycopg import ClientCursor

import sys as _sys
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))
from _project_paths import env_file

ENV_FILE = env_file()


def env_values() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip()
    return values


def db_for(path: Path) -> str:
    head = "".join(path.read_text(encoding="utf-8").splitlines(True)[:3])
    for name in ("hexin_wms", "hexin_oms", "hexin_masterdata"):
        if f"执行模块：{name}" in head:
            return name
    text = str(path).replace("\\", "/")
    if "/masterdata/" in text:
        return "hexin_masterdata"
    if "/oms/" in text:
        return "hexin_oms"
    return "hexin_wms"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", required=True, choices=["test", "uat"])
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()

    prefix = "TEST" if args.env == "test" else "UAT"
    values = env_values()
    host, port = values[f"{prefix}_HOST"], values[f"{prefix}_PORT"]
    user, password = values[f"{prefix}_USER"], values[f"{prefix}_PASSWORD"]

    for raw in args.files:
        path = Path(raw)
        db = db_for(path)
        sql = path.read_text(encoding="utf-8")
        with psycopg.connect(host=host, port=port, user=user, password=password,
                             dbname=db, autocommit=True, connect_timeout=10) as conn:
            with ClientCursor(conn) as cur:
                cur.execute("SET lock_timeout = '15s'")
                cur.execute("SET statement_timeout = '300s'")
                try:
                    cur.execute(sql)
                except Exception as exc:  # noqa: BLE001
                    print(f"[FAIL] {args.env} {db} {path.name}: {exc}")
                    raise
        print(f"[OK] {args.env} {db} {path}")


if __name__ == "__main__":
    main()
