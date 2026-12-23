# 旧 ERP 测试资产包（骨架）

- 聚合仓库 remote：`http://git.hexincorp.cn:36359/ai-devops/erp_code.git`
- 代码目录由多个 `modules/erp_*`、`modules/tms_html` 等子模块聚合而成。
- 仓库内各前端模块的 `.env.development` 提供了旧测试环境线索（待确认具体目标）：
  - 登录：`http://login.hxmis.com:7109`
  - 认证：`http://auth.api.i.hxmis.com:7000`
  - 商户前端 API：`http://mms.api.i.hxmis.com:7010`
  - 其余前端示例：`http://t.hxmis.com:7004/`、`:7006/`、`:7110/`

## 待补充

1. 确认要覆盖的旧 ERP 入口 URL / 环境（开发、测试）。
2. 将新脚本、浏览器流程放到本目录的 `scripts/`、`browser/flows/`。
3. 在 `adapter.yaml`、`browser/browser.yaml` 配置团队事实与 `${变量}` 占位符。
4. 个人账号与密码只填本机 `~/.data-tools/projects/legacy-erp/.env` 或 `personal.yaml`，不要写进本资产包。
