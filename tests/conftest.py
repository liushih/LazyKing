import functools
import subprocess
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

FIXTURE = Path(__file__).parent / "browser_fixture"
DEFAULT_BROWSER_YAML = """
version: 1
project: demo
envs:
  dev:
    base_url: ${WEB}
    api: ${API}
defaults:
  env: dev
  timeout_ms: 12000
  headless: false
login:
  url: ${WEB}/login
  username: ${USER}
  password: ${PASS}
  steps:
    - fill: {placeholder: 手机号}
      value: ${username}
  success:
    url_path: /index
    localStorage:
      Admin-Token: ".+"
"""
DEFAULT_FLOW_YAML = """
version: 1
flow: smoke
description: 冒烟
env: dev
vars:
  order_no: {required: true, description: 单号}
steps:
  - name: 打开首页
    goto: ${BASE_URL}/index
"""


_API_REPLIES = {
    "/api/boom": (500, '{"code": 500, "msg": "服务异常"}'),
    "/api/biz-error": (200, '{"code": 500, "msg": "库存不足"}'),
}


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        reply = _API_REPLIES.get(self.path.split("?", 1)[0])
        if reply is None:
            return super().do_GET()
        status, body = reply
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@pytest.fixture(scope="session")
def fixture_url():
    handler = functools.partial(_QuietHandler, directory=str(FIXTURE))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture
def browser_context(tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    profile = tmp_path / "chrome-profile"
    playwright = sync_api.sync_playwright().start()
    try:
        context = playwright.chromium.launch_persistent_context(
            str(profile), channel="chrome", headless=True, viewport=None
        )
    except Exception as exc:
        playwright.stop()
        pytest.skip(f"系统 Chrome 不可用：{exc}")
    yield context
    context.close()
    playwright.stop()


@pytest.fixture
def page(browser_context):
    page = browser_context.new_page()
    yield page
    page.close()


@pytest.fixture
def make_repo(tmp_path):
    def _make(name="repo", remote="https://github.com/demo/app.git"):
        repo = tmp_path / name
        repo.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["git", "init", "-q"], cwd=repo, check=True, capture_output=True, text=True
        )
        if remote:
            subprocess.run(
                ["git", "remote", "add", "origin", remote],
                cwd=repo,
                check=True,
                capture_output=True,
                text=True,
            )
        return repo

    return _make


@pytest.fixture
def project_env(make_repo, tmp_path, monkeypatch):
    from runtime.project import resolve_project

    monkeypatch.setenv("DATA_TOOLS_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DATA_TOOLS_ASSETS_DIR", str(tmp_path / "assets"))
    monkeypatch.delenv("DATA_TOOLS_PROJECT_KEY", raising=False)
    monkeypatch.delenv("DATA_TOOLS_WORKSPACE", raising=False)
    repo = make_repo()
    monkeypatch.chdir(repo)
    project = resolve_project()
    for directory in (project.root, project.assets, project.local, project.workspace):
        directory.mkdir(parents=True, exist_ok=True)
    return project


@pytest.fixture
def project(tmp_path, monkeypatch):
    from runtime.project import Project

    home = tmp_path / "home"
    monkeypatch.setenv("DATA_TOOLS_HOME", str(home))
    root = tmp_path / "repo"
    assets = root / ".data-tools"
    local = home / "projects" / "demo"
    workspace = local / "workspaces" / "ws"
    (assets / "browser" / "flows").mkdir(parents=True)
    (assets / "scripts").mkdir(parents=True)
    local.mkdir(parents=True)
    workspace.mkdir(parents=True)
    (local / ".env").write_text(
        "WEB=http://localhost\nAPI=http://localhost/api\nUSER=admin\nPASS=secret\n",
        encoding="utf-8",
    )
    (assets / "browser" / "browser.yaml").write_text(DEFAULT_BROWSER_YAML, encoding="utf-8")
    (assets / "browser" / "flows" / "smoke.yaml").write_text(DEFAULT_FLOW_YAML, encoding="utf-8")
    return Project(
        key="demo",
        root=root,
        assets=assets,
        local=local,
        workspace=workspace,
    )
