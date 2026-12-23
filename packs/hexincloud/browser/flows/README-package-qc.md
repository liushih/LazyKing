# 包裹质检浏览器流程（可复跑）

远端 dev：`--env dev`（http://192.168.66.11）；本地前端：`--env demo`（需先 `npm run dev -- --config vite.demo.config.ts --port 5173`）。
统一用观看模式：`--watch`，页面右上角可暂停/调速。

## 一条命令跑完整链路

```bash
<tools>/.venv/Scripts/python.exe <tools>/scripts/browser.py run \
  --flow package-qc-demo-full --env dev --watch
```

默认 profile 位于本机工作区 `<workspace>/browser/profiles/<env>`；需要独立 profile 时传绝对路径，
例如 `<workspace>/browser/profiles/demo`（工作区路径见 `project.py show --json`）。

每次自动挑一张新的待审核订单（dev 有大量导入单），生成新包裹，链路：
保存质检要求 → 转仓 → 完成拣货 → 待核单通知质检 → 分配 → 执行提交（含 1 件疵品）
→ 绑定供应商 → 仓储确认。结束时打印最终质检单状态（库存够为 `pkg_completed`）。

## 分段流程

| 流程 | 用途 | 入参 |
| --- | --- | --- |
| `package-qc-demo` | 造包裹 + 保存要求 + 转仓 + 通知质检 | 无 |
| `package-qc-demo-after` | 待分配 → 分配 → 执行提交 → 绑定 → 仓储确认 | `qc_no` |
| `package-qc-demo-finish` | 待执行 → 执行提交 → 绑定 → 仓储确认 | `qc_no` |
| `package-qc-demo-bind` | 待绑定 → 绑定供应商 → 仓储确认 | `qc_no` |
| `package-qc-biz` | 业务确认（只发合格品），库存不覆盖时使用 | `qc_no` |

前置/中间造数：`scripts/package_qc_demo_prep.py`
（挑单、生成包裹、补发货仓/物流/跟踪号、读转仓出库单、完成拣货、读建单结果）。

## 页面交互要点（与当前详情页代码一致）

- 详情页签：基本信息 / 质检执行 / 流转记录。**执行前必须点「质检执行」页签**，`添加疵品行` 在该页签内，默认停在基本信息时元素在 DOM 但不可见。
- 提交结果（`提交PackageQc`）后 `returnToList()` 回列表；疵品数 > 需检数 50% 会弹 ElMessageBox 确认。
- 分配后远端构建会返回列表，需要重新打开详情再执行。
- 绑定供应商、业务确认都是 `standard-modal`（不是 `el-dialog`）；确定按钮在 `.standard-modal-footer .query-btn-primary`。
- 仓储确认走 `$modal.confirm('确认仓储疵品数？')`；库存够复核数 → 直接完成并按只发合格品生成疵品调拨；不够 → 业务确认。
- 远端部署与当前分支的文案差异：详情标签为「质检部备注:」（带冒号），等待信号用 `:has-text('质检部备注')` 兼容。

## 加工侧接入后

通知质检会新增加工出库/加工入库来源，`package-qc-demo` 里的通知步骤需要按来源加分支；
加工前/加工后质检的建单字段与确认规则见 `docs/migration/包裹质检/`。
