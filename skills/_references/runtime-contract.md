# runtime 契约

`scripts/run.py` 读取项目资产目录下的 `adapter.yaml`，按 entity 的 steps 顺序执行。

## 路径

- `<TOOLS_DIR>`：本机全局安装的 LazyKing 工具目录。渲染后的技能入口已替换为实际路径；仍是字面占位符时按 `DATA_TOOLS_DIR` 环境变量 > `<TOOLS_DIR>/.local/config.yaml` 的 `tools_dir` 解析，仍找不到就提示运行 LazyKing 的 `setup.ps1`。详见 `project-layout.md`。
- 项目身份与路径由 `scripts/project.py show --json` 打印，技能与运行时共用同一套解析：
  - `key`：由当前仓库 git remote 归一化得到的项目 key；需要覆盖时用 `--project <key>` 或 `DATA_TOOLS_PROJECT_KEY`。
  - `<assets>` = `project.py show --json` 的 `assets`：项目共享资产，读 `pack.yaml`（外部包）、`adapter.yaml`、`impl` 脚本、`pitfalls.md`；外部资产包优先，旧布局 `.data-tools/` 兜底。
  - `<local>` = `<TOOLS_DIR>/.local/projects/<key>/`：本机私有目录，读 `personal.yaml`、`.env`、`.token.json`；`DATA_TOOLS_HOME` 可覆盖本机私有根。
  - `<workspace>` = `<local>/workspaces/<工作副本id>/`：本机工作副本运行目录，写 `ledger.csv`、`state.json`、`reports/`、`browser/` 运行产物；`DATA_TOOLS_WORKSPACE` 可覆盖工作副本 id。

目录布局、Python 检查、bootstrap 与 update 细节见 `project-layout.md`。

## 配置值来源

加载器把 `<local>/personal.yaml`（个人非敏感值）与 `<local>/.env`（密钥）合并后做变量替换；同名键以 `.env` 为准。整个值就是 `${KEY}` 且解析结果是列表或对象时，保留原始类型；嵌入更大字符串时只接受字符串值。共享 yaml 只写团队事实与占位符，个人值缺失时先运行 `project-setup`。

## 步骤语义

| 类型 | 行为 | 失败条件 |
|---|---|---|
| `call` | 替换变量后发出一次请求，结果存 `values[id]` | HTTP ≥ 400，或网络重试耗尽 |
| `poll` | 循环请求，直到 `until` 表达式为真 | 超过 `timeout` 秒 |
| `impl` | 加载 `<assets>/<路径>`（如 `<assets>/scripts/x.py:func`），调用 `func(ctx, None)` | 文件或函数不存在，或函数抛错 |

## 变量替换

- `${ctx.external_no}`：取上下文字段
- `${prev.create.orderId}`：取指定步骤的产出字段
- 整个字符串就是一个引用时，保留原始类型（数字、对象）；否则按字符串拼接

## 批量

- `--count` 目标数量，`--workers` 并发数
- 分片规则：`todo[i::workers]`
- 每完成或失败写一行台账 `<workspace>/ledger.csv`；同一 `--run-id` 重跑会跳过 `status=done`

## 上下文

adapter 步骤的 `ctx` 是字典：

```python
{"external_no": "...", "values": {"create": {...}}, "stage": "create", "env": {}, "stop_at": "DONE"}
```

`stage` 在每步完成后更新，失败时用于定位。

浏览器流程的 `impl` 使用 `ctx` 对象，字段见 `browser-flow-contract.md`：`project_dir`（= `<assets>`，兼容旧名）、`assets_dir`、`local_dir`、`workspace_dir`、`data_home`（= `<local>`）、`evidence`（关键结果截图，见 `browser-flow-contract.md` 第 9 节）。

## 不做的事

- 不自动提交数据库事务
- 不自动补偿失败步骤
- 不判断业务数据是否合理
