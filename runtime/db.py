"""数据库连接与 SQL 执行。

支持 PostgreSQL、MySQL 与 Doris（MySQL 协议）；占位符都用 %(name)s。
"""

from __future__ import annotations

import psycopg
import pymysql

DB_TYPES = ("postgres", "mysql", "doris")
MYSQL_READ_ONLY_INIT = "SET SESSION TRANSACTION READ ONLY"
READ_ONLY_KEYWORDS = ("SELECT", "SHOW", "DESC", "DESCRIBE", "EXPLAIN", "WITH")


class DbError(Exception):
    pass


def connect(
    env: dict[str, str],
    prefix: str,
    database: str,
    *,
    read_only: bool = False,
    db_type: str = "postgres",
):
    if db_type not in DB_TYPES:
        raise DbError(f"不支持的数据库类型 {db_type}，可选：{'、'.join(DB_TYPES)}")

    keys = {
        "host": f"{prefix}_HOST",
        "port": f"{prefix}_PORT",
        "user": f"{prefix}_USER",
        "password": f"{prefix}_PASSWORD",
    }
    missing = [name for name in keys.values() if not env.get(name)]
    if missing:
        raise DbError(f"{', '.join(missing)} 未配置")

    common = {
        "host": env[keys["host"]],
        "port": int(env[keys["port"]]),
        "user": env[keys["user"]],
        "password": env[keys["password"]],
        "connect_timeout": 10,
    }

    if db_type == "postgres":
        kwargs = {**common, "dbname": database}
        if read_only:
            kwargs["options"] = "-c default_transaction_read_only=on"
        return psycopg.connect(**kwargs)

    kwargs = {
        **common,
        "database": database,
        "charset": "utf8mb4",
        "autocommit": db_type == "doris",
    }
    if db_type == "mysql" and read_only:
        kwargs["init_command"] = MYSQL_READ_ONLY_INIT
    return pymysql.connect(**kwargs)


def _split_statements(sql: str) -> list[str]:
    """按引号与注释之外的 ; 拆分语句，保留原始片段供关键字检查。"""
    statements: list[str] = []
    buf: list[str] = []
    index = 0
    length = len(sql)
    quote: str | None = None
    while index < length:
        ch = sql[index]
        nxt = sql[index + 1] if index + 1 < length else ""
        if quote:
            buf.append(ch)
            if ch == "\\" and quote in ("'", '"') and index + 1 < length:
                buf.append(nxt)
                index += 2
                continue
            if ch == quote:
                if nxt == quote:
                    buf.append(nxt)
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if ch in ("'", '"', "`"):
            quote = ch
            buf.append(ch)
            index += 1
            continue
        if ch == "-" and nxt == "-":
            end = sql.find("\n", index)
            if end == -1:
                break
            index = end + 1
            continue
        if ch == "#":
            end = sql.find("\n", index)
            if end == -1:
                break
            index = end + 1
            continue
        if ch == "/" and nxt == "*":
            end = sql.find("*/", index + 2)
            if end == -1:
                break
            index = end + 2
            continue
        if ch == ";":
            statements.append("".join(buf))
            buf = []
            index += 1
            continue
        buf.append(ch)
        index += 1
    statements.append("".join(buf))
    return [item.strip() for item in statements if item.strip()]


def check_read_only_sql(sql: str) -> None:
    """Doris 只读模式：只允许单条或多条只读语句（SELECT/SHOW/DESC/EXPLAIN/WITH）。"""
    statements = _split_statements(sql or "")
    if not statements:
        raise DbError("SQL 不能为空")
    for statement in statements:
        head = statement.lstrip(" \t\r\n(")
        if head.startswith("/*"):
            end = head.find("*/")
            if end != -1:
                head = head[end + 2 :].lstrip()
        first = head.split(None, 1)[0] if head else ""
        word = first.strip("(),").upper()
        if word not in READ_ONLY_KEYWORDS:
            raise DbError(
                f"Doris 只读模式只允许 {'/'.join(READ_ONLY_KEYWORDS)} 语句，"
                f"拒绝执行：{word or statement[:20]}；写操作请确认环境后加 --commit"
            )


def execute(conn, sql: str, params=None) -> tuple[list[tuple], int]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        rows = cur.fetchall() if cur.description else []
        return rows, cur.rowcount
