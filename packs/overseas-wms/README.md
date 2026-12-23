# 重构海外仓 WMS 测试资产包（骨架）

- 仓库 remote：`http://git.hexincorp.cn:36359/hexincloud/hexin-wms.git`
- 试用环境 Web：`https://hexin-wms-trial.hexincloud.workers.dev`
- 本地前端：`npm run dev` 后访问 `http://127.0.0.1:5187`
- 仓库已有原生 Playwright E2E 与 Vitest/PG 测试；本资产包用于后续沉淀跨项目复用的浏览器流程与脚本。

## 已知登录线索

- 仓库 `e2e/auth.setup.ts` 使用 API 登录：`POST /api/v1/auth/login`，JSON `{username, password, client: "web"}`，成功判据 `data.signedIn === true`，随后请求 `/api/v1/bootstrap`。
- 仓库 e2e 凭据读取顺序：本地 `.dev` 的 `user`/`user_pwd`、环境变量 `WMS_E2E_USERNAME` / `WMS_E2E_PASSWORD`、或 `node --experimental-strip-types tools/seed-trial.ts` 生成的 `.local/trial-accounts.json`。
- 账号需要能访问“美中海外仓”并具备相关 Y 入口权限（如 Y11/Y12/Y15/Y25/Y44）。

## 待补充

1. 根据实际 UI 登录页或 API 登录方式补齐 `browser/browser.yaml` 与登录脚本。
2. 将需要独立于业务仓库维护的流程/脚本放到 `scripts/`、`browser/flows/`。
3. 账号密码只写本机 `~/.data-tools/projects/overseas-wms/.env` 或 `personal.yaml`，不要写进共享资产包。
