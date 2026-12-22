import subprocess
import sys
from pathlib import Path

import pytest

from scripts.run import main


@pytest.fixture
def project(project_env):
    (project_env.assets / "hook.py").write_text(
        "def go(ctx, resp):\n    return {'ok': True}\n", encoding="utf-8"
    )
    (project_env.local / ".env").write_text(
        "BASE=http://example\nDEV_HOST=from_local\n", encoding="utf-8"
    )
    (project_env.assets / "adapter.yaml").write_text(
        """version: 1
project: demo
envs:
  dev:
    base_url: ${BASE}
    db_prefix: DEV
    database: hexin_wms
auth:
  type: none
entities:
  order:
    description: 测试单
    stop_at: DONE
    steps:
      - id: hook
        impl: hook.py:go
pitfalls: []
""",
        encoding="utf-8",
    )
    return project_env


def test_runs_entity_and_writes_ledger(project, capsys):
    rc = main(
        ["--entity", "order", "--count", "1", "--workers", "1", "--run-id", "r"],
        client_factory=lambda: object(),
    )
    assert rc == 0
    lines = (project.workspace / "ledger.csv").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and ",done" in lines[1]
    assert not (project.assets / "ledger.csv").exists()


def test_unknown_entity_returns_error(project):
    with pytest.raises(SystemExit):
        main(["--entity", "nope"], client_factory=lambda: object())


def test_cli_runs_outside_pytest(tmp_path):
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run(
        [sys.executable, str(root / "scripts" / "run.py"), "--help"],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert out.returncode == 0, out.stderr


class _Cursor:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        pass

    def fetchone(self):
        return ("NEW",)


class _Conn:
    def cursor(self):
        return _Cursor()

    def close(self):
        pass


def test_verify_mismatch_returns_nonzero(project, monkeypatch):
    text = (project.assets / "adapter.yaml").read_text(encoding="utf-8").replace(
        "    stop_at: DONE\n",
        "    stop_at: DONE\n"
        "    verify:\n"
        '      sql: "select status from t where no = %(no)s"\n'
        "      expect: DONE\n",
    )
    (project.assets / "adapter.yaml").write_text(text, encoding="utf-8")
    monkeypatch.setattr("scripts.run.db.connect", lambda *a, **k: _Conn())
    rc = main(
        ["--entity", "order", "--count", "1", "--workers", "1", "--run-id", "v"],
        client_factory=lambda: object(),
    )
    assert rc == 1


def test_verify_connects_with_env_db_type(project, monkeypatch):
    text = (project.assets / "adapter.yaml").read_text(encoding="utf-8").replace(
        "    database: hexin_wms\n",
        "    database: hexin_wms\n    db_type: mysql\n",
    ).replace(
        "    stop_at: DONE\n",
        "    stop_at: DONE\n"
        "    verify:\n"
        '      sql: "select status from t where no = %(no)s"\n'
        "      expect: NEW\n",
    )
    (project.assets / "adapter.yaml").write_text(text, encoding="utf-8")
    seen = {}

    def fake_connect(env, prefix, database, **kwargs):
        seen.update(kwargs)
        seen["env"] = env
        return _Conn()

    monkeypatch.setattr("scripts.run.db.connect", fake_connect)
    rc = main(
        ["--entity", "order", "--count", "1", "--workers", "1", "--run-id", "t"],
        client_factory=lambda: object(),
    )
    assert rc == 0
    assert seen["db_type"] == "mysql"
    assert seen["env"]["DEV_HOST"] == "from_local"
