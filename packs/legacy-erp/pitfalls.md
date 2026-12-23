# 旧 ERP 测试注意事项

- 旧 ERP 各子模块有独立的环境文件和历史硬编码密钥；不要把仓库里的 `.env.example` / `.env.development` 中的密码、数据库账号复制到本资产包。
- 确认入口前端后，把对应 URL 作为团队事实写入 `browser/browser.yaml` 或 `adapter.yaml`。
