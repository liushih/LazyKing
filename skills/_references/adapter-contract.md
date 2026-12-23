# 适配层契约（adapter.yaml）

位置：`<assets>/adapter.yaml`（`project.py show --json` 的 `assets`；外部资产包或旧布局 `<仓库>/.data-tools/`）。个人非敏感值与密钥写 `<local>/personal.yaml` 与 `<local>/.env`（`<local>` = `<TOOLS_DIR>/.local/projects/<项目key>/`）。同目录的示例文件 `adapter.example.yaml` 沿用模板说明；共享文件只写团队事实与 `${KEY}` 占位符。

## 顶层字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `version` | 是 | 当前只接受 `1` |
| `project` | 否 | 可选展示标签，不参与项目身份识别；项目 key 由当前仓库 git remote 决定 |
| `envs` | 是 | 环境 → `{ base_url, db_prefix, database? }` |
| `auth` | 否 | `{ type: none \| custom, impl? }` |
| `entities` | 是 | 业务对象 → 定义，不能为空 |
| `pitfalls` | 否 | 坑列表，也可放 `<assets>/pitfalls.md` |

## entity

| 字段 | 必填 | 说明 |
|---|---|---|
| `description` | 否 | 业务名称 |
| `stop_at` | 否 | 目标状态 |
| `id_rule` | 否 | 幂等键模板，可用 `{run_id}` `{idx:04d}` |
| `steps` | 是 | 至少一步 |
| `verify` | 否 | `{ sql, expect }`，执行后校验 |

## step

`call`、`poll`、`impl` 三者**必须且只能有一个**。

| 字段 | 说明 |
|---|---|
| `id` | 步骤名，产出写入 `ctx.values[<id>]` |
| `call` | `"POST /path"` 或 `"GET /path"` |
| `poll` | 同上，循环直到 `until` 为真 |
| `until` | **Python 表达式**，可用 `resp`（响应）与 `ctx`（上下文） |
| `timeout` | 轮询超时秒数，默认 60 |
| `before` | 先执行的步骤 id 列表 |
| `impl` | `"scripts/x.py:func"`，相对 `<assets>/` 解析，调用 `func(ctx, None)` |
| `body` | 请求体，支持 `${ctx.xxx}` 与 `${prev.<step>.<field>}` |
| `params` | 查询参数，替换规则同 `body` |

`body` / `params` 的键名要加引号。YAML 会把 `no`、`yes`、`on`、`off`、`true`、`false` 解析成布尔，
写成 `no:` 实际是 `false:`；加载时会直接报错提示加引号。

## 四条规则

1. 只写结构，值一律 `${VAR}`；值只来自 `<local>/personal.yaml` 与 `<local>/.env`（`.env` 覆盖同名键）
2. `pitfalls.md` 只追加，条目带 `id`
3. 所有文件带 `version`，便于迁移
4. 声明式优先，表达不了才写 `impl`

## 示例

见 `skills/_TEMPLATE/adapter.example.yaml`。
