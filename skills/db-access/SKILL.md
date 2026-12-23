---
name: db-access
description: >-
  用自然语言查询或修改 PostgreSQL / MySQL / Doris 数据库、Redis、MongoDB。用户说「查一下」「连 dev 库」
  「把 X 改成 Y」「看下 redis 的 key」「查 mongo 里的日志」时使用。
  写操作前回显环境与命令，回显不阻塞执行。
---

# 数据库访问

## 适用场景

- SQL：查、查一下、连、SQL、select、count
- MySQL：适配层环境写了 `db_type: mysql` 时，`query.py` 自动连 MySQL，命令与 PostgreSQL 相同
- Doris：适配层环境写了 `db_type: doris` 时走 MySQL 协议连 Doris FE，默认只读只允许 SELECT/SHOW/DESC/EXPLAIN/WITH；写操作加 `--commit`（仅 dev/test）
- 修改数据：改、更新、删除、insert、update、delete
- 改结构：建表、加字段、alter、drop table（执行时带上 `--commit`）
- Redis：缓存、key、redis、hash、GET/SET
- MongoDB：mongo、集合、文档、find、aggregate

## 第 0 步：环境检查

1. 解析 `<TOOLS_DIR>`：安装时已替换为实际路径就直接用；仍是字面占位符时（插件市场/Codex 全局块），按 `DATA_TOOLS_DIR` 环境变量 > `<TOOLS_DIR>/.local/config.yaml` 的 `tools_dir` 解析；仍找不到就提示先运行 LazyKing 的 `setup.ps1`，不向上查找 `data-tools/`。
2. 解释器优先 `<TOOLS_DIR>/.venv/Scripts/python.exe`（Windows）或 `<TOOLS_DIR>/.venv/bin/python`（POSIX）。
3. 没有 venv 时检查 `py -3.11 --version` / `py -3 --version` / `python --version` / `python3 --version`，要求 Python 3.11+。
4. 都没有或版本过低：提示用户到 https://www.python.org/downloads/ 下载安装 Python 3.11+，勾选 Add to PATH；停止，不代装。
5. 有 Python 但没 venv：运行 `<TOOLS_DIR>/bootstrap.ps1`（不再创建项目目录）。
6. 运行 `<TOOLS_DIR>/update.ps1 -CheckOnly -Quiet`；有新版本按现有话术询问是否更新；更新只刷新全局工具，不提交任何业务仓库文件。
7. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" show --json` 取得 `key`、`assets`、`local`、`workspace`；失败按报错引导（不在 git 仓库/缺 remote 用 `--project <key>` 或补 remote）。

## 前置检查

0. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/config.py" check --capability adapter`。有缺失时用 `project-setup` 补齐；不现场猜个人值，不修改共享 yaml；密钥只提示用户在自己的终端运行 `set-secret`。

1. 读 `<assets>/adapter.yaml` 的 `envs.<环境>` 与 `<local>/.env`
2. 确认目标环境（dev / test / prod）；用户未说明时问一次
3. 确认存储类型（PostgreSQL / MySQL / Doris / Redis / MongoDB）；用户说法不明确时问一次
4. 写操作前回显：环境、库或集合、命令、预计影响范围

## 路径

`<TOOLS_DIR>` 按第 0 步解析。`<assets>`、`<local>`、`<workspace>` 由第 0 步 `project.py show --json` 得到：`<assets>` 是当前项目的共享资产目录（`project.py show --json` 的 `assets`；外部资产包或旧布局 `.data-tools/`）；`<local>` 是本机私有目录 `<TOOLS_DIR>/.local/projects/<key>/`（`personal.yaml`、`.env`）；`<workspace>` 是本机工作副本运行目录。

## 执行

**PostgreSQL**

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/query.py" --env dev --sql "select status from wms_order where external_order_no = %(no)s" --param no=<单号>
```

同一环境的其他库用 `--db` 指定，例如 `--db hexin_masterdata`。dev、test 允许全部 SQL（查询、插入、更新、删除、建表改表），但必须加 `--commit`：不加时连接是只读的，写语句会被服务器直接拒绝，不是静默丢弃。prod 拒绝 `--commit`。

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/query.py" --env dev --db hexin_masterdata --sql "create table tmp_order (id bigserial primary key)" --commit
```

多条语句或直接跑脚本文件，用 `query.py --file`。不加 `--commit` 时仍只读；prod 不能加 `--commit`：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/query.py" --env dev --db hexin_masterdata --file path/to/script.sql --commit
```

**MySQL**

适配层 `envs.<环境>` 写 `db_type: mysql`（不写时是 `postgres`），连接键名不变，仍是
`db_prefix` 拼出的 `<prefix>_HOST` / `_PORT` / `_USER` / `_PASSWORD`，库名取 `database`。
命令、`%(name)s` 占位符、`--param`、`--file`、`--commit` 都与 PostgreSQL 相同：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/query.py" --env dev --sql "select status from t where no = %(no)s" --param no=<单号>
```

不加 `--commit` 时会话以只读事务打开，写语句会被服务器拒绝；prod 拒绝 `--commit`。

**Doris**

适配层 `envs.<环境>` 写 `db_type: doris`，连接键名与 MySQL 相同（FE 查询端口，常见 9030），走 MySQL 协议。不加 `--commit` 时由工具做 SQL 只读校验，只允许 `SELECT` / `SHOW` / `DESC` / `DESCRIBE` / `EXPLAIN` / `WITH`（支持分号分隔的多条只读语句），其余语句在连接前直接拒绝。Doris 的 DML/DDL 自动提交，`--commit` 只表示允许写语句，不会额外提交事务；prod 仍禁止 `--commit`。

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/query.py" --env dev --sql "show tables from dw"
```

**Redis**

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/redis.py" --env dev --cmd "GET user:1"
```

**MongoDB**

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/mongo.py" --env dev --collection logs --find '{"level": "error"}' --limit 20
```

规则（四种存储通用）：

- 只读：`select`、`GET`/`SCAN`/`HGETALL`、`find`/`aggregate`/`count` 直接执行并返回结果
- 写入：回显后直接执行，不再二次确认
- 破坏性操作（`DROP` / `TRUNCATE` / 无 `WHERE` 的 `DELETE` / `FLUSHDB` / `FLUSHALL` /
  无 filter 的 `delete many`）：额外打印一行警示后照常执行
- SQL 占位符用 `%(name)s`，配合 `--param name=value`；不要拼字符串
- Redis 命令用引号整体传入，如 `--cmd "SET k v"`
- Mongo 参数是 JSON：`--find` 传过滤条件，`--aggregate` 传管道数组，
  `--update` 传 `{"filter": {...}, "update": {...}, "many": true}`
- 连接参数只来自 `<local>/.env`，不要在命令行明文传密码
- 事务默认不提交：连接关闭即回滚。**建表、改表、增删改数据必须加 `--commit`**，
  否则语句执行了但不落库；只读查询不加

## 失败处理

| 情况 | 动作 |
|---|---|
| 缺连接配置 | 报键名，引导录入到 `<local>/.env` |
| 连接失败 | 报环境与变量名，不打印密码 |
| SQL 报错 | 原样返回错误，不猜测改写 |
| 影响行数为 0 | 明确报告 0 行，不当作写入成功 |
| 环境未配置 `redis_prefix` / `mongo_prefix` | 报缺的字段名，不尝试默认地址 |
| Redis 返回 nil | 明确说「key 不存在」，不当作空字符串 |
