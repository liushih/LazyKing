# 浏览器诊断与自愈

流程失败时，`browser.py run` 会生成诊断包，路径打印在输出里；也可以运行 `browser.py diagnose` 重看最近一份。命令默认自动识别当前仓库项目，需要覆盖时加 `--project <key>`。

## 诊断包内容

诊断包、报告、探索快照、trace 与断点状态都在 `<workspace>/browser/` 下（`<workspace>` 由 `project.py show --json` 得到，按工作副本隔离，同项目不同 clone 各自独立，不进任何 git）。诊断包位于 `<workspace>/browser/artifacts/<流程名>-<时间戳>/`，报告在 `<workspace>/browser/reports/`，探索快照在 `<workspace>/browser/probes/`，trace 在 `<workspace>/browser/traces/`，断点状态在 `<workspace>/browser/state/`：

| 文件 | 内容 |
|---|---|
| `diagnosis.md` | 失败步骤、期望/实际、当前 URL、页面标题、接口异常（如有）、步骤耗时、建议动作 |
| `failure.png` | 失败瞬间截图（截图失败时可能缺失） |
| `page.html` | 当前 DOM |
| `requests.json` | 最近请求，Cookie / Authorization / Set-Cookie 已脱敏 |
| `console.log` | 前端报错与告警 |
| `flow.snapshot.yaml` | 本次执行的流程副本 |
| `run.log` | 每步状态与耗时 |
| `trace.zip` | 加 `--trace` 且流程失败时生成 |

诊断包最多保留 10 份、7 天；探索快照同样按 10 份 / 7 天清理，报告保留最近 20 份。每次 `run` / `probe` 开始时会自动清理；同一流程再次通过时，它之前的失败诊断包会立即删除。测试任务收尾不想留任何诊断时，运行 `browser.py clean`，会清空全部诊断包、探索快照和 trace，并清空 profile 缓存（登录态保留）。

## 自愈顺序

```text
run 失败
→ 读 diagnosis.md 和产物
→ 判断属于哪类：
   选择器变化 / 等待信号不对 / 接口路径变化 / 前置条件缺失 / 登录失效
→ 修改 flow YAML；复杂交互抽到 impl
→ 重跑，直到退出码 0
→ 控件操作失败时追加或累加 <assets>/browser/controls.md
→ 出现新坑追加到 <assets>/browser/pitfalls.md
→ 只以退出码 0 报通过
```

判断提示：

- `diagnosis.md` 里「命中 N 个」→ 选择器太宽，收窄到 `data-testid`、行内 `in` 或精确文本。
- `diagnosis.md` 里有「接口异常」→ 接口已经报错（HTTP 错误、业务码或网络失败），优先排查后端或入参；确属预期（反向用例、无关的后台轮询）时，在步骤加 `allow_api_error` 或在 `api_watch.ignore` 里登记。
- `wait_response` 超时 → 打开 `requests.json` 看实际接口路径和状态码。
- `wait_visible` 超时 → 看 `page.html` 和截图，确认元素是否更换了容器或 testid。
- `diagnosis.md` 有「显示问题」→ 先看 `failure.png` 和清单：字段漏渲染补前端，值为空查接口/渲染条件，被裁切调容器或列宽；允许省略的记为放行项并写入坑库。
- 登录失败 → 确认 `success.url_path` 只比 pathname，且 profile 未被其他 Chrome 占用。
- 页面跳到了预期外的 URL → 先补前置条件或等待信号，不要加固定 sleep。

## 坑库格式

`<assets>/browser/pitfalls.md` 沿用四段式：

```markdown
## P1 侧边栏也有「查询」按钮

- 现象：点击查询后列表没刷新，实际点到了侧边栏
- 原因：文本选择器同时命中侧边栏和页面按钮
- 绕法：用 `{testid: ...}` 或 `{in: row, ...}` 限定范围
- 适用：所有带同名侧边栏按钮的页面
```

追加前按「现象」去重；同一现象更新绕法，不新增重复条目。

## 记忆边界

- 共享文件（`<assets>/browser/browser.yaml`、`<assets>/browser/flows/*.yaml`、`<assets>/browser/controls.md`、`<assets>/browser/pitfalls.md` 与 `<assets>/scripts/`）写完后：外部资产包（`assets_source: pack`）由维护人用 `scripts/project.py pack` 打包分发；旧布局 `.data-tools/` 按 `git-workflow` 提交进业务仓库，不要用 `git add -f` 绕过 `.gitignore`。运行产物不进业务仓库，也不进资产包。
- 运行产物（profile、报告、诊断包、探索快照、trace、断点状态）在 `<workspace>/browser/`，只在本机、不进任何 git；同项目不同 clone 各自独立。
- 凭据只放 `<local>/.env`，个人非敏感值放 `<local>/personal.yaml`。
