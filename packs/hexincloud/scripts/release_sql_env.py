"""按环境执行发布 SQL / 只读查询：从各 checkout 的 .env 读取连接串。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import psycopg

import sys as _sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))
from _project_paths import env_file

ENV_FILE = env_file()
ENV_FILES = {name: ENV_FILE for name in ("dev", "test", "uat")}
PREFIX = {"dev": "DEV", "test": "TEST", "uat": "UAT"}


def values(path: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def connect(env: str, dbname: str):
    v = values(ENV_FILES[env])
    p = PREFIX[env]
    return psycopg.connect(
        host=v[f"{p}_HOST"], port=v[f"{p}_PORT"],
        user=v[f"{p}_USER"], password=v[f"{p}_PASSWORD"],
        dbname=dbname, autocommit=True, connect_timeout=10,
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env", required=True, choices=list(ENV_FILES))
    ap.add_argument("--db", default="hexin_wms")
    ap.add_argument("--sql", default=None)
    ap.add_argument("--file", help="执行文件内容（多语句）")
    args = ap.parse_args()

    with connect(args.env, args.db) as conn:
        with conn.cursor() as cur:
            if args.file:
                cur.execute(Path(args.file).read_text(encoding="utf-8"))
                print(f"[{args.env}] 执行 {args.file} 完成")
            else:
                cur.execute(args.sql)
                try:
                    rows = cur.fetchall()
                except psycopg.ProgrammingError:
                    rows = []
                for r in rows:
                    print(f"[{args.env}]", r)


if __name__ == "__main__":
    main()
