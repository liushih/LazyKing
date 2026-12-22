# 项目身份、工作副本与全局安装实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 去掉每个业务项目的接入步骤，改用 git remote 识别项目；共享脚本与配置随业务仓库 git 走，私有数据留在用户目录，同项目多份 clone 的运行数据按工作副本隔离；工具只全局装一次。

**Architecture:** 新增 `runtime/project.py` 统一定义项目身份（归一化 git remote）、工作副本 id（仓库目录名 + 路径哈希）和四个路径（`root` / `assets` / `local` / `workspace`）。所有 runtime 与 CLI 按「读共享配置取 `assets`、读个人值与密钥取 `local`、写运行产物取 `workspace`」改造；`scripts/install.py` 只写各 AI 工具的用户级全局入口；旧布局由 `scripts/migrate_project.py` 一次性搬运。

**Tech Stack:** Python 3.11+、PyYAML、pytest、PowerShell（`.ps1` 安装/更新脚本）、git 命令行。

**Spec:** [docs/superpowers/specs/2026-12-22-project-identity-and-global-install-design.md](../specs/2026-12-22-project-identity-and-global-install-design.md)

## Global Constraints

- 平台以 Windows 11 为主，保留 `.ps1` 脚本；Python 跨平台写法沿用现有风格（`Path`、`encoding="utf-8"`）。
- 不新增第三方依赖（沿用现有 `requirements.txt`）。
- 测试命令：`.venv/Scripts/python.exe -m pytest tests -q`；敏感信息检查：`.venv/Scripts/python.exe scripts/check_secrets.py`。
- 密钥与个人值不得写入 `<仓库>/.data-tools/`；任何工具输出、日志、测试失败信息不得回显密钥值。
- 技能命令块保持单行，行尾不得有反斜杠续行（`tests/test_skills.py` 会拦）。
- 版本号：本次是不兼容改动，版本为 `3.0.0`。在 Task 1 提交时运行 `.venv/Scripts/python.exe scripts/bump_version.py 3.0.0` 同步三个插件清单，并把清单放进该提交，提交信息以「并升版本至 3.0.0」结尾；后续任务不再手改版本号。
- 不改写 LazyKing 仓库边界：本仓库仍只放通用工具代码与规则。
- 不自动推送；不自动提交迁移工具搬运的业务仓库文件。

## Review Focus

1. **不在仓库根或不在 git 仓库时运行**：在仓库子目录应定位到仓库根，在非 git 目录应明确报错而不是把文件写到当前目录。由 Task 1 的 `test_detect_from_subdirectory`、`test_resolve_error_outside_git` 与 Task 3-5 的 CLI 测试钉住。
2. **remote 边界写法与缺失**：ssh/scp/端口/大写/子组应归一到同一 key；`file://`、本地路径、无 remote 必须报错，不能拿目录名兜底导致两个项目撞 key。由 Task 1 的 `test_normalize_remote_cases`、`test_normalize_remote_rejects_local`、`test_resolve_without_remote_raises` 钉住。
3. **`DATA_TOOLS_HOME` 指向共享资产目录**：若指向当前仓库 `.data-tools/` 或其子目录，必须拒绝，否则 `local`/`workspace` 私有文件会写进待提交目录。由 Task 1 的 `test_data_tools_home_inside_assets_rejected` 钉住。
4. **同项目两份 clone 与迁移冲突**：两份 clone 共用项目级 `personal.yaml`/`.env`、分开 workspace 运行数据；迁移第二份 clone、目标已存在且内容不同、重复迁移都不能覆盖已有个人文件或丢数据。由 Task 5 的 `test_two_workspaces_isolated`、Task 8 的 `test_migrate_second_clone_shares_personal`、`test_conflict_keeps_existing_and_backs_up`、`test_migrate_is_idempotent` 钉住。
5. **迁移后误提交私密内容**：共享目录文件含个人字面值、绝对路径或疑似密钥时，迁移必须报告风险、退出码 3，且不打印提交指引。由 Task 9 的 `test_migrate_reports_drift_and_withholds_commit_hint`、`test_migrate_flags_secret_pattern` 钉住。

---

### Task 1: 项目身份与路径解析核心

**Files:**
- Create: `runtime/project.py`
- Create: `scripts/project.py`
- Modify: `runtime/config.py`（只改 `data_home()`；旧 `project_dir()`/`resolve_project()` 暂留到 Task 10 删除）
- Modify: `tests/conftest.py`（新增 `make_repo`、`project_env` 夹具）
- Create: `tests/test_project.py`
- Modify: `tests/test_config.py`
- Modify: `.claude-plugin/plugin.json`、`.cursor-plugin/plugin.json`、`.codex-plugin/plugin.json`（只通过 `bump_version.py`）

**Interfaces:**
- Consumes: `runtime/config.py` 的 `load_env` / `load_values` / `substitute`（保持不变）。
- Produces:
  - `runtime/project.py`：`ProjectError(config.ConfigError)`；`@dataclass(frozen=True) Project(key: str, root: Path, assets: Path, local: Path, workspace: Path)`；`normalize_remote(url: str) -> str`；`validate_key(key: str) -> str`；`workspace_id(root: Path) -> str`；`detect_project(cwd: Path | None = None) -> Project`；`resolve_project(explicit: str | None = None, cwd: Path | None = None) -> Project`；`register_repo(key: str, root: Path) -> None`；`lookup_repo_path(key: str) -> Path | None`；`resolve_repo_ref(entry: str, current: Project | None = None) -> Path | None`。
  - `runtime/config.py`：`data_home() -> Path` 返回 `DATA_TOOLS_HOME` 或 `Path.home() / ".data-tools"`（不再向上查找 `.data-tools/`）。
  - `tests/conftest.py`：`make_repo` 夹具（参数 `name="repo"`, `remote="https://github.com/demo/app.git"`，返回 `tmp_path/"repo"` 等 git 仓库路径）；`project_env` 夹具（设置 `DATA_TOOLS_HOME=tmp_path/"home"`、chdir 到 `make_repo()` 仓库、返回 `resolve_project()` 的 `Project`，并保证 `root`、`assets`、`local`、`workspace` 目录已创建）。

- [ ] **Step 1: 在 `tests/conftest.py` 增加夹具，并写 `tests/test_project.py` 的失败测试**

```python
import pytest
from runtime.project import (
    Project, ProjectError, normalize_remote, validate_key,
    workspace_id, detect_project, resolve_project, resolve_repo_ref,
)

@pytest.mark.parametrize("url,key", [
    ("https://github.com/Foo/Bar.git", "github.com/foo/bar"),
    ("git@github.com:Foo/Bar.git", "github.com/foo/bar"),
    ("ssh://git@git.example.com:2222/team/hexincloud.git", "git.example.com/team/hexincloud"),
    ("http://user:pw@host/a/b/", "host/a/b"),
    ("git://host/group/sub/repo.git", "host/group/sub/repo"),
])
def test_normalize_remote_cases(url, key):
    assert normalize_remote(url) == key

@pytest.mark.parametrize("bad", ["", "C:\\repo", "file:///C:/repo", "/tmp/repo", "relative/path"])
def test_normalize_remote_rejects_local(bad):
    with pytest.raises(ProjectError):
        normalize_remote(bad)

def test_validate_key_rejects_unsafe():
    for bad in ["", "a//b", "../x", "host/CON", "host/a:b", "host/a*b"]:
        with pytest.raises(ProjectError):
            validate_key(bad)
    assert validate_key("GitHub.com/Foo/Bar") == "github.com/foo/bar"

def test_workspace_id_stable_and_distinct(tmp_path):
    a = tmp_path / "hexincloud"; b = tmp_path / "hexincloud-dev"
    a.mkdir(); b.mkdir()
    assert workspace_id(a) == workspace_id(a)
    assert workspace_id(a).startswith("hexincloud-")
    assert workspace_id(a) != workspace_id(b)

def test_resolve_detects_key_and_paths(make_repo, tmp_path, monkeypatch):
    home = tmp_path / "home"; home.mkdir()
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    repo = make_repo("repo", "git@github.com:Foo/Bar.git")
    p = resolve_project(cwd=repo)
    assert p.key == "github.com/foo/bar"
    assert p.root == repo.resolve()
    assert p.assets == repo.resolve() / ".data-tools"
    assert p.local == home.resolve() / "projects" / "github.com" / "foo" / "bar"
    assert p.workspace.parent == p.local / "workspaces"

def test_detect_from_subdirectory(make_repo, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path / "home"))
    repo = make_repo()
    sub = repo / "src" / "pkg"; sub.mkdir(parents=True)
    assert resolve_project(cwd=sub).root == repo.resolve()

def test_resolve_error_outside_git(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path / "home"))
    with pytest.raises(ProjectError, match="git"):
        resolve_project(cwd=tmp_path)

def test_resolve_without_remote_raises(make_repo, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path / "home"))
    with pytest.raises(ProjectError):
        resolve_project(cwd=make_repo("local", remote=None))

def test_explicit_and_env_overrides(make_repo, tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path / "home"))
    repo = make_repo()
    assert resolve_project("DEMO", cwd=repo).local.name == "demo"
    monkeypatch.setenv("DATA_TOOLS_PROJECT_KEY", "other/repo")
    assert resolve_project(cwd=repo).key == "other/repo"
    assert resolve_project("explicit", cwd=repo).key == "explicit"
    monkeypatch.setenv("DATA_TOOLS_WORKSPACE", "ws-fixed")
    assert resolve_project(cwd=repo).workspace.name == "ws-fixed"

def test_data_tools_home_inside_assets_rejected(make_repo, tmp_path, monkeypatch):
    repo = make_repo()
    monkeypatch.setenv("DATA_TOOLS_HOME", str(repo / ".data-tools"))
    with pytest.raises(ProjectError, match="DATA_TOOLS_HOME"):
        resolve_project(cwd=repo)

def test_registry_roundtrip(make_repo, tmp_path, monkeypatch):
    home = tmp_path / "home"; monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    repo = make_repo()
    p = resolve_project(cwd=repo)
    assert (home / "repos.yaml").exists()
    assert lookup_repo_path(p.key) == repo.resolve()
    assert resolve_repo_ref(p.key, current=p) == repo.resolve()
    assert resolve_repo_ref("github.com/demo/missing") is None
```

`tests/test_config.py`：删除 `test_resolve_project_*`、`test_data_home_finds_*`、`test_data_home_env_beats_project_local`；新增断言 `data_home()` 在未设 `DATA_TOOLS_HOME` 时等于 `Path.home()/".data-tools"`（用 `monkeypatch.setattr(Path, "home", lambda: tmp_path)`），即使 `tmp_path/.data-tools` 存在也不再返回它。

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_project.py tests/test_config.py -q`
Expected: FAIL（`No module named runtime.project` / 缺少夹具）。

- [ ] **Step 3: 实现 `runtime/project.py` 与 `runtime/config.py` 的 `data_home()`**

规则（来自设计 6.1-6.4）：

- `normalize_remote`：拒绝空串、带盘符路径、`/` 开头、`file://`；支持 `scheme://[userinfo@]host[:port]/path`、`git@host:path`（scp 风格需先排除 Windows 盘符正则 `^[A-Za-z]:[\\/]`），结果 `host/path`，host/path 全部小写，去末尾 `.git` 与首尾 `/`，去掉 userinfo 与端口；path 为空或校验失败抛 `ProjectError`。
- `validate_key`：按 `/` 分段，拒绝空段、`.`、`..`、字符 `<>:"\|?*`、控制字符、Windows 保留名（`CON PRN AUX NUL COM1-9 LPT1-9`，大小写不敏感）；返回 `key.lower()`。
- `workspace_id(root)`：`name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(root).resolve().name).strip("._") or "repo"`；`digest = sha1(os.path.normcase(str(Path(root).resolve())).replace("\\", "/").encode("utf-8")).hexdigest()[:8]`；返回 `f"{name}-{digest}"`。
- `detect_project(cwd=None)`：`git -C <cwd> rev-parse --show-toplevel` 找根；失败抛 `ProjectError("不在 git 仓库内：请在业务仓库里运行，或用 --project 指定项目")`。key 取 `git -C root remote get-url origin`；无 origin 时若 `git remote` 只有一个则用它，否则抛 `ProjectError`；`normalize_remote` 失败原样透传。默认 `assets = root / ".data-tools"`、`local_home = config.data_home().resolve()`；若 `local_home == assets.resolve()` 或 `assets.resolve() in local_home.parents`，抛 `ProjectError("DATA_TOOLS_HOME 不能指向仓库的 .data-tools/ 共享资产目录；请改到独立目录，例如 <仓库>/.data-tools-local")`；`local = local_home / "projects" / *key.split("/")`；工作副本 id 取 `DATA_TOOLS_WORKSPACE`（单段校验）否则 `workspace_id(root)`；`workspace = local / "workspaces" / ws`。
- `resolve_project(explicit=None, cwd=None)`：先按 `detect_project` 逻辑拿 root 与自动 key；key 优先级 `explicit` > `DATA_TOOLS_PROJECT_KEY` > 自动 key（显式值走 `validate_key`）；构造 `Project` 后调用 `register_repo`（捕获 `OSError` 忽略）。
- `register_repo`：读写 `config.data_home() / "repos.yaml"`，结构 `{"repos": {key: [str(root), ...]}}`，同路径去重并放最前，先写 `.tmp` 再 `replace`。
- `lookup_repo_path(key)`：读 `repos.yaml`，返回该 key 第一个仍存在的目录 `Path`，否则 `None`；文件损坏按无注册处理。
- `resolve_repo_ref(entry, current=None)`：含 `://`、`file://` 或匹配 scp 风格（非盘符）则 `normalize_remote(entry)`，否则 `validate_key(entry)`；得到 key 后若 `current is not None and key == current.key` 返回 `current.root`，否则 `lookup_repo_path(key)`；`ProjectError` 或找不到返回 `None`。

`runtime/config.py`：`data_home()` 改为只读 `DATA_TOOLS_HOME` 或 `Path.home()/".data-tools"`；删除仅被旧逻辑使用的 `_find_up`。

- [ ] **Step 4: 实现 `scripts/project.py`**

`main(argv=None)` 支持 `show [--json] [--project KEY]`：调用 `resolve_project(args.project)`；文本输出 `key/root/assets/local/workspace` 五行；`--json` 输出 JSON 对象，字段 `key`、`root`、`assets`、`local`、`workspace`（字符串路径）与 `assets_exists`（bool）；`ProjectError` 打印 `[配置] <消息>` 到 stdout 返回 2。补 `tests/test_project.py::test_cli_show_json`（在 `project_env` 下运行 `scripts.project.main(["show", "--json"])`，`json.loads` 后断言四个路径）与 `test_cli_show_outside_git_returns_2`。

- [ ] **Step 5: 运行测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_project.py tests/test_config.py -q`
Expected: PASS。

- [ ] **Step 6: 升版本并提交**

Run: `.venv/Scripts/python.exe scripts/bump_version.py 3.0.0` 然后 `.venv/Scripts/python.exe -m pytest tests/test_version_sync.py -q`（PASS）。

```bash
git add runtime/project.py scripts/project.py runtime/config.py tests/conftest.py tests/test_project.py tests/test_config.py .claude-plugin .cursor-plugin .codex-plugin
git commit -m "feat: 以 git remote 识别项目并拆分项目资产与本机私有路径，并升版本至 3.0.0"
```

---

### Task 2: 个人配置与检查拆分到共享资产 / 本机私有目录

**Files:**
- Modify: `runtime/personal.py`
- Modify: `scripts/config.py`
- Modify: `tests/test_personal_config.py`、`tests/test_personal_config_cli_errors.py`、`tests/test_config_cli.py`

**Interfaces:**
- Consumes: `runtime.project.Project`、`runtime.project.resolve_project`、`runtime.config.load_env` / `write_env_key`。
- Produces（全部以 `Project` 为第一参数，删除 `home` 参数和按 `project_id` 字符串查找目录的逻辑）：
  - `personal.check(project: Project, capability: str | None = None) -> CheckReport`
  - `personal.set_value(project: Project, values: dict[str, str], *, allow_unknown: bool = False) -> list[str]`
  - `personal.set_secret(project: Project, key: str, value: str) -> None`
  - `personal.write_known_value(project: Project, key: str, value: Any) -> None`
  - `personal.build_example(project: Project) -> dict[str, KeySpec]`
  - `personal.write_example(project: Project, *, force: bool = False) -> Path | None`
  - `personal.secret_candidates(project: Project) -> set[str]`
  - `scripts/config.py --project` 变为可选；`check`/`set`/`set-secret`/`example` 命令不变。

- [ ] **Step 1: 改写 `tests/test_personal_config.py` 的 `_project` 夹具并新增拆分断言**

`_project` 改为返回 `Project`：共享 yaml、`personal.example.yaml`、`.env.example` 写到 `tmp_path/"repo/.data-tools"`（`assets`）；`personal.yaml`、`.env` 写到 `tmp_path/"home/projects/demo"`（`local`）。转换现有测试里的 `personal.check("demo", ..., home=tmp_path)` 为 `personal.check(project, ...)`，写入目标同理。新增：

```python
def test_set_value_writes_local_personal_not_assets(project):
    (project.assets / "personal.example.yaml").write_text(
        "version: 1\nkeys:\n  USER_TAG: {}\n", encoding="utf-8")
    personal.set_value(project, {"USER_TAG": "lsh"})
    assert (project.local / "personal.yaml").exists()
    assert not (project.assets / "personal.yaml").exists()

def test_write_example_writes_assets(project):
    (project.assets / "git_hosts.yaml").write_text("user_tag: ${USER_TAG}\n", encoding="utf-8")
    path = personal.write_example(project)
    assert path == project.assets / "personal.example.yaml"

def test_set_secret_writes_local_env(project):
    (project.assets / ".env.example").write_text("TOKEN=\n", encoding="utf-8")
    personal.set_secret(project, "TOKEN", "x")
    assert (project.local / ".env").read_text(encoding="utf-8") == "TOKEN=x\n"
    assert not (project.assets / ".env").exists()

def test_deprecated_keys_not_in_defaults():
    assert "REPO_PATH" not in personal.KEY_DEFAULTS
    assert "REPORT_REPOS" not in personal.KEY_DEFAULTS
```

`tests/test_personal_config_cli_errors.py` 与 `tests/test_config_cli.py` 改用 `project_env` 夹具（在 git 仓库中 chdir、`DATA_TOOLS_HOME` 指向临时 home），命令可省略 `--project`；增加一个断言：省略 `--project` 时 `config.py check` 能找到自动识别的项目。

- [ ] **Step 2: 运行失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_personal_config.py tests/test_personal_config_cli_errors.py tests/test_config_cli.py -q`
Expected: FAIL（签名不匹配 / 文件位置不对）。

- [ ] **Step 3: 实现 `runtime/personal.py` 与 `scripts/config.py`**

- `_scan(capability, assets, local)`：共享文件、example 文件从 `assets` 读；引用的值从 `local` 的 `personal.yaml`/`.env` 取；其余漂移规则不变。
- `_base`/`_personal_path` 等辅助改为 `project.assets`（共享）与 `project.local`（私有）；`set_value` 需先创建 `project.local` 目录；写入 `personal.yaml` 用现有 `_atomic_write_text(..., private=True)`。
- `write_example` 写到 `project.assets / "personal.example.yaml"`。
- `KEY_DEFAULTS` 删除 `REPO_PATH`、`REPORT_REPOS` 两项。
- `scripts/config.py`：`parser.add_argument("--project")`（去掉 `required=True`），`main` 里先 `try: project = resolve_project(args.project) except ProjectError as exc: print(f"[配置] {exc}"); return EXIT_CONFIG`，把 `args.project` 换成 `project` 传给各 `_cmd_*`；`_cmd_example` 等同步。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_personal_config.py tests/test_personal_config_cli_errors.py tests/test_config_cli.py -q`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add runtime/personal.py scripts/config.py tests/test_personal_config.py tests/test_personal_config_cli_errors.py tests/test_config_cli.py
git commit -m "refactor: 个人配置检查读写拆分到项目资产与本机私有目录"
```

---

### Task 3: 造数与数据库访问走新路径

**Files:**
- Modify: `runtime/adapter.py`
- Modify: `scripts/run.py`、`scripts/query.py`、`scripts/mongo.py`、`scripts/redis.py`
- Modify: `tests/test_adapter.py`、`tests/test_run_cli.py`、`tests/test_query_cli.py`、`tests/test_mongo.py`、`tests/test_redis.py`（以及任何调用 `load_adapter` 的测试）

**Interfaces:**
- Consumes: `Project`、`resolve_project`、`config.load_env`、`config.load_values`。
- Produces:
  - `runtime/adapter.py: load_adapter(project: Project) -> Adapter`：`project.assets / "adapter.yaml"`，占位符值来自 `config.load_values(project.local)`。
  - `scripts/run.py` / `query.py` / `mongo.py` / `redis.py`：`--project` 均为可选；解析失败打印 `[配置] <消息>` 返回 2。
  - `run.py`：`Ledger(project.workspace / "ledger.csv")`（写前 `mkdir(parents=True, exist_ok=True)`）；`impl_root=project.assets`；verify 用 `config.load_env(project.local / ".env")`；`build_auth(adapter.auth, project.assets)`。
  - `query.py`：`load_env(project.local / ".env")`。
  - `mongo.py`/`redis.py`：`load_adapter(project)`。

- [ ] **Step 1: 更新这些测试的夹具到新布局并加关键断言**

示例（`tests/test_run_cli.py`）：把旧 `project` 夹具改为使用 `project_env`，adapter 写到 `project.assets / "adapter.yaml"`、`hook.py` 写到 `project.assets`、`.env` 写到 `project.local`；调用 `main(["--entity", "order", "--count", "1", "--workers", "1", "--run-id", "r"], client_factory=lambda: object())`（省略 `--project`），断言：

```python
assert rc == 0
lines = (project.workspace / "ledger.csv").read_text(encoding="utf-8").splitlines()
assert len(lines) == 2 and ",done" in lines[1]
assert not (project.assets / "ledger.csv").exists()
```

`tests/test_adapter.py`：所有 `adapter.load_adapter("demo")` 改为 `adapter.load_adapter(project)`；`test_missing_var_raises`/`test_missing_personal_guides_setup` 把共享 yaml 放 assets、个人值放 local；新增断言 adapter 文件在 assets 里被读取。`test_query_cli.py`、`test_mongo.py`、`test_redis.py` 同样把 fixture 改成 `project_env` 布局，并保留原有行为断言。

- [ ] **Step 2: 运行失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_adapter.py tests/test_run_cli.py tests/test_query_cli.py tests/test_mongo.py tests/test_redis.py -q`
Expected: FAIL。

- [ ] **Step 3: 实现改动**

- `runtime/adapter.py` 的 `load_adapter(project)` 使用 `project.assets / "adapter.yaml"` 和 `config.load_values(project.local)`；错误文案保留 `缺少个人配置时先运行 project-setup`。
- `scripts/run.py`：`project = resolve_project(args.project)`；`base` 相关替换为 `project.assets`/`project.local`/`project.workspace`；verify 读 `project.local/".env"`。
- `scripts/query.py`、`scripts/mongo.py`、`scripts/redis.py`：同上；`--project` 改可选。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_adapter.py tests/test_run_cli.py tests/test_query_cli.py tests/test_mongo.py tests/test_redis.py tests/test_runner*.py -q`
Expected: PASS（如 `test_runner*.py` 因 `load_adapter` 受影响一并修）。

- [ ] **Step 5: 提交**

```bash
git add runtime/adapter.py scripts/run.py scripts/query.py scripts/mongo.py scripts/redis.py tests
git commit -m "refactor: 造数与数据库访问按资产/私有/工作副本路径读写"
```

---

### Task 4: 报告、Git 托管、Jenkins、禅道走新路径

**Files:**
- Modify: `runtime/report_config.py`、`runtime/zentao.py`
- Modify: `runtime/git_host/config.py`、`runtime/git_host/__init__.py`、`scripts/git_host.py`
- Modify: `runtime/jenkins/config.py`、`scripts/jenkins.py`
- Modify: `scripts/collect.py`
- Modify: `tests/test_report_config.py`、`tests/test_collect_cli.py`、`tests/test_git_host_*.py`、`tests/test_jenkins_*.py`、`tests/test_zentao.py`（受影响的）

**Interfaces:**
- Consumes: `Project`、`resolve_project`、`resolve_repo_ref`、`lookup_repo_path`、`config.load_env`/`load_values`/`substitute`、`personal.write_known_value(project, ...)`。
- Produces:
  - `runtime/report_config.py`：`GitConfig.repos: list[Path]`、`GitConfig.authors: list[str]`、`GitConfig.missing: list[str] = field(default_factory=list)`；`load_report_config(project: Project) -> ReportConfig`（读 `project.assets / "report.yaml"`，值取 `project.local`）；删除 `match_project`。
  - `runtime/zentao.py`：`collect_zentao(cfg, start, end, cache_path: Path | None = None)`，把 `cache_path` 传给 `ZentaoClient`。
  - `scripts/collect.py`：`--project` 可选；默认输出 `project.workspace / "reports" / ".collect" / f"{label}.json"`；禅道缓存 `project.local / ".token.json"`；`cfg.git.missing` 中每个 key 加一条 warning：`f"report.yaml 引用的仓库未在本机找到：{key}"`。
  - `runtime/git_host/config.py`：`load_git_host_config(project: Project) -> GitHostConfig`、`read_token(project: Project, token_key: str) -> str`、`save_user_tag(project: Project, user_tag: str) -> None`；`repo_path` 缺省或空字符串时为 `project.root`；`git_hosts.yaml` 从 `project.assets` 读、`.env` 从 `project.local` 读；`save_user_tag` 占位符模式写 `project.local/personal.yaml`，否则改 `project.assets/git_hosts.yaml`。
  - `runtime/git_host/__init__.py: get_host(project: Project) -> GitHost`。
  - `scripts/git_host.py`：`--project` 可选；`_set_user_tag(project, tag)` 用 `project.assets / "git_hosts.yaml"`；`_default_repo(cfg)` 仍用 `cfg.repo_path`。
  - `runtime/jenkins/config.py`：`load_jenkins_config(project: Project)`、`read_token(project: Project, token_key: str)`、`save_credentials(project: Project, base_url: str, user: str, token: str, token_key: str = DEFAULT_TOKEN_KEY) -> list[str]`（`jenkins.yaml` 写 `project.assets`，令牌写 `project.local/".env"`，`JENKINS_USER` 写 `project.local/personal.yaml`）。
  - `scripts/jenkins.py`：`--project` 可选；`modules` 与 `build` 的 `--repo` 缺省 `None` 时用 `project.root`。

- [ ] **Step 1: 更新受影响测试并新增关键用例**

- `tests/test_report_config.py`：改用 `project_env`；共享 `report.yaml` 放 assets，作者等个人值放 local；删除 `test_match_project_*`。新增：

```python
def test_report_repos_resolve_keys_and_report_missing(make_repo, project_env, tmp_path, monkeypatch):
    other = make_repo("other", "https://github.com/demo/other.git")
    from runtime.project import register_repo
    register_repo("github.com/demo/other", other)
    (project_env.assets / "report.yaml").write_text(
        "git:\n  repos:\n    - github.com/demo/other\n    - github.com/demo/nope\n"
        "  authors: [tester]\n", encoding="utf-8")
    cfg = load_report_config(project_env)
    assert cfg.git.repos == [other.resolve()]
    assert cfg.git.missing == ["github.com/demo/nope"]
```

- `tests/test_collect_cli.py`：默认输出断言改为 `project.workspace / "reports" / ".collect"`；加一个 missing repo warning 断言。
- `tests/test_git_host_config.py`：夹具改为 `project` 对象（assets/local 路径）；断言 `load_git_host_config(project).repo_path == project.root`（当 yaml 没有 `repo_path`）；`repo_path: ${REPO_PATH}` 且 personal 未提供时抛 `GitHostConfigError`；`save_user_tag(project, "zhang")` 占位符模式写 `project.local/personal.yaml`。
- `tests/test_git_host_cli.py`、`test_jenkins_config.py`、`test_jenkins_cli.py`、`test_jenkins_build.py`、`test_zentao.py` 同步到新签名；新增断言 `save_credentials` 把 `jenkins.yaml` 写进 assets、把 token 写进 local `.env`；`jenkins --project` 省略时自动识别。

- [ ] **Step 2: 运行失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_report_config.py tests/test_collect_cli.py tests/test_git_host_config.py tests/test_git_host_cli.py tests/test_jenkins_config.py tests/test_jenkins_cli.py tests/test_zentao.py -q`
Expected: FAIL。

- [ ] **Step 3: 实现上述模块改动**

注意 `load_report_config` 里先读 `project.assets / "report.yaml"`，`substitute(raw, config.load_values(project.local))` 后再把 `git.repos` 每项经 `resolve_repo_ref(entry, current=project)` 解析：解析到加入 `repos`，否则把归一化后的 key 或原始字符串加入 `missing`。`scripts/collect.py` 把 `cfg.git.missing` 转成 warnings（不含路径）。`scripts/jenkins.py` 的 `_setup(args, project, client_fn, stdin)` 与 `_build` 同步改签名。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_report_config.py tests/test_collect_cli.py tests/test_git_host_config.py tests/test_git_host_cli.py tests/test_git_host_factory.py tests/test_jenkins_config.py tests/test_jenkins_cli.py tests/test_jenkins_build.py tests/test_jenkins_modules.py tests/test_zentao.py -q`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add runtime/report_config.py runtime/zentao.py runtime/git_host scripts/collect.py scripts/git_host.py runtime/jenkins scripts/jenkins.py tests
git commit -m "refactor: 报告、git 托管、Jenkins 与禅道按新路径读写"
```

---

### Task 5: 浏览器测试路径与运行产物隔离

**Files:**
- Modify: `runtime/project.py`（新增 `iter_workspaces`）
- Modify: `runtime/browser/config.py`、`runtime/browser/flow.py`、`runtime/browser/report.py`、`runtime/browser/resume.py`
- Modify: `scripts/browser.py`
- Modify: 浏览器相关测试 `tests/test_browser_*.py`

**Interfaces:**
- Consumes: `Project`、`resolve_project`、`config.data_home()`、`config.load_values`。
- Produces:
  - `runtime/project.py: iter_workspaces(home: Path | None = None) -> list[Path]`：枚举 `(home or config.data_home()) / "projects"` 下所有 `**/workspaces/*` 目录（去重、排序）。
  - `runtime/browser/config.py`：`load_browser_config(project: Project) -> BrowserConfig`（读 `project.assets / "browser" / "browser.yaml"`，值取 `project.local`，不再校验 yaml 的 `project` 字段，`BrowserConfig.project = project.key`）；`load_flow(project: Project, flow_name: str) -> FlowDef`；`list_flows(project: Project) -> list[FlowDef]`；`profile_path(project: Project, cfg: BrowserConfig, env_name: str, override: Path | None = None) -> Path`（顺序：`override` → `cfg.profile` → `project.workspace / "browser" / "profiles" / env_name`）。
  - `runtime/browser/resume.py: state_path(workspace: Path, env: str, flow: str) -> Path` → `workspace / "browser" / "state" / f"{safe(env)}-{safe(flow)}.json"`。
  - `runtime/browser/flow.py`：`_perform`、`run_step`、`run_flow`、`ensure_login` 的 `project_dir: Path` 参数全部改为 `project: Project`；impl 根目录用 `project.assets`；impl 的 `ctx` 字段：`project_dir=project.assets`、`assets_dir=project.assets`、`local_dir=project.local`、`workspace_dir=project.workspace`、`data_home=project.local`，其余字段保留。
  - `runtime/browser/report.py`：所有目录函数改为接收 `workspace: Path`：`browser_dir(workspace)`、`reports_dir(workspace)`、`artifacts_dir(workspace)`、`probes_dir(workspace)`、`traces_dir(workspace)`、`state_dir(workspace)`；`write_report(workspace, result)`、`cleanup(workspace)`、`clean_all(workspace)`、`clear_artifacts(workspace, flow: str | None = None)`。全部落在 `workspace / "browser" / ...`。
  - `scripts/browser.py`：所有 `--project` 可选；`--all`（`stop`/`clean`）通过 `iter_workspaces()` 遍历所有工作副本的 profile/产物。

- [ ] **Step 1: 更新浏览器测试并新增隔离用例**

- 所有 `tests/test_browser_*.py` 里的 `project` 夹具改为 `Project`（直接构造：`root=tmp_path/"repo"`, `assets=root/".data-tools"`, `local=tmp_path/"home/projects/demo"`, `workspace=local/"workspaces/ws"`），把 `browser.yaml`/`flows`/脚本放到 `assets/browser/...`/`assets/scripts/...`，`.env`/`personal.yaml` 放 `local/`。`load_browser_config(project)`、`load_flow(project, ...)`、`list_flows(project)`、`profile_path(project, cfg, env)`、`state_path(workspace, env, flow)`、`write_report(workspace, result)` 等按新签名调用。fixture `browser.yaml` 里的 `project: demo` 保留用于验证不再校验。
- `tests/test_browser_config.py` 新增：

```python
def test_browser_yaml_project_field_is_ignored(project):
    # browser.yaml 写 project: some-old-name 仍能加载，BrowserConfig.project == project.key
    ...

def test_profile_path_defaults_to_workspace(project):
    cfg = load_browser_config(project)
    assert profile_path(project, cfg, "dev") == project.workspace / "browser" / "profiles" / "dev"
```

- `tests/test_browser_report.py` 新增 `test_two_workspaces_isolated`：两个 workspace 分别 `write_report` 与 `clean_all`，断言互不删除对方文件；`tests/test_browser_cli.py`（或 `test_browser_cleanup.py`）新增 `test_clean_all_covers_multiple_workspaces`：用两个 `Project` 的 workspace 目录（`DATA_TOOLS_HOME` 临时 home 下 `projects/.../workspaces/ws1|ws2`），`cli.main(["clean", "--all"])` 后两个 workspace 下诊断包都被清掉。

- [ ] **Step 2: 运行失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_browser_config.py tests/test_browser_report.py tests/test_browser_resume.py tests/test_browser_flow.py tests/test_browser_cli.py tests/test_browser_cleanup.py -q`
Expected: FAIL。

- [ ] **Step 3: 实现浏览器模块与 `scripts/browser.py` 改动**

- `runtime/browser/config.py`：删除 `project != project_id` 校验与 `Path` 导入里不需要的 `data_home`；`_path(project, *parts)` 返回 `project.assets.joinpath(*parts)`；`profile_path` 按新签名返回。
- `runtime/browser/flow.py`：`ctx` 按 Interfaces 构造（两处：步骤 impl 与登录 impl）；删除 `data_home()` 调用。
- `runtime/browser/report.py`：按 Interfaces 改函数签名，全部基于传入 `workspace`；`write_report` 保留 scrub 与 prune 逻辑。
- `runtime/browser/resume.py`：`state_path(workspace, env, flow)`。
- `scripts/browser.py`：`project = resolve_project(args.project)` 得到 `Project`；`_missing_browser_variables(project)` 检查 `project.assets/"browser"/"browser.yaml"`、值用 `load_values(project.local)`；`cmd_run` 使用 `profile_path(project, cfg, ...)`、`state_path(project.workspace, ...)`、`report_mod.cleanup(project.workspace)`、`ensure_login(..., project=project, ...)`、`run_flow(..., project, ...)`、`capture(session.page, project.key, ...)`、`write_report(project.workspace, result)`、`clear_artifacts(project.workspace, flow.name)`、`traces_dir(project.workspace)`；`cmd_probe`/`cmd_diagnose`/`cmd_stop`/`cmd_clean` 同理；`_all_profiles()` 遍历 `iter_workspaces()` 下 `workspace/"browser"/"profiles"/*` 的目录（保留旧平铺目录兼容可删）；`stop --all` 关闭所有 profile；`clean --all` 对每个 workspace 调 `clean_all(ws)`。

- [ ] **Step 4: 运行浏览器测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_browser_config.py tests/test_browser_report.py tests/test_browser_resume.py tests/test_browser_flow.py tests/test_browser_cli.py tests/test_browser_cleanup.py tests/test_browser_memory.py tests/test_browser_watch.py tests/test_browser_driver.py -q`
Expected: PASS（不需要真实 Chrome 的用例全部通过；`browser_context` 依赖的用例按 `pytest.importorskip` 行为保持）。

- [ ] **Step 5: 提交**

```bash
git add runtime/project.py runtime/browser scripts/browser.py tests
git commit -m "refactor: 浏览器配置读项目资产、运行产物按工作副本隔离"
```

---

### Task 6: 全局安装与全局更新

**Files:**
- Modify: `scripts/install.py`、`install.ps1`
- Modify: `bootstrap.ps1`、`update.ps1`
- Modify: `scripts/update.py`
- Modify: `tests/test_install.py`、`tests/test_bootstrap.py`、`tests/test_update.py`

**Interfaces:**
- Consumes: `scripts/install.py` 的 `skill_names(tools_dir)`、`_parse_skill`；`scripts/update.py` 现有 `parse_version` / `is_newer` / `remote_versions` / `remote_head` / `CheckResult`；`runtime.config.data_home()`。
- Produces:
  - `scripts/install.py`：
    - `TARGETS = ("claude", "dsh", "cursor", "codex")`
    - `detect_targets(home: Path = Path.home()) -> list[str]`（检查 `home/".claude"`、`home/".dsh"`、`home/".cursor"`、`home/".codex"` 是否存在）
    - `install(targets: list[str], tools_dir: Path, home: Path = Path.home()) -> list[Path]`
    - `remove(targets: list[str], tools_dir: Path, home: Path = Path.home()) -> None`
    - `render(tool: str, name: str, body: str, description: str, tools_dir: Path) -> str`（始终把 `<TOOLS_DIR>` 替换为 `tools_dir.as_posix()`；删除 `portable`）
    - 全局路径：claude `home/".claude"/"skills"/<name>/"SKILL.md"`；dsh `home/".dsh"/"skills"/<name>/"SKILL.md"`；cursor `home/".cursor"/"skills"/<name>/"SKILL.md"`；codex 写 `home/".codex"/"AGENTS.md"` 的 `data-tools` 标记块（`<!-- data-tools:begin -->` … `<!-- data-tools:end -->`，块内列技能名与描述，并写 `详细规则：<tools_dir.as_posix()>/skills`）。
    - CLI：`--target` 默认 `"all"`（`all` 用 `detect_targets`；探测为空时打印 `未检测到已安装的 AI 工具（~/.claude 等），请用 --target 指定：claude,dsh,cursor,codex` 并返回 0）、`--tools-dir` 默认 `Path(__file__).resolve().parents[1]`、`--home` 默认 `Path.home()`、`--remove`；`--scope` 只接受 `global`（默认），传入其它值打印错误返回 2；删除 `--project-dir`、`--portable`。
  - `scripts/update.py`：
    - `load_settings() -> dict`（读 `config.data_home()/config.yaml` 的 `data_tools` 段，默认值同现在）
    - `read_local_version(tools_dir: Path) -> dict`（读 `tools_dir/".claude-plugin"/"plugin.json"` 的 `version`，缺失/非法返回 `{}`）
    - `cache_path() -> Path`（`config.data_home()/".update-check.json"`）；`read_cache() -> dict`、`write_cache(latest_version, latest_commit, now, failed=False) -> None`
    - `check_update(tools_dir: Path, source: str | None = None, now: datetime | None = None) -> CheckResult`
    - `apply_update(tools_dir: Path, source: str | None = None) -> int`
    - CLI：`--tools-dir` 默认 `Path(__file__).resolve().parents[1]`、`--check`、`--quiet`、`--source`；不再有 `--project-dir`。

- [ ] **Step 1: 改写测试并新增全局入口断言**

`tests/test_install.py` 重写为全局 API：

```python
def test_install_writes_global_entries_for_all_targets(tmp_path, tools):
    paths = install(["claude", "dsh", "cursor", "codex"], tools, home=tmp_path)
    assert (tmp_path / ".claude/skills/data-gen-core/SKILL.md").exists()
    assert (tmp_path / ".dsh/skills/data-gen-core/SKILL.md").exists()
    assert (tmp_path / ".cursor/skills/data-gen-core/SKILL.md").exists()
    codex = (tmp_path / ".codex/AGENTS.md").read_text(encoding="utf-8")
    assert "data-gen-core" in codex and tools.as_posix() in codex
    text = (tmp_path / ".cursor/skills/data-gen-core/SKILL.md").read_text(encoding="utf-8")
    assert "<TOOLS_DIR>" not in text and text.startswith("---\n")

def test_all_detects_installed_targets(tmp_path, tools, capsys, monkeypatch):
    (tmp_path / ".claude").mkdir()
    assert detect_targets(tmp_path) == ["claude"]
    assert main(["--target", "all", "--tools-dir", str(tools), "--home", str(tmp_path)]) == 0
    assert (tmp_path / ".claude/skills/data-gen-core/SKILL.md").exists()
    assert not (tmp_path / ".cursor").exists()

def test_remove_cleans_global_entries(tmp_path, tools):
    install(["claude", "codex"], tools, home=tmp_path)
    remove(["claude", "codex"], tools, home=tmp_path)
    assert not (tmp_path / ".claude/skills/data-gen-core").exists()
    assert "data-tools:begin" not in (tmp_path / ".codex/AGENTS.md").read_text(encoding="utf-8")
```

`tests/test_bootstrap.py`：删除 `-ProjectId` 相关断言，保留 `-CheckOnly` 退出码 0/1/2 行为测试（若原测试断言脚本创建项目目录则删除该断言）。
`tests/test_update.py`：monkeypatch `DATA_TOOLS_HOME=tmp_path`；用 `tmp_path/"tools"/".claude-plugin"/"plugin.json"` 写入版本；断言 `load_settings()` 读取 `~/data-tools/config.yaml` 的 `data_tools`（通过 `config.data_home()`）；`check_update` 缓存写到 `tmp_path/".update-check.json"`；`apply_update` 用 monkeypatch 替换 `subprocess.run`，断言依次调用 `git -C <tools> pull --ff-only`、pip 安装、`scripts/install.py --target all --tools-dir <tools>`，且 `git pull` 失败抛 `UpdateError` 且错误文案不含 stderr 原文。

- [ ] **Step 2: 运行失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_install.py tests/test_bootstrap.py tests/test_update.py -q`
Expected: FAIL。

- [ ] **Step 3: 实现 `scripts/install.py`、`install.ps1`、`bootstrap.ps1`、`scripts/update.py`、`update.ps1`**

- `scripts/install.py` 按 Interfaces 重写；保留 `GENERATED` 头与 markdown 渲染格式（claude/dsh/cursor 均为 frontmatter + 正文）；codex 块复用原 `_upsert_block` 逻辑。
- `install.ps1`：参数 `-Target "all"`、`-Scope "global"`（`ValidateSet("global")`）、`-Remove`；去掉 `-ProjectDir`；调用 `scripts/install.py --target $Target --scope $Scope --tools-dir $root`（加 `--remove` 当 `-Remove`）。
- `bootstrap.ps1`：删除 `-ProjectId` 参数、校验块与末尾创建项目目录的代码；保留 Python 检测、`.venv` 创建、依赖安装、`-CheckOnly` 退出码 0/1/2。
- `update.py`：设置/缓存/版本来源改为全局工具；`check_update` 文案中命令改为 `update.ps1`（不再带 `data-tools/` 前缀）；`apply_update` 校验工具目录存在且有 `.claude-plugin/plugin.json`，执行 `git -C <tools_dir> pull --ff-only`（`timeout=GIT_CLONE_TIMEOUT_SECONDS`；失败固定文案 `更新工具失败：请确认工具目录是 git clone 且能正常拉取，或手动 git pull`），成功后 `subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(tools_dir/"requirements.txt")], check=False)`，再 `subprocess.run([sys.executable, str(tools_dir/"scripts"/"install.py"), "--target", "all", "--tools-dir", str(tools_dir)], check=False)`，删除缓存，打印 `已更新到 v<remote_version>；全局技能入口已刷新。`；返回 0（版本相同也返回 0，沿用现有逻辑）。
- `update.ps1`：`$tools = $PSScriptRoot`；参数改为 `--tools-dir $tools`；退出码 10/0 透传逻辑不变。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_install.py tests/test_bootstrap.py tests/test_update.py -q`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add scripts/install.py install.ps1 bootstrap.ps1 scripts/update.py update.ps1 tests/test_install.py tests/test_bootstrap.py tests/test_update.py
git commit -m "feat: 全局安装四种 AI 工具入口并改为全局自更新"
```

---

### Task 7: 技能规则、模板与参考文档更新

**Files:**
- Modify: `skills/adapter-bootstrap/SKILL.md`、`skills/browser-test/SKILL.md`、`skills/data-gen-core/SKILL.md`、`skills/db-access/SKILL.md`、`skills/erp-migration/SKILL.md`、`skills/git-workflow/SKILL.md`、`skills/jenkins-deploy/SKILL.md`、`skills/project-setup/SKILL.md`、`skills/report-writer/SKILL.md`
- Modify: `skills/_references/project-layout.md`、`runtime-contract.md`、`adapter-contract.md`、`browser-flow-contract.md`、`browser-diagnosis.md`、`pitfalls.md`
- Modify: `skills/_TEMPLATE/adapter.example.yaml`、`browser.example.yaml`、`browser-flow.example.yaml`、`env.example`、`pitfalls.example.md`
- Delete: `skills/_TEMPLATE/project-readme.md`
- Modify: `tests/test_skills.py`

**Interfaces:**
- Consumes: 设计第 7.4 节第 0 步文本、第 5.1/5.2 节目录、第 8 节契约（`ctx` 字段、浏览器路径、命令默认自动识别项目）。
- Produces: 技能正文中的 `<TOOLS_DIR>` 兜底解析规则、`<assets>`/`<local>`/`<workspace>` 占位说明与新的命令示例。

- [ ] **Step 1: 在 `tests/test_skills.py` 增加失败断言**

```python
ALL_SKILL_DOCS = [*(SKILLS / n / "SKILL.md" for n in SKILL_NAMES)]

def test_no_legacy_paths_or_commands_in_skills():
    files = list(SKILLS.rglob("*.md")) + list(SKILLS.rglob("*.yaml"))
    for path in files:
        if path.name == "trigger-routing.md":
            continue
        text = path.read_text(encoding="utf-8")
        for banned in [
            "projects/<项目ID>",
            "--project <项目ID>",
            "sync_project",
            "<数据目录>/projects/<项目ID>",
            "从当前目录向上查找 .data-tools",
            "从当前目录向上查找 data-tools",
        ]:
            assert banned not in text, f"{path} 仍含旧写法：{banned}"

@pytest.mark.parametrize("name", SKILL_NAMES)
def test_skill_step_zero_uses_project_show(name):
    text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    assert "project.py" in text and "show" in text
    assert "DATA_TOOLS_DIR" in text and "tools_dir" in text
```

（`erp-migration` 也需包含第 0 步 project 解析：把 `<TOOLS_DIR>` 定位段替换为与其它技能一致的解析规则并在其执行步骤前加 `project.py show`。）

- [ ] **Step 2: 运行失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_skills.py -q`
Expected: FAIL（旧写法仍在）。

- [ ] **Step 3: 改写技能与参考文档**

统一第 0 步（所有技能）：

```markdown
## 第 0 步：环境检查

1. 解析 `<TOOLS_DIR>`：安装时已替换为实际路径就直接用；仍是字面占位符时（插件市场/Codex 全局块），按 `DATA_TOOLS_DIR` 环境变量 > `~/.data-tools/config.yaml` 的 `tools_dir` 解析；仍找不到就提示先运行 LazyKing 的 `setup.ps1`，不向上查找 `data-tools/`。
2. 解释器优先 `<TOOLS_DIR>/.venv/Scripts/python.exe`（Windows）或 `<TOOLS_DIR>/.venv/bin/python`（POSIX）。
3. 没有 venv 时检查 `py -3.11 --version` / `py -3 --version` / `python --version` / `python3 --version`，要求 Python 3.11+。
4. 都没有或版本过低：提示用户到 https://www.python.org/downloads/ 下载安装 Python 3.11+，勾选 Add to PATH；停止，不代装。
5. 有 Python 但没 venv：运行 `<TOOLS_DIR>/bootstrap.ps1`（不再创建项目目录）。
6. 运行 `<TOOLS_DIR>/update.ps1 -CheckOnly -Quiet`；有新版本按现有话术询问是否更新；更新只刷新全局工具，不提交任何业务仓库文件。
7. 运行 `"<TOOLS_DIR>/.venv/Scripts/python.exe" "<TOOLS_DIR>/scripts/project.py" show --json` 取得 `key`、`assets`、`local`、`workspace`；失败按报错引导（不在 git 仓库/缺 remote 用 `--project <key>` 或补 remote）。
```

各技能路径与命令替换：

- `adapter-bootstrap`：`adapter.yaml`、`pitfalls.md` 在 `<assets>/`；草稿从 `<TOOLS_DIR>/skills/_TEMPLATE/adapter.example.yaml` 复制；命令省略 `--project <项目ID>`；把第 42、49 行关于「只留本机、不暂存、不提交」改为：共享文件写完后按 `git-workflow` 提交进业务仓库；`personal.yaml`/`.env` 只在本机、不提交；`personal.example.yaml`/`.env.example` 在 `<assets>/` 维护。
- `data-gen-core`：读 `<assets>/adapter.yaml`；台账 `<workspace>/ledger.csv`；命令省略 `--project <项目ID>`。
- `db-access`：命令省略 `--project <项目ID>`；其余路径说明改为 `<assets>`/`<local>`。
- `browser-test`：读 `<assets>/browser/browser.yaml`；操作记录 `<assets>/browser/controls.md`；命令省略 `--project <项目ID>`；补充说明 profile 与运行产物在 `<workspace>/browser/`，同项目不同 clone 各自独立。
- `report-writer`：`report.yaml` 与模板在 `<assets>/`（模板 `<assets>/templates/`）；报告、`.audience`、`.role` 在 `<workspace>/reports/`；`collect.py` 命令省略 `--project <项目ID>`；`report.yaml` 多仓库写项目 key 的说明。
- `git-workflow`：读 `<assets>/git_hosts.yaml`；命令省略 `--project <项目ID>`；提交范围说明：业务仓库的 `.data-tools/` 共享资产正常提交，`personal.yaml`/`.env`/台账等不进 git。
- `jenkins-deploy`：读 `<assets>/jenkins.yaml`；命令省略 `--project <项目ID>`；`modules --repo` 可省略（默认当前仓库根）。
- `project-setup`：个人值写 `<local>/personal.yaml`；密钥写 `<local>/.env`（缺 `.env` 时从 `<assets>/.env.example` 复制到 `<local>/.env`，不覆盖已有）；`config.py` 命令省略 `--project <项目ID>`；删除 `REPO_PATH`、`REPORT_REPOS` 及 `repo_root` 默认值说明；说明 `personal.example.yaml` 属于共享资产，由维护人通过 `config.py example --write` / 迁移工具维护。
- `erp-migration`：第 0 步与 `project.py show` 补齐；路径引用改为新布局。

参考文档：

- `project-layout.md`：按设计第 5 节重写目录树（共享 `.data-tools/`、私有 `~/.data-tools/`、workspace 两层）；`<TOOLS_DIR>` 解析改为全局安装（占位符兜底规则）；删除 `<DATA_HOME>` 向上查找与 `projects/<项目ID>` 描述；`bootstrap.ps1` 去掉 `-ProjectId`；`update.ps1` 改为全局工具更新；个人配置与浏览器数据边界按新归属重写；`project-readme.md` 相关删除。
- `runtime-contract.md`：impl 加载 `<assets>/<路径>`；ctx 字段（`project_dir`/`assets_dir`/`local_dir`/`workspace_dir`/`data_home`）；数据目录解析。
- `adapter-contract.md`：位置 `<仓库>/.data-tools/adapter.yaml`，同目录示例文件；个人值在 `<local>`。
- `browser-flow-contract.md`：`browser.yaml` 的 `project` 为可选标签；路径 `<assets>/browser/browser.yaml`、`<assets>/browser/flows/*.yaml`；默认 profile `<workspace>/browser/profiles/<env>`；ctx 字段；命令示例省略 `--project`。
- `browser-diagnosis.md`：诊断包/报告/快照/probe 路径在 `<workspace>/browser/`；命令省略 `--project`。
- `pitfalls.md`：项目特有坑写 `<assets>/pitfalls.md`。

模板：

- `adapter.example.yaml`：首行注释改为「复制到 `<仓库>/.data-tools/adapter.yaml`；个人值与密钥写 `~/.data-tools/projects/<项目key>/personal.yaml` 与 `.env`」；`project: <项目ID>` 改为可省略的展示标签。
- `browser.example.yaml` / `browser-flow.example.yaml`：路径注释与 `project` 可选说明；profile 默认位置说明更新。
- `env.example`、`pitfalls.example.md`：标注共享模板，只写键名/示例。
- 删除 `skills/_TEMPLATE/project-readme.md`。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_skills.py -q`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add skills tests/test_skills.py
git commit -m "docs: 技能与模板改用全局安装与新目录布局"
```

---

### Task 8: 迁移工具核心（搬运、合并、清理、多 clone）

**Files:**
- Create: `scripts/migrate_project.py`
- Delete: `scripts/sync_project.py`
- Delete: `tests/test_sync_project.py`
- Create: `tests/test_migrate_project.py`

**Interfaces:**
- Consumes: `runtime.project`（`resolve_project`/`validate_key`/`workspace_id`/`normalize_remote`/`register_repo`）、`runtime.config.data_home`、`scripts.install.skill_names`、`scripts.install.BEGIN`/`END`（AGENTS.md 块标记）、PyYAML。
- Produces:
  - `@dataclass class MigrationResult: moved: list[Path]; merged: list[str]; conflicts: list[str]; warnings: list[str]; risks: list[str]`（全部默认空列表）。
  - `scripts/migrate_project.py`：
    - `SHARED_FILES = ("adapter.yaml", "pitfalls.md", "report.yaml", "git_hosts.yaml", "jenkins.yaml", "personal.example.yaml", ".env.example")`
    - `SHARED_DIRS = ("scripts", "templates", "browser/flows")`
    - `SHARED_BROWSER_FILES = ("browser/browser.yaml", "browser/controls.md", "browser/pitfalls.md")`
    - `GUARD_GITIGNORE = "personal.yaml\n.env\n.token.json\nledger.csv\nreports/\n"`
    - `def migrate(project_dir: Path, *, project_key: str | None = None, legacy_project_id: str | None = None, workspace: str | None = None, dry_run: bool = False) -> MigrationResult`
    - `def main(argv: list[str] | None = None) -> int`：参数 `--project-dir`（默认 `.`）、`--project-key`、`--legacy-project-id`、`--workspace`、`--dry-run`；返回 0 成功、2 错误、3 有风险项（风险项由 Task 9 填入）。

- [ ] **Step 1: 写 `tests/test_migrate_project.py` 的失败测试**

测试文件顶部 `import yaml`。用 fixture 构造旧仓库：`make_repo("repo", remote="https://git.example.com/team/hexincloud.git")`，`DATA_TOOLS_HOME` 指向临时 home，在仓库里写旧布局：

```python
def _old_repo(make_repo, tmp_path, monkeypatch, name="repo"):
    home = tmp_path / "home"; home.mkdir(exist_ok=True)
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    repo = make_repo(name, "https://git.example.com/team/hexincloud.git")
    legacy = repo / ".data-tools" / "projects" / "oldid"
    (legacy / "scripts").mkdir(parents=True)
    (legacy / "browser" / "flows").mkdir(parents=True)
    (legacy / "adapter.yaml").write_text("version: 1\n", encoding="utf-8")
    (legacy / "pitfalls.md").write_text("### P1\n", encoding="utf-8")
    (legacy / "scripts" / "hook.py").write_text("def go(ctx, resp): pass\n", encoding="utf-8")
    (legacy / "browser" / "browser.yaml").write_text("version: 1\n", encoding="utf-8")
    (legacy / "browser" / "flows" / "smoke.yaml").write_text("version: 1\n", encoding="utf-8")
    (legacy / "personal.yaml").write_text("USER_TAG: lsh\n", encoding="utf-8")
    (legacy / ".env").write_text("TOKEN=secret\n", encoding="utf-8")
    (legacy / ".token.json").write_text("{}\n", encoding="utf-8")
    (legacy / "ledger.csv").write_text("run_id,status\nr1,done\n", encoding="utf-8")
    (legacy / "state.json").write_text("{}", encoding="utf-8")
    (legacy / "reports").mkdir()
    (legacy / "reports" / "daily.md").write_text("# r\n", encoding="utf-8")
    # 旧工具副本 / 生成入口 / 旧 ignore 块 / 旧 config.yaml
    (repo / "data-tools" / "scripts").mkdir(parents=True)
    (repo / "data-tools" / "scripts" / "run.py").write_text("old\n", encoding="utf-8")
    (repo / ".claude" / "skills" / "db-access").mkdir(parents=True)
    (repo / ".claude" / "skills" / "db-access" / "SKILL.md").write_text("old\n", encoding="utf-8")
    (repo / ".cursor" / "rules").mkdir(parents=True)
    (repo / ".cursor" / "rules" / "db-access.mdc").write_text("old\n", encoding="utf-8")
    (repo / ".gitignore").write_text(
        "node_modules/\n\n# data-tools:begin\n/data-tools/\n/.data-tools/\n# data-tools:end\n",
        encoding="utf-8")
    (repo / ".data-tools" / "config.yaml").write_text(
        "default_project: oldid\ndata_tools:\n  update_check: false\n", encoding="utf-8")
    return repo

def test_migrate_moves_shared_personal_and_workspace(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    assert main(["--project-dir", str(repo)]) == 0
    key_dir = tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud"
    assets = repo / ".data-tools"
    assert (assets / "adapter.yaml").read_text(encoding="utf-8") == "version: 1\n"
    assert (assets / "pitfalls.md").exists()
    assert (assets / "scripts" / "hook.py").exists()
    assert (assets / "browser" / "flows" / "smoke.yaml").exists()
    assert (assets / ".gitignore").read_text(encoding="utf-8") == "personal.yaml\n.env\n.token.json\nledger.csv\nreports/\n"
    assert (key_dir / "personal.yaml").read_text(encoding="utf-8") == "USER_TAG: lsh\n"
    assert (key_dir / ".env").read_text(encoding="utf-8") == "TOKEN=secret\n"
    assert (key_dir / ".token.json").exists()
    ws = next((key_dir / "workspaces").iterdir())
    assert (ws / "ledger.csv").exists() and (ws / "state.json").exists()
    assert (ws / "reports" / "daily.md").exists()
    assert not (repo / "data-tools").exists()
    assert not (repo / ".claude" / "skills" / "db-access").exists()
    assert not (repo / ".cursor" / "rules" / "db-access.mdc").exists()
    ig = (repo / ".gitignore").read_text(encoding="utf-8")
    assert "data-tools:begin" not in ig and "node_modules/" in ig
    assert not (assets / "projects").exists()
    # 旧更新设置并入全局配置，default_project 丢弃
    cfg = yaml.safe_load((tmp_path / "home" / "config.yaml").read_text(encoding="utf-8"))
    assert cfg["data_tools"]["update_check"] is False and "default_project" not in cfg
    # repos.yaml 登记
    assert str(repo.resolve()) in (tmp_path / "home" / "repos.yaml").read_text(encoding="utf-8")

def test_migrate_second_clone_shares_personal(make_repo, tmp_path, monkeypatch):
    first = _old_repo(make_repo, tmp_path, monkeypatch, name="hexincloud")
    assert main(["--project-dir", str(first)]) == 0
    second = _old_repo(make_repo, tmp_path, monkeypatch, name="hexincloud-dev")
    legacy2 = second / ".data-tools" / "projects" / "oldid"
    (legacy2 / "personal.yaml").write_text("USER_TAG: other\n", encoding="utf-8")
    (legacy2 / ".env").write_text("TOKEN=other\n", encoding="utf-8")
    assert main(["--project-dir", str(second)]) == 0
    local = tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud"
    # 项目级 personal/.env 以先迁移的第一份为准，不被第二份覆盖
    assert (local / "personal.yaml").read_text(encoding="utf-8") == "USER_TAG: lsh\n"
    assert (local / ".env").read_text(encoding="utf-8") == "TOKEN=secret\n"
    workspaces = sorted(p.name for p in (local / "workspaces").iterdir())
    assert len(workspaces) == 2 and any("hexincloud-" in n for n in workspaces)
    assert any("hexincloud-dev-" in n for n in workspaces)
    # 第二份冲突的个人文件进它自己的 .migrated/，不丢失
    ws2 = next((local / "workspaces").glob("hexincloud-dev-*"))
    assert (ws2 / ".migrated" / "personal.yaml").exists()

def test_conflict_keeps_existing_and_backs_up(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    (repo / ".data-tools" / "adapter.yaml").write_text("version: 1\n# existing\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    # 目标已存在且不同：保留目标，旧文件备份进当前 workspace 的 .migrated/
    assert (repo / ".data-tools" / "adapter.yaml").read_text(encoding="utf-8") == "version: 1\n# existing\n"
    key_dir = tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud"
    ws = next((key_dir / "workspaces").iterdir())
    assert (ws / ".migrated" / "adapter.yaml").read_text(encoding="utf-8") == "version: 1\n"

def test_migrate_is_idempotent(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    assert main(["--project-dir", str(repo)]) == 0
    assert main(["--project-dir", str(repo)]) == 0

def test_migrate_dry_run_writes_nothing(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    assert main(["--project-dir", str(repo), "--dry-run"]) == 0
    assert (repo / "data-tools").exists() and (repo / ".data-tools" / "projects" / "oldid").exists()

def test_migrate_requires_remote_or_key(make_repo, tmp_path, monkeypatch):
    repo = make_repo("local", remote=None)
    (repo / ".data-tools" / "projects" / "oldid").mkdir(parents=True)
    assert main(["--project-dir", str(repo)]) == 2
    assert main(["--project-dir", str(repo), "--project-key", "team/demo"]) == 0
```

另测旧全局布局：`~/.data-tools/projects/oldid/` 与 `~/.data-tools/reports/oldid/`、`~/.data-tools/templates/oldid/`、`~/.data-tools/browser/profiles/oldid/dev/`、`~/.data-tools/browser/state/oldid/` 迁移；`~/.data-tools/browser/reports/` 公共文件保留原位并出现在 warnings。

- [ ] **Step 2: 运行失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_migrate_project.py -q`
Expected: FAIL（模块不存在）。

- [ ] **Step 3: 实现 `scripts/migrate_project.py` 并删除 `scripts/sync_project.py` / `tests/test_sync_project.py`**

实现要点：

1. 仓库根用 `git -C <project-dir> rev-parse --show-toplevel`；失败返回 2。key：`--project-key`（`validate_key`）否则用 `normalize_remote` 读 remote；无 remote 返回 2。workspace：`--workspace`（单段校验）否则 `workspace_id(root)`；构造 `Project`（`assets=root/".data-tools"`、`local=home/"projects"/key 分段`、`workspace=local/"workspaces"/ws`）。
2. 发现旧目录：内嵌 `root/".data-tools"/"projects"/*`；全局 `home/".data-tools"/"projects"/*` 中直接子目录且含任意旧文件（`adapter.yaml`/`personal.yaml`/`.env`/`pitfalls.md`）的条目（跳过与新 key 路径重叠者）。`--legacy-project-id` 指定时只取它。多个候选且未指定时返回 2 并列出候选。
3. 搬运（`dry_run` 只记录路径并打印，不创建/移动/删除）：
   - 共享：`SHARED_FILES`、`SHARED_DIRS` 递归复制到 `assets/`；`browser/browser.yaml`、`browser/controls.md`、`browser/pitfalls.md` 到 `assets/browser/`；`templates/<旧ID>/*`（全局布局）到 `assets/templates/`；`reports/<旧ID>/*`（全局布局）到 `workspace/reports/`；`browser/profiles/<旧ID>/` → `workspace/browser/profiles/`（去掉旧 ID 层，保留 env 子目录）；`browser/state/<旧ID>/` → `workspace/browser/state/`。
   - 个人：`personal.yaml`、`.env`、`.token.json` → `local/`。
   - 运行：`ledger.csv`、`state.json`、`scripts/state.json`、`reports/**`、`browser/**`（内嵌旧 `.data-tools/browser/` 的运行目录）→ `workspace/` 对应位置（`.data-tools/browser/profiles/<旧ID>/<env>` 同样去掉旧 ID 层；`.data-tools/browser/reports|artifacts|probes|traces|state` 直接并入 `workspace/browser/` 对应目录）。
   - 移动用 `shutil.move`；目标不存在才移动；目标存在内容相同则删除旧文件；目标存在内容不同：`personal.yaml`/`.env` 做键合并（YAML 顶层 dict 合并 / `.env` 按 `KEY=` 合并：只补缺失键，已有值保留，差异只记键名不加值），并把来源旧文件另存到 `workspace/".migrated"/<文件名>` 留档；其余文件不覆盖，旧文件移到 `workspace/".migrated"/<相对路径>` 并记入 `conflicts`（输出文件相对路径，不打印内容）。
   - 旧 `root/.data-tools/config.yaml`：读 `data_tools` 段，把 `home/config.yaml` 尚无的键并入 `data_tools`；不搬 `default_project`；删除旧文件。
   - 公共旧浏览器目录（`home/.data-tools/browser/reports|artifacts|probes|traces` 下未被规则覆盖的文件、`home/.data-tools/reports/` 下不以旧 ID 命名的条目）不搬不删，写入 `warnings`。
4. 清理（非 dry-run）：`root/data-tools/` 整目录删除；`root/.claude/skills/<skill>/`、`root/.cursor/rules/<skill>.mdc`、`root/.dsh/skills/<skill>/`（skill 名取 `skill_names(工具目录)`，工具目录取 `scripts/migrate_project.py` 所在仓库上一级）；`root/AGENTS.md` 删除 `<!-- data-tools:begin -->…<!-- data-tools:end -->` 块，空文件删除；`root/.gitignore` 删除 `# data-tools:begin … # data-tools:end` 块（保留其余内容，必要时保留一个尾随换行）；删除已清空的旧 `projects/<旧ID>` 目录及旧 `.update-check.json`；若 `git ls-files -- data-tools .claude/skills .cursor/rules .dsh/skills` 有结果，加入 `warnings` 提示用 `git rm -r --cached` 移出。
5. 写入 `assets/.gitignore`（内容为 `GUARD_GITIGNORE`，只在文件不存在或内容不同时写，已有用户自定义内容不覆盖，只补缺失行）；`register_repo(project.key, project.root)`；清理成功后打印 `下一步：检查 git status，把 .data-tools/ 下的共享资产提交并推送。`（有 risks 时不打印，见 Task 9）。
6. `main`：`--dry-run` 时同样走检查和收集，但只打印计划与 warnings，不写任何文件；成功 0、错误 2；`result.risks` 非空返回 3（Task 9 填充）。

- [ ] **Step 4: 运行迁移测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_migrate_project.py -q`
Expected: PASS（风险/转换相关用例在 Task 9 加）。

- [ ] **Step 5: 提交**

```bash
git add scripts/migrate_project.py tests/test_migrate_project.py
git rm scripts/sync_project.py tests/test_sync_project.py
git commit -m "feat: 新增旧布局迁移工具并移除项目内同步脚本"
```

---

### Task 9: 迁移时的报告转换、repo_path 清理与提交前安全检查

**Files:**
- Modify: `scripts/migrate_project.py`
- Modify: `tests/test_migrate_project.py`

**Interfaces:**
- Consumes: `personal.check(project, capability)`、`personal.build_example(project)`、`personal.write_example(project, force=True)`、`runtime.project.normalize_remote`、`scripts.check_secrets.scan(paths)`。
- Produces: `migrate()` 在搬运完成后执行转换与扫描，填充 `result.warnings` / `result.risks`；`main()` 在 `dry_run=False` 且 `result.risks` 非空时返回 3，且不输出提交指引。

- [ ] **Step 1: 在 `tests/test_migrate_project.py` 增加失败测试**

```python
def test_migrate_converts_report_repos_placeholder_and_literal_paths(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    other = make_repo("other", "git@git.example.com:team/other.git")
    legacy = repo / ".data-tools" / "projects" / "oldid"
    (legacy / "report.yaml").write_text(
        "git:\n  repos: ${REPORT_REPOS}\n  authors: ${GIT_AUTHORS}\n", encoding="utf-8")
    (legacy / "personal.yaml").write_text(
        f"REPORT_REPOS: ['{other.as_posix()}']\nGIT_AUTHORS: [tester]\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    report = yaml.safe_load((repo / ".data-tools" / "report.yaml").read_text(encoding="utf-8"))
    assert report["git"]["repos"] == ["git.example.com/team/other"]
    personal = yaml.safe_load((tmp_path / "home" / "projects" / "git.example.com" / "team" / "hexincloud" / "personal.yaml").read_text(encoding="utf-8"))
    assert "REPORT_REPOS" not in personal and "REPO_PATH" not in personal

def test_migrate_removes_repo_path_from_git_hosts(make_repo, tmp_path, monkeypatch):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    (repo / ".data-tools" / "projects" / "oldid" / "git_hosts.yaml").write_text(
        "user_tag: ${USER_TAG}\nrepo_path: ${REPO_PATH}\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    data = yaml.safe_load((repo / ".data-tools" / "git_hosts.yaml").read_text(encoding="utf-8"))
    assert "repo_path" not in data and data["user_tag"] == "${USER_TAG}"

def test_migrate_reports_drift_and_withholds_commit_hint(make_repo, tmp_path, monkeypatch, capsys):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    (repo / ".data-tools" / "projects" / "oldid" / "git_hosts.yaml").write_text(
        "user_tag: lsh\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 3
    out = capsys.readouterr().out
    assert "user_tag" in out
    assert "git add" not in out and "提交并推送" not in out

def test_migrate_flags_secret_pattern(make_repo, tmp_path, monkeypatch, capsys):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    line = "token" + ': "abcdefgh"'
    (repo / ".data-tools" / "projects" / "oldid" / "adapter.yaml").write_text(
        "version: 1\nnote: '" + line + "'\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 3
    assert "疑似明文凭据" in capsys.readouterr().out

def test_migrate_clean_repo_prints_next_step(make_repo, tmp_path, monkeypatch, capsys):
    repo = _old_repo(make_repo, tmp_path, monkeypatch)
    (repo / ".data-tools" / "projects" / "oldid" / "personal.example.yaml").write_text(
        "version: 1\nkeys:\n  USER_TAG: {}\n", encoding="utf-8")
    (repo / ".data-tools" / "projects" / "oldid" / ".env.example").write_text("TOKEN=\n", encoding="utf-8")
    assert main(["--project-dir", str(repo)]) == 0
    assert ".data-tools/" in capsys.readouterr().out
```

- [ ] **Step 2: 运行失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_migrate_project.py -q`
Expected: 新增用例 FAIL。

- [ ] **Step 3: 实现转换与安全检查**

1. **`report.yaml` 仓库转换**：在移动前先读取旧 `personal.yaml`（内嵌或全局）里的 `REPORT_REPOS`、`REPO_PATH` 值留用。移动后若 `assets/report.yaml` 存在：`yaml.safe_load`；对 `git.repos`：
   - 若是字符串 `"${REPORT_REPOS}"` 或列表中含该占位符：用旧 `REPORT_REPOS` 列表替换（非列表值包一层）；
   - 每个条目：能通过 `normalize_remote`（URL）或作为合法 key 的，用 `normalize_remote`/`validate_key` 归一化成项目 key；否则若它看起来像本机路径（含盘符/`/` 开头/`\\`）且该路径是 git 仓库（`git -C <path> remote get-url origin` 成功），转成归一化 key；仍无法转换的保留原字符串并写入 `warnings`；
   - `yaml.safe_dump(..., sort_keys=False, allow_unicode=True)` 写回。
2. **`git_hosts.yaml` 处理**：若存在，删除顶层 `repo_path` 键（记录 warning `已移除 git_hosts.yaml 的 repo_path（将使用当前仓库根）`），写回。
3. **个人配置清理**：从 `local/personal.yaml` 与旧 `personal.yaml` 合并后的数据中删除 `REPO_PATH`、`REPORT_REPOS`；写回本地 `personal.yaml`。若 `assets/personal.example.yaml` 缺失或键集合含 `REPO_PATH`/`REPORT_REPOS`，先删除旧文件再调用 `personal.write_example(project, force=True)`（基于已搬运好的共享文件重新生成）；`assets/.env.example` 缺失时写最小模板 `# 密钥键名清单，复制到 ~/.data-tools/projects/<项目key>/.env 后填写\n`。
4. **安全检查**：对 `project.assets` 运行：
   - `report = personal.check(project)`；收集所有 `capability.drift` 与 `report.drift` 中 kind 为 `literal_personal_value`、`absolute_path`、`undeclared_variable`、`duplicate_declaration` 的项，每条格式化为 `f"{file}: {message}"` 加入 `result.risks`；
   - `scripts.check_secrets.scan([project.assets])` 的命中格式化为 `f"{path}:{lineno}: {label}"` 加入 `result.risks`（不打印匹配行内容）；
   - `result.risks` 非空时 `main` 打印每条风险、打印 `发现需要先处理的共享文件问题，处理干净前不要提交 .data-tools/。`，返回 3；为空时打印下一步提交指引，返回 0。
   - dry-run 时执行转换逻辑的记录（warnings）但不写文件、不扫描（扫描需要新布局）；返回 0。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_migrate_project.py -q`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add scripts/migrate_project.py tests/test_migrate_project.py
git commit -m "feat: 迁移时转换旧仓库路径、清理 repo_path 并检查共享文件风险"
```

---

### Task 10: 文档、合规规则、旧接口清理与全量验证

**Files:**
- Modify: `CONTRIBUTING.md`、`README.md`、`docs/usage.md`
- Modify: `runtime/config.py`（删除 `project_dir()`、`resolve_project()` 及不再使用的常量/导入）
- Modify: 仍引用旧接口的代码/测试（用 grep 找出）
- Modify: `.gitignore`（如有旧 `data-tools`/`.data-tools` 相关条目需调整，仓库自身除外）

**Interfaces:**
- Consumes: 前 9 个任务的全部接口。
- Produces: 文档与新规则一致；仓库内无旧 API、旧路径描述残留。

- [ ] **Step 1: 清理旧接口并跑全量测试暴露残留**

- 删除 `runtime/config.py` 中的 `project_dir()` 与旧 `resolve_project()`（返回 `default_project` 字符串的那个）；`grep -rn "config.project_dir\|from runtime.config import.*resolve_project\|config.resolve_project" runtime scripts tests` 应为空，逐处改为 `runtime.project` 的新 API。
- 跑 `.venv/Scripts/python.exe -m pytest tests -q`；修复所有残留失败（包括未在 Task 2-6 列出的零散测试夹具）。
- 用 grep 检查遗留描述：`grep -rn "sync_project\|projects/<项目ID>\|data-tools/VERSION\|default_project" runtime scripts skills` 应无旧运行逻辑引用（迁移工具里用于识别旧布局的字面量可保留但必须有注释说明是旧布局）。

- [ ] **Step 2: 更新 `CONTRIBUTING.md`**

- 仓库边界表改为：`data-tools/` 工具副本、生成入口废弃；业务仓库 `.data-tools/` 下非密共享资产（`adapter.yaml`、`pitfalls.md`、`report.yaml`、`git_hosts.yaml`、`jenkins.yaml`、`personal.example.yaml`、`.env.example`、`scripts/`、`templates/`、`browser/` 非运行文件）**进业务仓库 git**；个人与运行数据（`personal.yaml`、`.env`、`.token.json`、`ledger.csv`、`state.json`、`reports/`、浏览器运行产物、`~/.data-tools/`）不进任何 git。
- 「业务仓库集成的硬规则」改写为新的边界与 `.data-tools/.gitignore` 保险、禁止密钥/个人值/绝对路径进共享文件；删除同步工具、项目内 `data-tools/` 副本、旧的 `git rm -r --cached` 强规则（改为仅针对历史遗留曾被提交的 `data-tools/` 或生成入口的迁移提示）。
- 「团队文件怎么放」改为：共享文件随业务仓库 git；个人值与密钥放 `~/.data-tools/projects/<项目key>/`（或 `DATA_TOOLS_HOME` 指向的独立本地目录）；同项目多份 clone 的 workspace 隔离说明。
- 保留升版本规则、提交前检查；测试命令更新仍为 `.venv/Scripts/python.exe -m pytest tests -q`。

- [ ] **Step 3: 更新 `README.md` 与 `docs/usage.md`**

- README：快速开始改为「clone 工具 → `setup.ps1` → `install.ps1 -Target all -Scope global` → clone 业务仓库 → 直接使用」；删除 `sync_project.py` 团队接入章节，替换为「项目资产与本机私有数据」「同项目多份 clone」「从旧布局迁移（`migrate_project.py`）」「全局安装支持的四种 AI 工具」；配置表更新环境变量（`DATA_TOOLS_DIR`、`DATA_TOOLS_HOME` 新含义、新增 `DATA_TOOLS_PROJECT_KEY`、`DATA_TOOLS_WORKSPACE`）；DSH 沙箱说明改为把 `DATA_TOOLS_HOME` 指向仓库内独立目录（如 `.data-tools-local`），并注明不能指向 `.data-tools/`。
- `docs/usage.md`：按章节更新所有旧路径（`.data-tools/projects/<项目ID>/`、`data-tools/`、`<DATA_HOME>` 向上查找）、命令去掉 `--project <项目ID>`、新增「项目识别与路径」「多份 clone 并行」「迁移」小节、更新个人配置/浏览器/Jenkins/git 托管路径说明、`project setup` 流程去掉 `REPO_PATH`/`REPORT_REPOS` 默认值说明。

- [ ] **Step 4: 最终检查**

Run:
```powershell
.venv/Scripts/python.exe -m pytest tests -q
.venv/Scripts/python.exe scripts/check_secrets.py
.venv/Scripts/python.exe -m pytest tests/test_version_sync.py -q
git status --short
```
Expected: 全部测试通过；`check_secrets.py` 输出 `未发现敏感信息`；版本号 `3.0.0` 三个清单一致；`git status` 只有本次改动文件，无临时/敏感文件。

- [ ] **Step 5: 提交（不推送）**

```bash
git add CONTRIBUTING.md README.md docs/usage.md runtime/config.py $(git diff --name-only)
git commit -m "docs: 更新全局安装与项目资产边界说明并清理旧路径接口"
```

