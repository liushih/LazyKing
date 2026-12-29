<p align="center">
  <img src="assets/banner.svg" alt="LazyKing 偷懒王" width="760">
</p>

<p align="center">
  <a href="../README.md">README</a> ·
  <a href="#三分钟上手">三分钟上手</a> ·
  <a href="#按任务查">按任务查</a> ·
  <a href="#八配置与路径">配置与路径</a> ·
  <a href="#十二项目资产本机私有数据与迁移">资产包与迁移</a>
</p>

---

# 使用说明

这是完整操作手册；日常使用只需在业务仓库里对新开的 AI 会话说白话，不需要手写命令。安装步骤见 [README](../README.md)。

> [!NOTE]
> **项目资产与私有数据的边界**：非密共享测试资产（适配层、坑库、脚本、流程、模板、团队配置）默认放在 LazyKing 仓库的 `packs/<key>/` 中，每个包带 `pack.yaml`；用 `project.py pack` / `pack --all` 打包分享，也兼容旧布局 `<业务仓库>/.data-tools/` 与自定义 `assets_dir`。个人配置、密钥与运行产物只在本机 `<TOOLS_DIR>/.local/`（整目录已被 gitignore），不进任何 git，也不进资产包。详见[第十二节](#十二项目资产本机私有数据与迁移)。

下文命令里的 `<TOOLS_DIR>` 指本机全局安装的 LazyKing 工具目录（如 `C:\project\LazyKing`），`<key>` 是项目 key（由当前仓库 git remote 自动识别），`<assets>`、`<local>`、`<workspace>` 是当前项目的三个数据目录，含义见[第八节](#八配置与路径)。命令都在业务仓库根或其子目录运行。

## 三分钟上手

1. 新开会话，说「接入 XX 业务」，按提示给接口地址和账号（写进本机 `.env`）
2. 接入跑通后，说「在 dev 造 10 张 XX」
3. 想看结果，说「查一下 dev 库刚才那批」
4. 其他场景直接说：「写本周周报」「提交并推到 dev」

不确定怎么说，看下面第一节的触发词表。细节按需查阅，不必通读。

## 按任务查

| 我要做什么 | 看这里 |
| --- | --- |
| 知道该说哪句话触发哪个技能 | [一、九个技能怎么选](#一九个技能怎么选) |
| 第一次接入新业务 / 写适配层 | [二、第一次接入业务](#二第一次接入业务) · [三、适配层写法](#三适配层写法) |
| 批量造数、断点续跑、校验结果 | [四、批量造数](#四批量造数) · [五、结果校验](#五结果校验) |
| 查库 / 改库（PostgreSQL、MySQL、Doris、Redis、MongoDB） | [六、数据库访问](#六数据库访问) |
| 失败后怎么记坑、查坑 | [七、坑库](#七坑库) |
| 路径、环境变量、排障 | [八、配置与路径](#八配置与路径) · [九、常见问题](#九常见问题安装与接入) |
| 写报告、出 Word/PPT | [十、写报告](#十写报告) |
| 提交、推送、建 MR、热修 | [十一、代码托管](#十一代码托管) |
| 资产包、分享给同事、迁移、多 clone | [十二、项目资产、本机私有数据与迁移](#十二项目资产本机私有数据与迁移) |
| 浏览器测试与演示 | [十三、浏览器测试](#十三浏览器测试) |
| Jenkins 发版 | [十四、Jenkins 发版](#十四jenkins-发版) |

---

## 一、九个技能怎么选

| 意图 | 说法 | 技能 |
|---|---|---|
| 造数 | 造、生成、批量、压测数据、补数据、跑一批 | `data-gen-core` |
| 连库 | 查库、查一下、连、SQL、改数据 | `db-access` |
| 接入 | 接入、新业务、第一次、打通、适配 | `adapter-bootstrap` |
| 浏览器测试 | 测一下、走一遍、浏览器验证、点一遍、复现、回归 | `browser-test` |
| 报告 | 日报、周报、月报、述职、汇报材料 | `report-writer` |
| 代码托管 | 提交、推送、合并、建 MR、开分支、热修 | `git-workflow` |
| 发版 | 发版、构建、部署、Jenkins | `jenkins-deploy` |
| 个人配置 | 初始化个人配置、新同事接入、配置我的账号 | `project-setup` |
| 旧 ERP 迁移 | 梳理、旧 ERP、迁移、搬到重构、业务闭环检查 | `erp-migration` |
| 沉淀 | 记下来、加到坑里、更新规则 | 写 `pitfalls.md` |

同时命中多个时按这个顺序：

1. 含「接入 / 新业务」→ 走接入，即使同时提到造数
2. 含「日报 / 周报 / 月报 / 述职」→ 写报告
3. 含「提交 / 推送 / 合并 / 建 MR / 开分支 / 热修」→ 代码托管
4. 含「发版 / 构建 / 部署 / Jenkins」→ Jenkins 发版
5. 含「测一下 / 走一遍 / 浏览器 / 页面 / 复现 / 回归」→ 浏览器测试
6. 有造数动词且带业务名词 → 批量造数
7. 只有动词没有名词（「造点数据」）→ 追问是哪个业务
8. 有 SQL 关键字或表名 → 数据库访问
9. 都不命中 → 直说没听懂，不猜

---

## 二、第一次接入业务

### 先准备什么

接入前准备两类个人配置：非敏感值（账号、作者）写 `<local>/personal.yaml`，密码、令牌和数据库连接键写 `<local>/.env`；两者都只在本机（`<TOOLS_DIR>/.local/projects/<key>/`），不进任何 git。团队共享的 `adapter.yaml` 只写团队地址和 `${VAR}`，放在 `<assets>/adapter.yaml`（默认 `packs/<key>/`，或旧布局业务仓库 `.data-tools/`）。

| 配置 | 用途 | 必需 | 权限 |
| --- | --- | --- | --- |
| 系统登录账号 | 调接口造数 | 是 | 能执行目标业务操作即可 |
| 数据库连接 | `verify` 校验结果 | 否 | 只读 |

`adapter.yaml` 里的 `${VAR}` 必须能在 `<local>/personal.yaml` 或 `<local>/.env` 找到。典型个人文件：

```yaml
# <TOOLS_DIR>/.local/projects/<key>/personal.yaml（不进任何 git）
ACME_USERNAME: your-account
```

```dotenv
# <TOOLS_DIR>/.local/projects/<key>/.env（不进任何 git）
ACME_PASSWORD=
# 数据库：DEV 对应 adapter 里 envs.dev.db_prefix
DEV_HOST=
DEV_PORT=
DEV_USER=
DEV_PASSWORD=
```

`db_prefix: DEV` 会拼出 `DEV_HOST` / `DEV_PORT` / `DEV_USER` / `DEV_PASSWORD`；
test、prod 环境同理换成 `TEST_` / `PROD_`。数据库连接键由 `db-access` 直接读 `<local>/.env`，所以留在 `.env`。

两点建议：

- 接口账号用目标环境（dev/test）的，别拿生产账号造数
- 数据库账号给只读，`verify` 只查不写；生产环境尤其不要带写权限

数据库可以先不配。没有它照样能造数，只是 `verify` 段不生效，只能确认流程走完，
确认不了数据最终状态。

### 接入流程

新业务第一次造数前，必须先有适配层。在业务仓库里直接说「接入 XX 业务」即可（项目由 git remote 自动识别），技能会：

1. 确认项目（git remote 归一化得到的 `<key>`）与数据目录
2. 收集接口地址、认证方式、目标状态
3. 逐项确认字段映射、枚举取值、异步时序
4. 起草 `adapter.yaml`，先跑 1 条
5. 失败就查接口或问你，不猜字段
6. 跑通后补 `verify` 段
7. 把踩到的坑写进 `pitfalls.md`

产出分三处：

```
<TOOLS_DIR>/packs/<key>/              # 项目共享测试资产包（默认）
├── pack.yaml                        # 清单：version/key/name/remotes
├── adapter.yaml                     # 业务规则
├── pitfalls.md                      # 踩坑记录
├── personal.example.yaml            # 个人键清单（只写键名/说明）
├── .env.example                     # 密钥键名模板（只写键名）
└── scripts/                         # 需要代码才能做的步骤

<TOOLS_DIR>/.local/projects/<key>/        # 本项目私有：不进任何 git
├── personal.yaml                    # 个人非敏感值
└── .env                             # 地址、账号与令牌

<TOOLS_DIR>/.local/projects/<key>/workspaces/<工作副本id>/   # 运行产物：不进任何 git
└── ledger.csv                       # 运行台账（第一次跑数后生成）
```

`<assets>` 由 `project.py show --json` 给出（默认 `packs/<key>/`，或自定义 `<assets_dir>/<key>/`，没有时兼容 `<仓库>/.data-tools/`）；`<local>` 是 `<TOOLS_DIR>/.local/projects/<key>/`；`<workspace>` 是按当前 clone 隔离的运行目录。解析规则见[第八节](#八配置与路径)。共享文件由 AI 直接维护；默认 `packs/<key>/` 可随 LazyKing git 提交，或由维护人用 `project.py pack` 打包分发，旧布局则用 `git-workflow` 提交进业务仓库；个人文件只留本机。

接入完成后，之后每次造数都直接复用这份规则。

---

## 三、适配层写法

### 顶层结构

```yaml
version: 1
project: hexincloud              # 可选展示标签，不参与项目身份识别

envs:
  dev:
    base_url: ${HEXIN_BASE_URL}   # 值只写在 <local>/.env
    db_prefix: DEV                # 对应 .env 的 DEV_HOST / DEV_PORT / ...
    database: hexin_wms           # 校验时连的库

auth:
  type: none                      # none | custom

entities:
  b2d_pickup_order:
    description: B2D 提货单
    stop_at: UPLOADED
    id_rule: "PB{run_id}{idx:04d}"
    steps:
      - id: create
        call: POST /order/create
        body:
          "externalNo": ${ctx.external_no}
      - id: wait_packages
        poll: GET /order/status
        until: "resp.get('customsMode') != None"
        timeout: 60
    verify:
      sql: "select status from t where no = %(no)s"
      expect: UPLOADED
```

### 步骤的三种类型

`call`、`poll`、`impl` 必须且只能有一个。

| 类型 | 行为 | 失败条件 |
|---|---|---|
| `call` | 发一次请求，结果存进 `ctx.values[<id>]` | HTTP ≥ 400，或网络重试耗尽 |
| `poll` | 循环请求直到 `until` 为真 | 超过 `timeout` 秒 |
| `impl` | 调 `<assets>/<文件>:<函数>`，函数签名 `func(ctx, None)` | 文件或函数不存在、函数抛错 |

`until` 是 Python 表达式，可用 `resp` 和 `ctx`。

### 变量替换

| 写法 | 含义 |
|---|---|
| `${ctx.external_no}` | 当前单号 |
| `${prev.create.orderId}` | 某一步的产出字段 |

整个字符串就是一个引用时保留原类型（数字、对象）；否则按字符串拼接。

`body` / `params` 的键名要加引号。YAML 会把 `no`、`yes`、`on`、`off` 解析成布尔，
写成 `no:` 实际是 `false:`，加载时会直接报错提示。

`before` 列出的步骤必须在同一个 `entities` 下先声明，且只会执行一次。

完整的字段表见 `skills/_references/adapter-contract.md`，模板见
`skills/_TEMPLATE/adapter.example.yaml`。`adapter.yaml` 是共享资产，放 `<assets>/adapter.yaml`，只写团队事实与 `${VAR}` 占位符，随业务仓库 git 提交；`project` 只是可选展示标签，项目 key 由当前 git remote 决定。

---

## 四、批量造数

在业务仓库根或其子目录运行（项目自动识别；需要覆盖时才加 `--project <key>`）：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/run.py" --entity b2d_pickup_order --count 100 --workers 5 --run-id 1026a
```

| 参数 | 说明 |
|---|---|
| `--count` | 数量，默认 1 |
| `--workers` | 并发数，默认 1 |
| `--run-id` | 批次号；不填按时间生成，例如 `1026114054` |
| `--env` | 环境，默认 `dev` |
| `--project` | 可选；显式覆盖项目 key |

`impl` 代码与适配层从 `<assets>/` 读，个人值从 `<local>/` 读。

### 台账

每次运行往 `<workspace>/ledger.csv` 追加：

```
run_id,idx,external_no,stage,status,error,updated_at
1026a,0,PB1026a0000,chain,done,,2026-10-26 11:43:55
```

- `stage` 是失败时停留的步骤名
- `error` 写入前会脱敏，令牌不会落盘

### 断点续跑

用同一个 `--run-id` 重跑，`status=done` 的单会被跳过，只补失败和没跑到的。

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/run.py" --entity b2d_pickup_order --count 100 --workers 5 --run-id 1026a
```

### 失败处理

- 单条失败不影响其他单，退出码为 1
- 写请求（POST/PUT）超时不重试，避免重复建单
- 读请求超时自动重试 2 次
- 业务接口报错时，先查 `pitfalls.md` 有没有同现象

---

## 五、结果校验

适配层里写 `verify`，`run.py` 每单跑完自动执行：

```yaml
verify:
  sql: "select status from t where no = %(no)s"
  expect: UPLOADED
```

- 占位符用 `%(no)s`，值是单号
- 结果与 `expect` 不一致 → 这单记为 failed
- 没写 `verify` 就不会校验，只按流程是否走完记 done

数据库连接用 `envs.<环境>` 的 `db_prefix`（找 `<local>/.env` 里的 `DEV_HOST` 等）
和 `database`。校验跑在本项目自己的 `<local>/.env` 上，与 `hexin-db-tools/.env` 无关。

---

## 六、数据库访问

数据库查询支持五种存储：PostgreSQL、MySQL 和 Doris 共用 `query.py`，Redis、MongoDB 各有入口。
配置都在 `<local>/.env`。命令默认自动识别当前仓库项目，需要覆盖时才加 `--project <key>`。

**PostgreSQL**

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/query.py" --env dev \
  --sql "select delivery_no, delivery_status from wms_delivery_order order by id desc limit 3"
```

带参数时用 `%(name)s` 配合 `--param`，不要拼字符串：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/query.py" --env dev \
  --sql "select status from t where external_order_no = %(no)s" --param no=PB1026114338
```

直接执行 SQL 文件（支持多语句）：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/query.py" --env dev \
  --db hexin_masterdata --file path/to/script.sql --commit
```

`--sql` 与 `--file` 互斥；不加 `--commit` 时仍只读，prod 不允许 `--commit`。

**MySQL**

适配层 `envs.<环境>` 加 `db_type: mysql`（不写时是 `postgres`），连接键名不变，
仍是 `db_prefix` 拼出的 `DEV_HOST` / `DEV_PORT` / `DEV_USER` / `DEV_PASSWORD`，
库名取 `database`：

```yaml
envs:
  dev:
    db_prefix: DEV
    database: acme_shop
    db_type: mysql
```

`query.py` 的用法与 PostgreSQL 完全相同：`%(name)s` 占位符、`--param`、`--file`、
`--commit`。不加 `--commit` 时会话以只读事务打开，写语句会被服务器拒绝；
prod 不允许 `--commit`。`run.py` 的 `verify` 也按同一个 `db_type` 连接。

**Doris**

适配层 `envs.<环境>` 写 `db_type: doris`，连接键名与 MySQL 相同（`<prefix>_HOST` / `_PORT` /
`_USER` / `_PASSWORD`，库名取 `database`），通过 MySQL 协议连接 Doris FE 的查询端口（常见 9030）：

```yaml
envs:
  dev:
    db_prefix: DEV
    database: dw
    db_type: doris
```

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/query.py" --env dev \
  --sql "show tables from dw"
```

不加 `--commit` 时由工具做 SQL 只读校验，只允许 `SELECT`、`SHOW`、`DESC`、`DESCRIBE`、`EXPLAIN`、
`WITH` 语句（支持 `--file` 里多条只读语句），其他语句在连接前直接拒绝；prod 不允许 `--commit`。
Doris 的 DML/DDL 自动提交，dev/test 加 `--commit` 只表示放行写语句，不依赖事务提交。

**Redis**

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/redis.py" --env dev --cmd "GET user:1"
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/redis.py" --env dev --cmd "SCAN 0 MATCH order:* COUNT 50"
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/redis.py" --env dev --cmd "HGETALL cfg:warehouse"
```

**MongoDB**

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/mongo.py" --env dev \
  --collection logs --find '{"level": "error"}' --limit 20

"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/mongo.py" --env dev \
  --collection logs --aggregate '[{"$group": {"_id": "$level", "n": {"$sum": 1}}}]'

"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/mongo.py" --env dev \
  --collection logs --update '{"filter": {"_id": "x"}, "update": {"$set": {"a": 1}}}'
```

规则（五种存储通用）：

- 只读（`select`、`GET`/`SCAN`/`HGETALL`、`find`/`aggregate`/`count`）直接执行
- 写操作先回显环境、目标、命令，回显后直接执行，不再二次确认
- `DROP` / `TRUNCATE` / 无 `WHERE` 的 `DELETE` / `FLUSHDB` / `FLUSHALL` /
  无 filter 的批量删除，额外打印一行警示
- 影响行数为 0 或 key 不存在，明确报告，不当作成功
- 默认只读连接：建表、改表、增删改数据必须加 `--commit`，否则写语句会被服务器直接拒绝；prod 不允许 `--commit`

命令行要跟一句「只读」或「可以写」，权限完全按你的口令走。

**配置键名**

```
DEV_REDIS_HOST / DEV_REDIS_PORT / DEV_REDIS_PASSWORD / DEV_REDIS_DB
DEV_MONGO_URI
```

`adapter.yaml` 的 `envs.dev` 里写 `redis_prefix: DEV_REDIS`、`mongo_prefix: DEV_MONGO`、
`mongo_database: <库名>`。MySQL 与 PostgreSQL 共用 `db_prefix` 拼出的
`<prefix>_HOST` 等键，只额外写 `db_type: mysql`。缺哪个键会直接报出来，不会回退到默认地址。

---

## 七、坑库

坑库在共享的 `<assets>/pitfalls.md`（即 `<仓库>/.data-tools/pitfalls.md`），随业务仓库 git 提交，只追加，不删除。每条四段：

```markdown
### P1 建单前必须先取 stageToken

- 现象：直接传 items 建单，返回「工作区已过期」
- 原因：建单前必须先调 item-stage/items 获取 stageToken
- 绕法：先取 token，再带 token 提交 items
- 适用：create 步骤
```

什么时候写：

- 某次运行失败，查明原因并绕过之后
- 发现了枚举取值、异步时序这类不明显的行为
- 用户说「记下来」

写入前先读现有条目，按「现象」去重。下次造同类数据时，技能会先读这份坑库，不重复试错。

---

## 八、配置与路径

### 项目识别与路径

项目身份由当前业务仓库的 git remote 归一化得到（`host/path`，去协议、账号、端口和末尾 `.git`，转小写），与磁盘位置无关：

| remote | 项目 key |
| --- | --- |
| `https://github.com/Foo/Bar.git` | `github.com/foo/bar` |
| `git@github.com:Foo/Bar.git` | `github.com/foo/bar` |
| `ssh://git@git.example.com:2222/team/hexincloud.git` | `git.example.com/team/hexincloud` |

优先级：`--project <key>` > 环境变量 `DATA_TOOLS_PROJECT_KEY`。未显式指定时，在 git 仓库内优先用 git remote 匹配 `pack.yaml` 的 `remotes`，再回退旧布局的 remote 归一化 key；不在 git 仓库，或当前就在配置的 `<assets_dir>/<key>/` 项目包内时才直接采用所在目录/上级目录的 `pack.yaml`。自动识别优先用 `origin`，没有 `origin` 时只有一个 remote 就用它；多个 remote 且没有 `origin`、不在 git 仓库/项目包、remote 是本地路径或 `file://`、remote 地址不合法时都会报错并提示补网络 remote、指定项目或配置资产包。显式值支持短 key（如 `hexincloud`、`legacy-erp`、`overseas-wms`），对应 `<assets_dir>/<key>/`；没有配置 `assets_dir` 时仍回退当前仓库根的 `.data-tools/`。

配置项目包根目录（可选，默认就是 LazyKing 仓库下的 `packs/`）：

```powershell
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" set-assets-dir D:\data-tools-assets
```

等价于写入 `<TOOLS_DIR>/.local/config.yaml` 的 `assets_dir`，也可用环境变量 `DATA_TOOLS_ASSETS_DIR` 覆盖；未配置时默认 `<TOOLS_DIR>/packs`。`project.py list --json` 列出已发现的 `<assets_dir>/<key>/pack.yaml` 及本机 `<local>` 是否已存在；清单无效的目录会标记为错误，自动匹配时也会提示具体原因。

工作副本 id 默认是 `<仓库目录名>-<哈希>`：取仓库根目录名（非法字符替换为 `_`）加上解析后的仓库绝对路径 SHA-1 前 8 位。同一目录固定，同项目不同 clone 得到不同 id；`DATA_TOOLS_WORKSPACE` 可显式覆盖（必须是单段目录名）。

所有命令在业务仓库根或其任意子目录运行，解析出四个路径：

| 概念 | 占位符 | 路径 | 用途 |
|---|---|---|---|
| 仓库根 | `<root>` | 当前 git checkout 根 | 业务仓库 |
| 项目资产 | `<assets>` | `<TOOLS_DIR>/packs/<key>/`（或自定义 `<assets_dir>/<key>/`；旧布局 `<root>/.data-tools/`） | 共享规则、脚本、模板；`assets_source` 为 `pack` 或 `repo` |
| 项目私有 | `<local>` | `<TOOLS_DIR>/.local/projects/<key>/` | `personal.yaml`、`.env`、`.token.json`；不进任何 git |
| 工作副本 | `<workspace>` | `<local>/workspaces/<工作副本id>/` | 台账、状态、报告、浏览器运行产物；不进任何 git |

排障时运行：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" show --json
```

输出类似：

```json
{
  "key": "hexincloud",
  "root": "D:/project/hexin/hexincloud",
  "assets": "D:/project/LazyKing/packs/hexincloud",
  "local": "D:/project/LazyKing/.local/projects/hexincloud",
  "workspace": "D:/project/LazyKing/.local/projects/hexincloud/workspaces/hexincloud-a4eeaad9",
  "assets_exists": true,
  "assets_source": "pack",
  "pack_manifest": "D:/project/LazyKing/packs/hexincloud/pack.yaml"
}
```

`assets_exists: false` 表示当前项目还没有共享资产（`packs/<key>/` 不存在或旧仓库没有 `.data-tools/`），可以把同事的 zip 解压到 LazyKing 根目录，或让 `adapter-bootstrap` 创建骨架。每次在仓库内解析会把 `(项目 key, 仓库根)` 自动登记到 `<TOOLS_DIR>/.local/repos.yaml`，供报告采集等跨仓库场景使用。

数据归属原则：读共享配置/脚本用 `<assets>`；读个人值/密钥用 `<local>`；写运行产物用 `<workspace>`；写个人配置用 `<local>`；写共享知识用 `<assets>`。默认 `packs/<key>/` 可随 LazyKing git 提交或用 `project.py pack --all` 打包分发，旧布局由用户提交进业务仓库 git。旧布局的 `<assets>/.gitignore` 兜底忽略误放的 `personal.yaml`、`.env`、`.token.json`、`ledger.csv`、`reports/`；打包时 `project.py pack` 也会排除这些文件。

**工具包与环境变量**

| 变量 | 默认值 | 说明 |
|---|---|---|
| `DATA_TOOLS_DIR` | `<TOOLS_DIR>/.local/config.yaml` 的 `tools_dir` | 工具目录；技能定位执行入口 |
| `DATA_TOOLS_HOME` | `<TOOLS_DIR>/.local` | 本机私有根，放 `config.yaml`、`repos.yaml`、`projects/<key>/`；不能指向或落在共享资产目录内 |
| `DATA_TOOLS_ASSETS_DIR` | `<TOOLS_DIR>/.local/config.yaml` 的 `assets_dir`，未设置时为 `<TOOLS_DIR>/packs` | 项目共享资产包根目录；每个项目位于 `<assets_dir>/<key>/`，优先于配置 |
| `DATA_TOOLS_PROJECT_KEY` | 从当前仓库 git remote 匹配 `pack.yaml` 的 remotes（或旧 remote 归一化） | 显式覆盖项目 key，等价于 `--project <key>` |
| `DATA_TOOLS_WORKSPACE` | `<仓库目录名>-<哈希>` | 显式覆盖工作副本 id，用作运行数据目录名，必须是合法的单段目录名 |

`setup.ps1` 会把工具目录写入 `config.yaml` 的 `tools_dir`。仓库换位置后重跑一次 `setup.ps1`，或者设置 `DATA_TOOLS_DIR`。设置了 `DATA_TOOLS_HOME` 时本机私有根和其中的 `config.yaml` 以它为准。

DSH 等沙箱只允许写工作区时，可把 `DATA_TOOLS_HOME` 指到仓库内独立的本地目录（例如 `<仓库>/.data-tools-local`，由你自行忽略、不进 git），目录结构不变；**不能指向共享资产目录（旧布局 `<仓库>/.data-tools/` 或测试资产包）**，解析器会直接报错。

**旧工具（`hexin-db-tools/`、`hexin-data-gen/`、`hexin-e2e/`）**

| 变量 | 默认值 | 说明 |
|---|---|---|
| `HEXIN_REPO` | `..\hexincloud` | 业务主仓库位置 |
| `HEXIN_DB_ENV` | `hexin-db-tools\.env` | 三环境库账号文件 |
| `HEXIN_SKILL_SCRIPTS` | `$HEXIN_REPO\dev-overlay\...\scripts` | 飞书台账脚本 |
| `PW_PROFILE` | `..\pw-profile` | 浏览器登录态 |

---

## 九、常见问题（安装与接入）

**技能装好了但列表里没有**

Claude Code 的插件内容在启动时加载。装完或更新后重启一次应用。
仍然没有时检查 `%USERPROFILE%\.claude\plugins\installed_plugins.json` 里有没有
`data-tools@data-tools`，以及 `cache\data-tools\data-tools\<版本>\` 目录是否存在。

用 `install.ps1` 全局安装的入口写在用户目录：Claude `~/.claude/skills/`、DSH `~/.dsh/skills/`、Cursor `~/.cursor/skills/`，Codex 写 `~/.codex/AGENTS.md` 的 `data-tools` 标记块。重新运行：

```powershell
powershell -ExecutionPolicy Bypass -File <TOOLS_DIR>\install.ps1 -Target all -Scope global
```

DSH 没有插件市场，`install.ps1 -Target dsh -Scope global` 直接写 `%USERPROFILE%\.dsh\skills\`，装完新开会话就生效。列表里没有时确认文件落在 `<技能名>\SKILL.md`，不要多套一层目录。

**DSH 里造数写台账报「访问被拒绝」**

DSH 的 `workspace-write` 沙箱只允许写工作区和临时目录，而本机私有根 `<TOOLS_DIR>/.local` 在工作区外。把 `DATA_TOOLS_HOME` 指到仓库内独立的本地目录（如 `<仓库>/.data-tools-local`，自行忽略、不进 git），或让会话用完全访问权限。不能指向 `<仓库>/.data-tools/`——那是提交进 git 的共享资产目录，解析器会拒绝。只读查询不受影响。

**提示不在 git 仓库 / 没有可用 remote / remote 不合法**

项目 key 由当前仓库的 git remote 自动识别。在业务仓库目录里运行命令，或给仓库添加网络 remote（`git remote add origin <url>`）；临时也可用 `--project <key>` 或环境变量 `DATA_TOOLS_PROJECT_KEY` 显式指定。remote 是本地路径、`file://` 或含非法字符时也会报错，不会拿目录名兜底。

**改了技能规则但不生效**

重启后才会读到新内容。全局入口由 `install.ps1` 渲染，更新工具后重跑一次即可刷新。

**提示 No module named 'xxx'**

先跑一次工具目录的 `setup.ps1`，或手动 `pip install -r requirements.txt`。
插件缓存里没有虚拟环境，依赖装在 clone 下来的工具仓库里。

**提示找不到工具目录**

检查 `%USERPROFILE%\.data-tools\config.yaml` 的 `tools_dir`，或设置 `DATA_TOOLS_DIR`。

**提示缺少个人配置**

运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/config.py" check`，按提示运行 `project-setup` 生成 `<local>/personal.yaml` 与 `<local>/.env`；不要修改共享 yaml。

**业务接口报 token 无效**

删掉 `<TOOLS_DIR>/.local/projects/<key>/.token.json` 后重跑；旧工具模式删 `hexin-data-gen\.token.json`。会重新登录。

**返回「未定义变量 X」**

`<assets>/adapter.yaml` 等共享文件里用了 `${X}`，但 `<local>/.env` 或 `<local>/personal.yaml` 没有 `X`。补上或改正名字。

**返回「含非字符串键」**

YAML 把 `no` / `yes` / `on` / `off` 解析成了布尔。给键加引号，写成 `"no":`。

**批量跑完一半失败**

用同一个 `--run-id` 重跑，已完成的不再重复。

**数据库连不上**

`db-access` 用的是 `<local>/.env`，需要 `DEV_HOST` / `DEV_PORT` /
`DEV_USER` / `DEV_PASSWORD`（对应环境是 TEST_ / PROD_）。这些跟
`hexin-db-tools/.env` 是两套文件，不会自动同步。

**提交前自查敏感信息**

```bash
.venv/Scripts/python.exe scripts/check_secrets.py
```

只扫已跟踪文件，检查明文凭据、GitHub 令牌、私钥和私网地址。

---

## 十、写报告

### 说法与类型

| 类型 | 说法 | 时间范围 |
|---|---|---|
| 日报 | 写今天的日报 | 当天 |
| 周报 | 出本周周报 | 周一至周日 |
| 月报 | 写这个月的月报 | 自然月 |
| 述职 | 生成 Q3 述职 | 你指定 |

四种报告各自从原始数据生成，周报不汇总日报，月报不汇总周报。

### 生成前会问什么

1. **项目**：默认由当前仓库 git remote 自动识别；你明确指定了其他项目时用 `--project <key>`；不在仓库内或无法确定时会问，不猜
2. **受众**：直属领导（默认）/ 更高层 / 自己留痕 / 团队共享。选择记在
   `<workspace>/reports/.audience`，下次直接回车沿用
3. **角色**（述职必问）：开发 / 测试 / 产品 / 其他。记在 `<workspace>/reports/.role`，
   当次口头指定优先于记忆值
4. **补充**：先报数据（几个提交、几个任务、几个 Bug），再问「有什么没体现在提交和工单里的」

受众决定语气，角色决定重点：

| 角色 | 重点 | 指标 |
|---|---|---|
| 开发 | 交付、质量、技术债 | 提交、修复 Bug、线上问题 |
| 测试 | 覆盖、缺陷拦截、质量门禁 | 发现 Bug、用例覆盖、漏测 |
| 产品 | 需求价值、上线节奏、用户指标 | 需求交付数、验收通过率 |

角色只影响写法。测试角色关心的「我发现的 Bug」目前采集不到，写述职时会向你要，
或者明确标注「本次未统计发现类缺陷」。真要自动采集，需要按角色扩展禅道查询。

### 配置

共享配置在 `<assets>/report.yaml`（默认 `packs/<key>/report.yaml`，或旧布局 `<仓库>/.data-tools/report.yaml`）：

```yaml
git:
  repos:
    - git.example.com/team/hexincloud
    - git.example.com/team/admin-web
  authors: ${GIT_AUTHORS}
zentao:
  api: auto          # auto | v1 | v2，当前实现 v2
  base_url: http://zentao.example.com   # 团队共用地址
  account: ${ZENTAO_ACCOUNT}
  password: ${ZENTAO_PASSWORD}
  product_id: 31
  project_ids: [73]
  authors: ${ZENTAO_AUTHORS}
```

`git.repos` 写项目 key（其他仓库 `project.py show --json` 的 `key`，或等价 remote URL），不写本机绝对路径。运行时通过 `<TOOLS_DIR>/.local/repos.yaml` 把 key 解析成本机仓库路径：当前项目优先用当前仓库根，其他仓库取本机登记的第一个仍存在的路径；解析不到会告警是哪个 key，先 clone 对应仓库并在其中运行一次任意命令完成登记后重试。

`GIT_AUTHORS`、`ZENTAO_ACCOUNT`、`ZENTAO_AUTHORS` 在 `<local>/personal.yaml`；`ZENTAO_PASSWORD` 在 `<local>/.env`，与适配层共用。禅道 token 缓存在 `<local>/.token.json`，登录一次后复用。

### 报告存在哪

```
<workspace>/reports/
├── 2026-10-26-daily.md
├── 2026-W44-weekly.md
├── 2026-10-monthly.md
├── 2026-Q3-review.pptx
├── .collect/          # 采集缓存
├── .audience          # 上次受众选择
└── .role              # 上次角色选择
```

按周期命名，同一周期重跑直接覆盖。汇总数据临时放在同目录 `.collect/` 下。报告产物都在本机工作副本目录，不进任何 git。

### 输出 Word / PPT

Markdown 是唯一内容源，Word 和 PPT 都从它渲染：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/render.py" --input <md> --format docx,pptx --out-dir <目录>
```

### 模板

`<assets>/templates/<类型>.md`（共享资产，默认 `packs/<key>/templates/`，或旧布局 `.data-tools/`），只定义章节和提示语：

```markdown
## 本周完成
<!-- 写结果，不写过程；按业务主题分组 -->

## 数据支撑
<!-- 提交数、完成任务数、修复 bug 数 -->
```

没有模板时用内置结构：日报「今日完成 / 明日计划 / 风险」，周报「本周完成 / 关键数据 /
问题与风险 / 下周计划」，月报「目标达成 / 关键成果 / 问题与改进 / 下月重点」，
述职「成果 / 问题与反思 / 规划」。

### 数据缺失

禅道连不上或未授权时，报告仍然生成，但开头会写「禅道数据缺失，本次仅基于代码提交」。
`report.yaml` 里某个仓库 key 在本机找不到时给出明确告警并跳过，不会静默少一块；先 clone 对应仓库并在其中运行一次任意命令登记后重试。

---

## 十一、代码托管

支持 GitHub、Gitee、GitLab。令牌放在 `<local>/.env` 里，工具只按键名读取，不会出现在命令行、日志或报告中。

### 配置

共享配置在 `<assets>/git_hosts.yaml`（默认 `packs/<key>/git_hosts.yaml`，或旧布局 `<仓库>/.data-tools/git_hosts.yaml`）：

```yaml
user_tag: ${USER_TAG}         # 个人标识，在 <local>/personal.yaml
# repo_path 可选；缺省或为空时使用当前仓库根。不要写 ${REPO_PATH} 或本机绝对路径
host:
  kind: gitlab                # github | gitee | gitlab
  base_url: http://git.example.com   # GitHub、Gitee 可省略，使用平台默认地址
  project_path: group/demo    # GitLab 为 group/project；GitHub、Gitee 为 owner/repo
  token_key: GITLAB_TOKEN_DEMO       # 对应 <local>/.env 中的键名
branches:
  dev: dev
  test: test
  prod: prod
rules:
  default_branch_target: test   # 新分支默认基线：dev | test | uat | prod
  forbid_commit_paths:        # 本地环境配置不提交
    - pom.xml
    - vite.config.ts
```

`<local>/.env` 中填写令牌：

```dotenv
GITLAB_TOKEN_DEMO=
```

模板默认 `user_tag: ${USER_TAG}` 时，`set-user-tag` 把个人标识写进 `<local>/personal.yaml`，共享 `git_hosts.yaml` 保持占位符；如果共享文件里的 `user_tag` 为空、缺失或已是字面值（不是 `${USER_TAG}`），`set-user-tag` 拒绝写入并返回退出码 2，提示手工编辑 `git_hosts.yaml`。

### 常用命令

命令在业务仓库根或其子目录运行，默认自动识别当前仓库项目；需要覆盖时才加 `--project <key>`。

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" set-user-tag lsh
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" branch create --name feature/test/lsh/1234-描述 --target test
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" commit -m "feat-1234: 描述

正文说明本次修改。"
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" push --branch feature/test/lsh/1234-描述
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" sync
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" mr create --from feature/test/lsh/1234-描述 --to test --title "标题"
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" merge --from feature/test/lsh/1234-描述 --to dev
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" push --branch dev
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" verify-flow --prod-branch prod --test-branch feature/test/lsh/1234-描述 --target dev
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/git_host.py" hotfix sync --fix-branch feature/prod/lsh/1234-热修 --task 1234
```

`branch create` 省略 `--target` 时使用 `rules.default_branch_target`，未配置按 `test`。

### 规则

工具会在执行前检查这些规则，违反则拒绝并给出规则名：

| 规则名 | 含义 |
|---|---|
| `branch-naming` | 分支名须为 `feature/<目标>/<用户标识>/<任务号>-<描述>`，且用户标识与配置一致 |
| `commit-message` | 首行须为 `feat-<任务号>: <描述>` 或 `fix-<任务号>: <描述>`，且必须有正文 |
| `forbidden-path` | 禁止提交 `forbid_commit_paths` 中的文件 |
| `direct-merge` | 合到 test、uat、prod 只能建 MR，不能本地合并 |
| `prod-derived` | prod 衍生分支不能直接合到 test、uat 或 dev，要先经过 test 衍生的同步分支 |
| `net-increment` | 合到 dev 时若带入了非本分支的内容，先列清单，确认后加 `--confirm-bring-in` |
| `push-target` | 本地分支名为 test、uat、prod 时不能推送（只能走 MR）；dev 允许直接推送；其余分支只推到同名远端分支 |
| `sync-source` | `sync` 只能同步分支名中「目标」对应的 origin 分支，如 `feature/test/...` 只能同步 test，不能同步 dev。分支名不完整时按 `feature/<目标>/` 前缀判断；没有目标前缀时用 `--from` 指定来源 |

分支名只允许一个任务号，因此「一分支一任务」由分支名格式保证。

### 分支从哪里切

- **默认取 `git_hosts.yaml` 的 `rules.default_branch_target`**（`dev` / `test` / `uat` / `prod`，未配置时为 `test`）：新任务、缺陷修复、迭代需求以该分支最新基线为准
- 仅当用户明确要求「只进 dev、不经 test」时，从 `origin/dev` 切
- 热修复：从 `origin/prod` 切，之后按热修复流程同步

`branch create` 从 `origin/<目标>` 切出，不跟踪上游，切完会核对起点与目标一致。

`sync` 的来源默认取当前分支名的 `feature/<目标>/` 前缀；任务号等后半段不规范也能同步，前缀缺失时才需要用 `--from` 指定。

### 标准提交流程

1. 提交（`commit`），工作区已跟踪文件必须干净
2. 若同时要进 dev：先 `merge --to dev`，再 `push --branch dev`（顺序见下）
3. 若要进 test：`sync` 把最新 `origin/test` 合进当前分支，有冲突先解决，再 `push`，最后 `mr create --to test`

`merge --to dev` 先 fetch，并以 `origin/dev` 为准预检；本地 dev 落后会先快进，已分叉则停止，不强行覆盖。
先合 dev、后 `sync` test，避免把送测期间新增的改动一并带入 dev。

冲突时 `sync` 与 `merge` 会保留现场并列出冲突文件，不会自动解决，也不会 abort。解决冲突须保留双方改动，禁止整文件取一边。
解决后执行 `git add <文件>` 与 `git commit --no-edit`；放弃则执行 `git merge --abort`。

### 热修复流程

1. 从 `origin/prod` 切热修复分支，修复，提交
2. 热修复分支开 MR 到 prod
3. 从 `origin/test` 切同步分支，执行 `hotfix sync`，用 cherry-pick 搬热修复的提交
4. 同步分支开 MR 到 test
5. 同步分支合到 dev 前，用 `verify-flow` 核对，确认只带入热修复的改动

遇到 MR 冲突或 cherry-pick 冲突，工具会停止并列出冲突文件，不会自动解决（cherry-pick 冲突会中止；`sync`、`merge` 冲突则保留现场）。

---

## 十二、项目资产、本机私有数据与迁移

项目共享资产默认放 LazyKing 仓库的 `packs/<key>/`（可提交 git、可直接整目录打 zip 分享），兼容旧布局业务仓库 `.data-tools/`；个人配置、密钥与运行产物放本机 `<TOOLS_DIR>/.local/`（整目录已被 gitignore），不进任何 git 或资产包。工具只在本机全局装一份，不再复制进业务仓库。

### 项目资产包与本机私有数据

```text
packs/                                  # 默认资产包根目录（= <TOOLS_DIR>/packs，可用 assets_dir 或 DATA_TOOLS_ASSETS_DIR 覆盖）
└── <key>/                              # 一个项目一个包，例如 hexincloud、legacy-erp、overseas-wms
    ├── pack.yaml                       # 清单：version: 1、key、name、remotes（仓库 remote 列表）
    ├── adapter.yaml                    # 业务规则，${VAR} 占位
    ├── pitfalls.md                     # 造数/接口坑库
    ├── report.yaml / git_hosts.yaml / jenkins.yaml   # 团队事实 + ${KEY}
    ├── personal.example.yaml           # 个人键清单
    ├── .env.example                    # 密钥键清单
    ├── scripts/                        # impl 脚本、认证脚本、业务模块
    ├── templates/                      # 报告模板
    └── browser/                        # browser.yaml、flows/、controls.md、pitfalls.md

<业务仓库>/.data-tools/                 # 旧布局兜底：没有对应外部包时兼容使用
```

```text
<TOOLS_DIR>/.local/                          # 本机私有根，可用 DATA_TOOLS_HOME 覆盖
├── config.yaml                         # tools_dir、assets_dir 与 data_tools 更新设置
├── .update-check.json                  # 更新检查缓存
├── repos.yaml                          # 仓库注册表：项目 key → 本机仓库根路径
├── backups/                            # 仅本机迁移备份（可选）
└── projects/<项目key>/                 # 例：projects/hexincloud/
    ├── personal.yaml                   # 个人非敏感值：同项目所有 clone 共用
    ├── .env                            # 密码、令牌：同项目所有 clone 共用
    ├── .token.json                     # 禅道等 token 缓存
    └── workspaces/<工作副本id>/         # 运行产物：按 clone 隔离，例：hexincloud-3f9a1c/
        ├── ledger.csv                  # 造数台账
        ├── state.json                  # 造数/探针运行状态
        ├── reports/                    # 报告产物与采集缓存
        └── browser/
            ├── profiles/<env>/         # Chrome 登录态/profile
            ├── reports/                # 运行结果 JSON
            ├── artifacts/              # 失败诊断包
            ├── probes/                 # 探索快照
            ├── traces/                 # trace 文件
            ├── evidence/               # 关键结果截图（带标题、说明和编号高亮框）
            └── state/                  # 断点续跑状态
```

使用约定：

- 共享文件只写团队事实与 `${KEY}` 占位符，不写密码、令牌、个人账号、个人标识或本机绝对路径；AI 按技能直接写入 `<assets>/`。默认 `packs/<key>/` 可随 LazyKing git 提交，或由维护人用 `project.py pack` / `pack --all` 打包分发；旧布局由用户通过 `git-workflow` 提交并推送。
- `<local>/personal.yaml`、`<local>/.env` 由 `project-setup` 生成；缺 `.env` 时从 `<assets>/.env.example` 复制，不覆盖已有 `.env`；不要修改共享 yaml 来放个人值。密钥用 `config.py set-secret` 写入，不在对话中索要或粘贴。
- 根目录 `.gitignore` 忽略 `.local/` 和 `packs/**` 下的个人/运行文件；打包时 `project.py pack` 与 `pack --all` 自动跳过这些文件并拒绝本机绝对路径，`import-pack` 拒绝包含个人/运行文件或本机绝对路径的压缩包。
- 复杂业务的 impl 模块（如 `chain.py`、`hexin_client.py`）放 `<assets>/scripts/`；凭据读 `<local>/.env`，token 缓存写 `<local>/.token.json`。脚本需要资产目录时用 `project.py show --json` 的 `<assets>`，不要假设它在业务仓库下。

### 多项目与同事接入

1. 共享资产包默认放在 LazyKing 仓库的 `packs/<key>/`（含 `pack.yaml`）；需要放在别处时再用 `project.py set-assets-dir <目录>`。
2. 给同事分发：`project.py pack --project <key> --output D:\share\<key>-test-assets.zip`（单个项目）或 `project.py pack --all --output D:\share\all-test-assets.zip`（全部项目）。zip 内路径为 `packs/<key>/...`，只包含共享文件，自动排除个人/运行数据并拒绝本机绝对路径。
3. 同事先 clone LazyKing 并安装（`setup.ps1` + `install.ps1`），再把 zip 解压到 LazyKing 根目录即可直接使用；单个项目包也可用 `import-pack` 导入：
   ```powershell
   Expand-Archive -Path D:\share\all-test-assets.zip -DestinationPath <TOOLS_DIR> -Force
   "<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" import-pack D:\share\hexincloud-test-assets.zip
   "<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" list
   ```
4. 同事首次使用某项目时，复制 `<assets>/personal.example.yaml` 与 `.env.example` 到 `<TOOLS_DIR>/.local/projects/<key>/`，填自己的账号；密码用 `config.py set-secret`，不要发到群里或写进共享资产包。
5. 同一个项目多份 clone 由 `pack.yaml` 的 `remotes` 映射到同一个短 key，共用资产包与个人配置，workspace 仍按 clone 隔离。

`pack.yaml` 示例：

```yaml
version: 1
key: hexincloud
name: 鑫云
remotes:
  - http://git.hexincorp.cn:36359/hexincloud/hexincloud.git
```

### 同项目多份 clone 并行

同一项目的两份 clone（如 `hexincloud` 和 `hexincloud-dev`）git remote 相同、项目 `key` 相同，因此：

- 共用 `<local>/personal.yaml`、`<local>/.env`、`<local>/.token.json`：个人配置与凭据只维护一份。
- 运行数据各自落在 `<local>/workspaces/<工作副本id>/`：台账、报告、状态互不覆盖。
- 浏览器 profile、诊断包、断点都在各自的 `<workspace>/browser/`；两份 clone 同时跑浏览器测试不抢同一个 Chrome profile。
- 工作副本 id 默认 `<仓库目录名>-<哈希>`（解析后的仓库绝对路径 SHA-1 前 8 位），同一目录固定；可用 `DATA_TOOLS_WORKSPACE` 显式指定单段目录名。
- 迁移旧布局时，第二份 clone 会沿用第一份的项目级个人配置；已有 `personal.yaml`/`.env` 时按「补缺失键、已有键以目标为准」合并，不覆盖。它自己的台账、报告与浏览器运行产物搬到它自己的工作副本目录。

### 从旧布局迁移

旧布局（仓库内 `data-tools/` 工具副本、`.data-tools/projects/<旧项目ID>/`、生成的技能入口、`.data-tools/browser/` 与 `reports/`、旧版本 `~/.data-tools/projects/<旧项目ID>/` 等）用一次性迁移工具转到新布局，不丢配置、台账和历史数据：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/migrate_project.py" --project-dir C:\project\<业务仓库> --dry-run
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/migrate_project.py" --project-dir C:\project\<业务仓库>
```

| 参数 | 说明 |
|---|---|
| `--project-dir` | 业务仓库路径，默认当前目录 |
| `--project-key` | 没有可用 git remote 时显式指定新项目 key |
| `--legacy-project-id` | 旧布局有多个项目 ID 目录时指定迁移哪一个，不猜 |
| `--workspace` | 显式指定工作副本 id（也支持 `DATA_TOOLS_WORKSPACE`） |
| `--dry-run` | 只打印计划，不搬文件、不改配置 |

迁移工具会：

- 按新布局搬运三类文件：共享文件（`adapter.yaml`、`pitfalls.md`、`report.yaml`、`git_hosts.yaml`、`jenkins.yaml`、`personal.example.yaml`、`.env.example`、`scripts/`、`templates/`、`browser/browser.yaml`、`browser/flows/`、`browser/controls.md`、`browser/pitfalls.md`）搬到 `<仓库>/.data-tools/`；个人文件（`personal.yaml`、`.env`、`.token.json`）搬到 `<local>`；台账、状态、报告与浏览器运行产物搬到 `<workspace>`。
- 绝不覆盖已有目标：目标不存在则移动；内容一致则删旧文件；内容不同且无法合并的另存到 `<workspace>/.migrated/` 并提示人工确认；个人文件（`personal.yaml`、`.env`）按「补缺失键、已有键以目标为准」合并并列出差异键。
- 把旧 `report.yaml` 的 `${REPORT_REPOS}` 或本机字面路径按各路径的 git remote 转成项目 key；无法转换的保留并告警；清理个人配置里的 `REPORT_REPOS`、`REPO_PATH`，并删除旧 `git_hosts.yaml` 的 `repo_path` 行。
- 旧 `.data-tools/config.yaml` 的 `default_project` 丢弃；其中的 `data_tools` 更新设置并入 `<TOOLS_DIR>/.local/config.yaml`（已有值不覆盖），然后删除旧配置。
- 补 `<仓库>/.data-tools/.gitignore` 保险文件，必要时重建 `personal.example.yaml`。
- 清理 `<仓库>/data-tools/` 工具副本、生成的技能入口（`.claude/skills/`、`.cursor/rules/`、`.dsh/skills/`、`AGENTS.md` 的 data-tools 块）和 `.gitignore` 的 `# data-tools:begin` 块；旧路径若曾被 git 跟踪，会提示用 `git rm -r --cached` 移出后提交。
- 对即将落入共享目录的文件做提交前安全检查（个人字面值、绝对路径、未声明变量、敏感信息模式）。有风险项时仍完成搬运，但逐条打印并返回退出码 3，**不给出提交指引**，处理干净后再提交；没有风险项才打印下一步提交提示。
- 不自动 `git add`/`commit`/`push`；默认移动文件，建议先 `--dry-run`。幂等：迁移过的仓库再跑只报告无需处理。
- 旧全局布局里不按项目分目录的公共浏览器目录（旧版本 `~/.data-tools/browser/reports|artifacts|probes|traces` 等）不猜归属、不搬不删，只提示仍留在原位。

退出码：0 成功（含无需处理），2 参数或环境错误，3 共享文件存在风险项。

### 全局安装与更新

四种 AI 工具的全局入口与安装参数见 [README](../README.md#支持的-ai-工具)。要点：

- `install.ps1 -Target all -Scope global`：`all` 探测本机已配置的 AI 工具（`~/.claude`、`~/.dsh`、`~/.cursor`、`~/.codex` 是否存在），只安装探测到的；一个都没探测到时打印可选项并正常退出。显式 `-Target claude,dsh,cursor,codex` 照常安装。`-Scope` 只支持 `global`，不再有项目级入口。
- 入口：Claude/DSH/Cursor 写 `~/.<tool>/skills/<技能>/SKILL.md`，Codex 写 `~/.codex/AGENTS.md` 的 `data-tools` 标记块；`install.ps1 -Target all -Remove` 删除生成文件与块。
- 渲染入口时把 `<TOOLS_DIR>` 替换成实际工具目录；Claude 插件市场与 Codex 块读源 `skills/`，保留占位符时按 `DATA_TOOLS_DIR` > `<TOOLS_DIR>/.local/config.yaml` 的 `tools_dir` 解析，不向上查找 `data-tools/`。
- `bootstrap.ps1` 只做全局工具目录环境检查/引导：`-CheckOnly` 退出码 0 表示 `.venv` 存在、1 表示没找到 Python 3.11+、2 表示有 Python 但没 `.venv`；不再接受 `-ProjectId`，不创建项目目录。
- `update.ps1`（在 `<TOOLS_DIR>` 下运行）：工具自更新——`git pull --ff-only`、补装依赖、刷新全局技能入口，不触碰任何业务仓库，也不提交业务仓库文件。`-CheckOnly` 只检查，有新版本退出码 10；`-Quiet` 无新版本时不输出。
- 更新设置读 `<TOOLS_DIR>/.local/config.yaml` 的 `data_tools` 段：`source`（默认 `https://github.com/liushih/LazyKing.git`）、`update_check`、`check_interval_hours`（默认 24）、`failure_cooldown_minutes`（默认 15）；检查缓存在 `<TOOLS_DIR>/.local/.update-check.json`。本地版本读工具目录 `.claude-plugin/plugin.json`。

### 常见问题

**提示「未找到 Python 3.11 或更高版本」**

bootstrap 和 update 都会先找 Python。到 <https://www.python.org/downloads/> 安装 Python 3.11+，安装时勾选 **Add python.exe to PATH**，然后重跑脚本。脚本不会代装，也不修改系统 PATH。

**旧业务仓库曾提交过 `data-tools/` 或技能入口**

先运行 `migrate_project.py` 完成迁移；如果迁移工具提示旧 `data-tools/` 或生成入口仍被 git 跟踪，再按提示执行 `git rm -r --cached -- <路径>` 并提交这次删除（本地文件保留）。不要用 `git add -f` 绕过。

**更新时提示「克隆更新源失败」**

更新需要访问配置的 `source` 仓库。检查网络、代理和 Git 凭据后重试；检查失败后会按 `failure_cooldown_minutes` 冷却，不会每次技能启动都卡在网络上。想彻底关闭检查，在 `<TOOLS_DIR>/.local/config.yaml` 的 `data_tools` 段设置 `update_check: false`；用本地路径或内网镜像时改 `data_tools.source`。

**`<TOOLS_DIR>/.venv` 存在但 Python 不可用**

bootstrap 会提示删除或重命名 `.venv` 后重跑，重新创建虚拟环境。

**提示「DATA_TOOLS_HOME 不能指向仓库的 .data-tools/ 或测试资产包」**

把 `DATA_TOOLS_HOME` 改到仓库外，或仓库内独立的本地目录（如 `<仓库>/.data-tools-local`，自行忽略、不进 git）；不要指向共享资产目录（旧布局 `.data-tools/` 或外部测试资产包 `<assets_dir>/<key>/`）。

---

## 十三、浏览器测试

用本机 Chrome 打开前端页面，按步骤操作并核对结果。第一次由 AI 看着页面把步骤写成流程文件，之后同样的测试直接复跑，不用再重新找入口和选择器。

### 接入一个项目

1. **确认环境**：本机装了 Chrome 和 Python 3.11+，已按「快速开始」全局装好 LazyKing 和技能入口。
2. **配置前端地址和登录**：在共享的 `<assets>/browser/browser.yaml`（默认 `packs/<key>/browser/browser.yaml`，或旧布局 `<仓库>/.data-tools/browser/browser.yaml`）里写各环境的前端根地址（不是接口地址）、登录步骤和登录成功的判断，模板见 `skills/_TEMPLATE/browser.example.yaml`。地址写团队实际值或 `${变量}`，账号与密码写 `${变量}`。
3. **填变量**：前端根地址直接在 `browser.yaml` 写团队地址；登录账号写 `<local>/personal.yaml`，密码写 `<local>/.env`。新增键时按是否密钥更新共享的 `<assets>/personal.example.yaml` 或 `<assets>/.env.example`。
4. **检查**：运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" doctor`，确认 Chrome、依赖、配置和变量都齐全（默认自动识别当前仓库项目，需要覆盖时才加 `--project <key>`）。
5. **生成第一个流程**：对 AI 说「测一下 XX 页面」。没有现成流程时，AI 会先用 `probe` 看一遍页面，再把入口、步骤、断言写成 `<assets>/browser/flows/<名称>.yaml`，并跑到通过。
6. **共享与私有分开**：`browser.yaml`、`flows/*.yaml`、`controls.md`、`pitfalls.md` 和 `<assets>/scripts/` 下的 impl 是共享资产，随业务仓库 git 提交；截图、诊断包、浏览器 profile、断点与运行结果只在本机 `<workspace>/browser/`，不进任何 git。

### 日常使用

直接说：

| 你说 | 它做 |
|---|---|
| 测一下 B2D 待发货 | 复跑已有的 `b2d-send` 流程 |
| 浏览器验证一下这个单号 | 把单号作为参数传给流程再跑 |
| 走一遍修改物流方式 | 按流程点击并核对 |
| 页面改了，流程挂了 | 读失败诊断，改流程后重跑 |

也可以自己用命令：

```bash
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" list
"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/browser.py" run --flow <名称> --var order_no=<单号>
```

需要显式覆盖项目时可在子命令后加 `--project <key>`；默认自动识别当前仓库。

| 选项 | 说明 |
|---|---|
| `--var 名称=值` | 传流程参数，可重复 |
| `--env dev` | 指定环境，不写用默认环境 |
| `--headed` | 本次显示浏览器窗口（一次性启动，会先关掉后台常驻的那个）；平时不需要 |
| `--watch` | 观看模式：显示窗口并慢放，动作前把目标元素框出来；演示结束后浏览器保持打开，看完点「关闭浏览器」再关 |
| `--profile 路径` | 换一个浏览器 profile，用于强制重新登录 |
| `--resume` | 从上次失败的步骤之后继续，不必从头重跑；流程文件、输入或环境变化时自动从头开始 |

其余命令：`doctor` 检查环境，`probe --url <页面>` 探索一个新页面，`stop` 关闭后台常驻浏览器，`clean` 清理运行产物与浏览器缓存。登录状态保存在 `<workspace>/browser/profiles/<env>`（`browser.yaml` 的 `defaults.profile` 可覆盖），第二次起不用重新登录；同项目不同 clone 的 profile 互相独立。

运行产物不用手动收拾：报告保留最近 20 份，诊断包和探索快照各保留 10 份、最多 7 天，自动生成的关键结果截图（`evidence/flows/`）保留最近 20 份、最多 14 天；`--trace` 只在失败时随诊断包保留。每次测试开始时会自动清理旧产物，同一流程通过时还会立即删掉它之前的失败诊断包和断点。测试做完、不再需要诊断时运行 `browser.py clean`，会清空当前工作副本的诊断包、探索快照、自动截图、trace 和断点（`evidence/` 下脚本自己产出的证据不动），并删除 Chrome 的缓存目录（登录态保留）；加 `--all` 清理本机所有工作副本的 profile 缓存。`stop --all` / `clean --all` 会枚举本机所有项目的 workspace。

### 关键结果截图

流程在关键结果步骤加 `shot` 动作（或 `impl` 里调用 `ctx.evidence(...)`），无头跑也会截一张带标题、说明和编号高亮框的图；`shot` 步骤上的断言先执行、通过后再截图，流程通过时自动补一张末态截图。截图落在 `<workspace>/browser/evidence/flows/<流程>-<时间>/`，路径记在报告和 `run --json` 的 `screenshots` 字段里。AI 跑完测试后会把关键截图直接发到对话里并附说明，不用另外要图。写法见 `browser-flow-contract.md` 第 9 节。

### 显示检查（字段完整性与截断）

功能断言只确认元素在、文本对；字段漏渲染或列宽不足被截断时，流程仍然会通过。关键详情页/列表页在步骤里加 `expect_display`：

```yaml
- name: 核对订单详情字段
  expect_display:
    locator: {testid: order-detail-dialog}     # 检查容器
    fields:
      - 委托单号                                 # 纯文字：必须可见且未被裁切
      - {label: 客户名称, value: "${customer_name}"}  # 标签可见，值也出现且非空
      - {label: 收货地址}
    scan: true                                  # 默认开启：容器内截断扫描
    allow_truncate: [备注, {css: ".tag"}]        # 设计上允许截断的字段
```

- `fields` 写必须显示的字段：纯文字或 `{label, value}`；`value` 支持 `${变量}`。
- `scan` 默认开启，扫描容器内被省略号、`overflow:hidden`、`line-clamp` 或祖先裁掉的文本；可滚动容器不算截断。
- 只要核对字段、不要扫描截断时写 `scan: false`；个别设计性省略用 `allow_truncate` 放行。
- 检查会轮询等待异步渲染；失败时诊断包多一节「显示问题」，逐条列出缺失字段、值为空或被裁切的元素。

### 布局检查（控件重叠、超出容器、间距）

字段齐全、文字没被裁切，页面仍可能出现按钮互相压住、控件被挤出弹窗或按钮贴在一起。关键页面在步骤里加 `expect_layout`：

```yaml
- name: 检查操作区布局
  expect_layout:
    locator: {testid: order-detail-dialog}     # 检查容器
    overlap: true                               # 默认开启：可见控件两两不重叠
    overflow: true                              # 默认开启：控件/文本不超出容器
    min_gap: 8                                  # 可选：同行/同列控件最小间距（px），默认不检查
    ignore: [".el-dropdown-menu", ".tooltip"]   # 可选：设计上允许重叠/超出的 CSS 选择器
```

- 默认检查控件（按钮、链接、输入框、下拉、带 button/link/tab 等角色的元素）是否重叠，以及控件和文本是否超出 `locator` 容器边界。
- `min_gap` 大于 0 时，检查同一行或同一列相邻控件之间的水平/垂直间距，小于该值算失败。
- 隐藏元素、后代控件以及 `ignore` 命中的元素不参与判定；`ignore` 只在检查容器内部匹配，不会因为命中容器或容器外层元素而跳过整个检查。
- 可滚动区域（`overflow: auto/scroll`）里的内容不参与「超出容器」判定，重叠和间距仍会检查。
- 容器内没有可检查的控件或文本时不算通过，会等待到超时并报 `empty_container`。
- `overlap: false` 或 `overflow: false` 可单独关闭对应检查。
- 检查会轮询等待异步渲染；失败时汇总问题让步骤失败，诊断包多一节「布局问题」，逐条列出重叠的两个控件、超出容器的元素或间距不足的控件；结果被 50 条上限或扫描上限截断时 `scan_limited` 为 `true`。
- 边界：这里只做几何布局检查，不比较颜色、字号、圆角等视觉样式，也不做像素级截图回归。

### 浏览器在后台常驻

测试默认用一个**专用的无头 Chrome**，不弹窗，不会打扰你办公：

- 第一次跑流程时自动在后台拉起，之后每次测试都连上这个已经开着的浏览器，跑完只断开、不关。不用每次重新启动，也省掉重复的启动时间。
- 它是工具自己开的专用实例，用工具自己的 profile，**不会碰你日常使用的 Chrome**，也不接管你的标签页。
- 你重启电脑或手动把它关了，下一次测试会自动重新拉起。
- 想看页面时，加 `--headed` 单次开窗口；跑完它自己关，下次测试再回到后台常驻。
- 想看完整操作过程时用 `--watch`：窗口打开后每个步骤前停顿（默认 1.5 秒；步骤文案较长时按阅读速度自动延长，最多 5 秒，并随档速同比缩放），页面右上角有控制条（可拖到任意位置，位置按站点记住），可随时暂停/继续，按 0.2 / 0.5 / 0.8 / 1.5 / 2.5 秒五档调快慢；随时能看到当前跑到哪一步，长文案自动换行完整显示，不再截断。每个点击/输入/选择/勾选/悬停动作执行前，会先把目标元素框出来并标上动作（如「点击 · 提交订单」），目标文字最多取 40 字并完整换行展示，停留时间随文字长度延长（最长约 4 秒），停一小会儿再执行，演示时旁边的人也能看清点的是哪；高亮层不拦鼠标，取不到元素位置时静默跳过。控制条和高亮层使用 closed shadow DOM，页面自身的定位器和断言看不到它们，不会出现文本多命中或误点。`impl` 步骤里直接调用 `ctx.page` 的常见 Playwright 动作（点击、输入、选择、勾选、悬停、按键、上传等）也会自动高亮并按档速停顿、响应暂停/继续；`ctx.watch.click/fill/select/check/hover` 仍可用，不会重复停顿，`ctx.watch.pace/highlight` 适合给 `keyboard`/`mouse` 等底层操作补讲解。演示结束后浏览器不会立刻关闭：控制条变成「演示结束 · 通过/失败」，等你看完点右上角「关闭浏览器」才结束；直接关窗口也可以。点「快一点/慢一点」后控制条上的档速文字会立即变化，实际停顿从下一个步骤边界或 impl/`ctx.watch` 动作开始，不会打断当前这一拍；点「暂停/继续」按钮也会立即切换文案，连点不会把状态切回去，页面正在跳转时也不会把演示卡死；暂停期间手动点页面可能让后续步骤对不上。
- 不再需要时用 `stop` 关掉（会顺手清掉该 profile 的 Chrome 缓存，登录态保留），`stop --all` 关掉本机所有项目的。
- 要回到旧的「每次启动、跑完关闭」，在 `browser.yaml` 的 `defaults` 里写 `resident: false`。

运行中途浏览器被关掉，会立即报「测试浏览器在运行过程中被关闭，本次结果无效」（退出码 4），不会当成流程失败去改选择器；直接重跑即可。

### 流程失败了怎么办

失败时会在 `<workspace>/browser/artifacts/` 生成诊断包，里面有失败步骤、截图和页面信息；对 AI 说「看下刚才为什么失败」即可。原来能过、突然稳定失败时，先确认被测前端是不是刚发布了新版本。

### 常见问题

- **提示「请关闭占用该 profile 的 Chrome」**：另一个 Chrome 在用同一个 profile（不是工具自己的常驻浏览器）。关掉它，或加 `--profile` 换一个目录。
- **提示「流程引用了未定义的变量」**：流程里的 `${变量}` 没有来源。在 `<local>/personal.yaml`、`<local>/.env`、`browser.yaml` 的环境里补上，或用 `--var` 传入。
- **`doctor` 提示 Playwright 未安装**：重跑 `<TOOLS_DIR>/bootstrap.ps1` 补装依赖。
- **`doctor` 提示找不到 Chrome**：本机需要自己安装 Chrome，bootstrap 不会装它。

流程文件的完整写法见 `skills/_references/browser-flow-contract.md`。

---

## 十四、Jenkins 发版

说「发版我这个需求的模块到 dev」，AI 会对比当前分支和基线的改动，推断涉及哪些模块，回显给你确认后再触发对应的 Jenkins 任务，并回报每个构建的结果。

### 首次使用

第一次说「发版」时，AI 会依次问：

1. **Jenkins 地址**。
2. **账号**：默认拿你的 git 用户标识问你「是不是这个」，确认后写入本机 `<local>/personal.yaml` 的 `JENKINS_USER`。
3. **token**：不要发在对话里。在 Jenkins 个人设置里单独生成一个可随时吊销的 API token，然后在自己的终端运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/config.py" set-secret JENKINS_TOKEN`。

token 只写进 `<local>/.env` 的 `JENKINS_TOKEN`，不经过对话、不写进命令行，也不会在回复里复述。共享的 `<assets>/jenkins.yaml` 只有地址与 `${JENKINS_USER}` 占位符；账号在本机 `<local>/personal.yaml`。之后运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/jenkins.py" setup --base-url <地址> --user <账号>` 保存配置并验证（stdin 为空时复用 `<local>/.env` 里的 token）。

接着 AI 用 `discover` 列出 Jenkins 上的任务和参数，和你一起把「目录 → 模块 → 任务」对应起来写进共享的 `<assets>/jenkins.yaml`，再按 `git-workflow` 提交进业务仓库。每人只需运行 `project-setup` 生成自己的 `<local>/personal.yaml`，并在 `<local>/.env` 里放自己的 token。

### `jenkins.yaml` 写法

共享文件 `<assets>/jenkins.yaml`，模板见 `skills/_TEMPLATE/jenkins.example.yaml`（只写团队事实与 `${KEY}` 占位符，随业务仓库 git 提交）：

```yaml
jenkins:
  base_url: http://jenkins.example.com
  user: ${JENKINS_USER}
  token_key: JENKINS_TOKEN
baseline: origin/dev
build_timeout_minutes: 30
modules:
  order-service:
    paths: [order-service/]
    jobs: {dev: b2d-order-dev, test: b2d-order-test}
    params: {BRANCH: "{branch}"}
```

| 字段 | 说明 |
| --- | --- |
| `baseline` | 对比基线，改动 = 当前分支相对它的差异（不含未提交的修改） |
| `modules.*.paths` | 改动文件落在这些路径下，就认为涉及该模块，最长前缀优先 |
| `modules.*.jobs` | 环境 → Jenkins 任务名，文件夹里的任务写 `folder/job` |
| `modules.*.params` | 构建参数，`{branch}` 替换为分支名；参数名须与任务定义一致 |
| `build_timeout_minutes` | 等待单个构建完成的上限 |

模块的书写顺序就是触发顺序。`jenkins.py modules` 的 `--repo` 可省略，缺省用当前仓库根；命令默认自动识别当前仓库项目，需要覆盖时才加 `--project <key>`。

### 多个模块怎么构建

默认按顺序把所有模块的任务依次触发、放进 Jenkins 队列，之后统一等结果；这些任务实际是并行还是排队，由 Jenkins 的执行器和任务配置决定，和你在页面上逐个点击一样。前面的失败时，后面的仍会构建。

要「前一个成功才发下一个，失败就停」，对 AI 说「按顺序发，失败就停」，对应 `--sequential`。

### 同一个任务已有构建在排队或运行时

触发前会先查该任务在 Jenkins 队列里排队中的项和正在运行的构建，**只按分支和提交判断是否复用**，其他构建参数不参与：

- **分支**：任务配置了 `{branch}` 参数时，要求 Jenkins 记录的分支（运行中取 `lastBuiltRevision.branch`，排队中取分支参数值）与本次要构建的分支一致；分支不同不动对方构建，本次构建正常入队。任务没有分支参数时固定构建同一分支，同任务即可。
- **排队中的构建**：还没拉代码，开始时会拉取最新远端代码，分支一致就直接复用，输出 `[复用] ... 排队中的构建（队列 #N，开始时会拉取最新代码）` 并跟踪它的结果，不再触发新构建。
- **正在运行的构建**：分支一致后读取 Jenkins Git 插件记录的提交 SHA 和分支（`lastBuiltRevision`），用当前仓库对应远端分支的最新提交（`git ls-remote`）比对：
  - 提交一致：说明已包含最新代码，复用并等待结果，输出 `[复用] ... 正在运行的构建 #N（已包含最新提交 <sha>）`。
  - 提交不一致：不复用，也不停止对方构建，直接另触发一个新构建排在其后，输出 `[新构建] ... 不复用已有构建（基于 <旧提交>，最新提交是 <新提交>）`。
  - 构建记录缺少提交或分支信息、或远端分支无法访问：同样不复用、不停止对方，另触发新构建，并在 `[新构建]` 中说明原因。
- 任务没有分支参数时，运行中的构建以 Jenkins 记录的分支（如 `refs/remotes/origin/test`）为准，比较该远端分支的最新提交。
- 复用已有构建失败时，按那个构建的结果汇报，不自动重发。
- 需要强制重建时，对 AI 说「强制发版」或加 `--force`：无论是否可复用，先取消排队项或停止正在运行的构建再触发新的，输出 `[取消] ...，重新触发`；取消失败会报 `[取消失败]` 并照常触发，本次构建可能排在对方之后。
- 自己的构建被别人取消排队项或停止时，工具会自动接管同任务、同分支的新构建继续等结果（输出 `[接管]`），最后按那个构建的结果通知你；找不到替代构建时才按取消 / ABORTED 报失败。两个人同时发同一个模块时，后发的人会复用先发者的在途构建，不再互相取消。
- `--dry-run` 会用 `[将复用]`、`[将新建]`、`[将取消]`（仅 `--force`）列出计划；读取排队状态或远端分支失败只提示，不阻断发版。

### 安全与权限

- 触发前一定先回显地址、分支、环境、模块和任务、参数，你说「确认」才执行。
- 触发前会检查每个模块有没有所选环境的任务、参数名是否和任务定义一致；有问题则一个都不触发。
- 账号没有某个任务的构建权限（403）时，AI 只提示你联系管理员，不会绕过。
- 触发请求失败后不会自动重试，避免重复构建；要不要重发由你决定。
- token 在对话里提供，会留在对话记录里，所以请用单独生成、可吊销的 API token。

### 常见问题

- **提示 401**：账号或 token 不对，重新提供即可。
- **提示 404**：任务名变了或不存在，让 AI 重跑 `discover` 更新映射。
- **提示某模块没有环境 xxx 的任务**：该模块的 `jobs` 里没写这个环境，补上或换环境。
- **提示任务不认识参数 / 缺少必填参数**：对照 `discover` 的输出修正 `params`。
- **「未映射文件」**：改动文件不属于任何模块（比如文档），不会触发构建；如果其实属于某个模块，补上 `paths`。
- **「未推送提交」不是 0**：Jenkins 构建的是远端代码，先推送再发版。
- **提示「未提交的改动」**：工作区里还有没提交的修改，它们不会被构建，也不计入模块推断；先提交并推送再发版。
