# 资产包收进 LazyKing 仓库与默认路径相对化（设计）

## 意图

把各业务的共享测试资产包（配置、流程、脚本）从外部目录收进 LazyKing 仓库的 `packs/`，本机私有数据（账号密码、令牌、运行产物）收进 `<LazyKing>/.local/`（整体 gitignore），让 LazyKing 仓库成为开箱即用的家。分享时只需打包 `packs/`，接收方 clone LazyKing 后把 zip 解压到仓库根目录即可使用，不依赖任何本机绝对路径。

## 目标 / 非目标

- 目标：默认路径由工具自身位置推导，换机器免配置；zip 内不含密码和本机路径；手动右键压缩 `packs/` 也安全。
- 非目标：不改变现有 `pack.yaml` 字段与 `${VAR}` 占位机制；不自动提交或推送业务仓库；不删除旧位置文件（只复制迁移，旧目录留给用户自行清理）。

## 决策

1. **目录布局**

```text
<LazyKing>/
├── packs/<key>/          # 共享资产包，可提交 git、可打包分享
└── .local/               # 本机私有，整目录 gitignore
    ├── config.yaml / repos.yaml / .update-check.json / backups/
    └── projects/<key>/{personal.yaml,.env,.token*.json,workspaces/...}
```

2. **默认值由代码推导**（`runtime/config.py`）
   - `tool_root()` = `runtime/` 上一级目录，即 LazyKing 仓库根。
   - `assets_root()` 优先级：`DATA_TOOLS_ASSETS_DIR` > `.local/config.yaml` 的 `assets_dir` > `<tool_root>/packs`。
   - `data_home()` 优先级：`DATA_TOOLS_HOME` > `<tool_root>/.local`。
   - `setup.ps1` 把 `config.yaml` 写到 `<tool_root>/.local/config.yaml`，只写 `tools_dir`。

3. **打包与导入**
   - `project.py pack` 生成的 zip 内路径为 `packs/<key>/...`，解压到 LazyKing 根目录即落位。
   - 新增 `project.py pack --all --output <zip>`：把 `packs/` 下全部有效项目包打进一个 zip。
   - `import-pack` 继续支持单包 zip（含 `packs/<key>/` 前缀），多包 zip 直接解压到仓库根。
   - 打包与导入都扫描共享文件中的本机绝对路径（Windows 盘符路径、UNC、`/Users/`、`/home/`），发现即拒绝并列出文件与行号。

4. **防误提交**：根 `.gitignore` 增加 `.local/`，并为 `packs/**` 忽略 `personal.yaml`、`ledger.csv`、`state.json`、`*_state*.json`、浏览器运行目录；允许 `packs` 下的 png 测试素材。

5. **边界说明**：README、CONTRIBUTING、docs/usage.md、`skills/_references/project-layout.md` 等描述路径的文档同步改为新默认值，旧 `~/.data-tools` 与外部 `assets_dir` 仅作为未被新默认覆盖时的兼容选项。

## 本机迁移

- 复制 `D:\data-tools-assets\*` → `D:\project\LazyKing\packs\`。
- 复制 `~/.data-tools/projects`、`repos.yaml` → `D:\project\LazyKing\.local\`；`config.yaml` 只保留 `tools_dir`（去掉绝对路径 `assets_dir`）。
