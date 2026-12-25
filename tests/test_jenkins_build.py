import pytest
import yaml

import scripts.jenkins as jenkins_cli
from runtime.jenkins.client import (
    BuildCancelled,
    BuildStatus,
    InFlightBuild,
    JenkinsError,
    JobParam,
)
from runtime.jenkins.modules import ModulesError
from scripts.jenkins import main
from test_jenkins_modules import _commit, _git

FAKE = "fake-jenkins-token-123"  # noqa: secrets
BASE = "http://jenkins.example.com"


class _FakeClient:
    def __init__(self):
        self.calls = []
        self.params = {
            "order-dev": [JobParam("BRANCH", "StringParameterDefinition", "main", [])],
            "order-test": [JobParam("BRANCH", "StringParameterDefinition", "main", [])],
            "pay-dev": [],
            "stock-dev": [JobParam("BRANCH", "StringParameterDefinition", "main", [])],
        }
        self.trigger_errors = {}
        self.results = {}
        self.queue = {}
        self.timeouts = []
        self.inflight = {}
        self.cancel_error = None
        self.inflight_errors = set()
        self.cancel_jobs = set()
        self.cancelled_queue_urls = set()
        self.cancel_replacements = []
        self.build_results = {}
        self.next_item = 1
        self.next_number = 57

    def job_params(self, job):
        self.calls.append(("job_params", job))
        return self.params[job]

    def in_flight(self, job):
        self.calls.append(("in_flight", job))
        if job in self.inflight_errors:
            raise JenkinsError(f"当前账号无权访问 {job}", "permission", job)
        return list(self.inflight.get(job, []))

    def cancel_queue_item(self, item_id):
        self.calls.append(("cancel_queue_item", item_id))
        if self.cancel_error:
            raise self.cancel_error

    def stop_build(self, job, number):
        self.calls.append(("stop_build", job, number))
        if self.cancel_error:
            raise self.cancel_error

    def trigger(self, job, params):
        self.calls.append(("trigger", job, params))
        if job in self.trigger_errors:
            raise self.trigger_errors[job]
        item_id = self.next_item
        self.next_item += 1
        number = self.next_number
        self.next_number += 1
        url = f"{BASE}/queue/item/{item_id}/"
        self.queue[url] = (job, number)
        self.inflight.setdefault(job, []).append(
            InFlightBuild("queue", job, dict(params or {}), item_id=item_id, url=url)
        )
        return url

    def queue_item_url(self, item_id):
        return f"{BASE}/queue/item/{item_id}/"

    def wait_for_build(self, queue_url, timeout_s, poll_s=2.0):
        self.calls.append(("wait_for_build", queue_url))
        self.timeouts.append(timeout_s)
        job = self.queue[queue_url][0]
        if queue_url in self.cancelled_queue_urls or job in self.cancel_jobs:
            self.cancel_jobs.discard(job)
            self.cancelled_queue_urls.discard(queue_url)
            item_id = int(queue_url.rstrip("/").rsplit("/", 1)[-1])
            self.inflight[job] = [i for i in self.inflight.get(job, []) if i.item_id != item_id]
            if self.cancel_replacements:
                self.inflight.setdefault(job, []).append(self.cancel_replacements.pop(0))
            raise BuildCancelled(queue_url)
        return self.queue[queue_url][1]

    def wait_finished(self, job, number, timeout_s, poll_s=5.0):
        self.calls.append(("wait_finished", job, number))
        result = self.build_results.get((job, number), self.results.get(job, "SUCCESS"))
        return BuildStatus(number, False, result, f"{BASE}/job/{job}/{number}/")

    def console_tail(self, job, number, lines=50):
        return f"boom in {job}\nlast line of {job}"

    def triggered(self):
        return [c[1] for c in self.calls if c[0] == "trigger"]


@pytest.fixture
def fake():
    return _FakeClient()


@pytest.fixture
def home(project_env):
    (project_env.assets / "jenkins.yaml").write_text(
        yaml.safe_dump({
            "jenkins": {"base_url": BASE, "user": "u", "token_key": "JENKINS_TOKEN"},
            "baseline": "main",
            "modules": {
                "order-service": {
                    "paths": ["order-service/"],
                    "jobs": {"dev": "order-dev", "test": "order-test"},
                    "params": {"BRANCH": "{branch}"},
                },
                "pay-service": {"paths": ["pay-service/"], "jobs": {"dev": "pay-dev"}},
                "stock-service": {
                    "paths": ["stock-service/"],
                    "jobs": {"dev": "stock-dev"},
                    "params": {"BRANCH": "{branch}"},
                },
            },
        }),
        encoding="utf-8",
    )
    (project_env.local / ".env").write_text(f"JENKINS_TOKEN={FAKE}\n", encoding="utf-8")
    return project_env


def _run(args, fake):
    return main(["build", *args], client_fn=lambda cfg, token: fake)


ALL = ["--module", "order-service", "--module", "pay-service", "--module", "stock-service"]


def test_dry_run_prints_plan_and_triggers_nothing(home, fake, capsys):
    assert _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x", "--dry-run"], fake) == 0
    out = capsys.readouterr().out
    assert fake.triggered() == []
    assert "order-service → order-dev" in out
    assert "BRANCH=feature/x" in out


def test_preflight_missing_env_job_blocks_everything(home, fake, capsys):
    code = _run(["--env", "test", "--module", "order-service", "--module", "pay-service", "--branch", "b"], fake)
    out = capsys.readouterr().out
    assert code == 2
    assert fake.triggered() == []
    assert "pay-service" in out and "test" in out


def test_preflight_rejects_unknown_param(home, fake, capsys):
    fake.params["order-dev"] = [JobParam("OTHER", "StringParameterDefinition", "x", [])]
    assert _run(["--env", "dev", "--module", "order-service", "--branch", "b"], fake) == 2
    assert "BRANCH" in capsys.readouterr().out
    assert fake.triggered() == []


def test_preflight_rejects_missing_required_param(home, fake, capsys):
    fake.params["order-dev"] = [
        JobParam("BRANCH", "StringParameterDefinition", "main", []),
        JobParam("ENV_NAME", "StringParameterDefinition", None, []),
    ]
    assert _run(["--env", "dev", "--module", "order-service", "--branch", "b"], fake) == 2
    assert "ENV_NAME" in capsys.readouterr().out
    assert fake.triggered() == []


def test_job_without_params_triggers_with_none_and_declared_with_dict(home, fake):
    assert _run(["--env", "dev", "--module", "pay-service", "--branch", "b", "--no-wait"], fake) == 0
    assert ("trigger", "pay-dev", None) in fake.calls

    fake.inflight.clear()
    fake.params["pay-dev"] = [JobParam("X", "StringParameterDefinition", "1", [])]
    assert _run(["--env", "dev", "--module", "pay-service", "--branch", "b", "--no-wait"], fake) == 0
    assert ("trigger", "pay-dev", {}) in fake.calls


def test_default_triggers_all_in_order_then_reports(home, fake, capsys):
    fake.results["pay-dev"] = "FAILURE"
    code = _run(["--env", "dev", *ALL, "--branch", "b"], fake)
    out = capsys.readouterr().out
    assert code == 1
    assert fake.triggered() == ["order-dev", "pay-dev", "stock-dev"]
    assert "[SUCCESS] order-service → order-dev #57" in out
    assert "[FAILURE] pay-service → pay-dev #58" in out
    assert "last line of pay-dev" in out
    assert "last line of order-dev" not in out
    assert fake.timeouts[0] == 30 * 60
    assert FAKE not in out


def test_trigger_failure_does_not_stop_others(home, fake, capsys):
    fake.trigger_errors["order-dev"] = JenkinsError("当前账号无权访问任务 order-dev", "permission", "order-dev")
    code = _run(["--env", "dev", *ALL, "--branch", "b"], fake)
    out = capsys.readouterr().out
    assert code == 1
    assert fake.triggered() == ["order-dev", "pay-dev", "stock-dev"]
    assert "[permission] order-service → order-dev" in out
    assert "[SUCCESS] pay-service → pay-dev" in out


def test_sequential_stops_on_first_failure(home, fake, capsys):
    fake.results["pay-dev"] = "FAILURE"
    code = _run(["--env", "dev", *ALL, "--branch", "b", "--sequential"], fake)
    out = capsys.readouterr().out
    assert code == 1
    assert fake.triggered() == ["order-dev", "pay-dev"]
    assert "[未触发] stock-service" in out
    order = [c for c in fake.calls if c[0] in ("trigger", "wait_finished")]
    assert [c[0] for c in order] == ["trigger", "wait_finished", "trigger", "wait_finished"]


def test_no_wait_prints_queue_urls(home, fake, capsys):
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "b", "--no-wait"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert f"{BASE}/queue/item/1/" in out
    assert not any(c[0] in ("wait_for_build", "wait_finished") for c in fake.calls)


def test_unknown_module_name_exits_2(home, fake, capsys):
    assert _run(["--env", "dev", "--module", "nope", "--branch", "b"], fake) == 2
    assert "nope" in capsys.readouterr().out


def _repo(tmp_path):
    repo = tmp_path / "sample-repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _commit(repo, "README.md")
    return repo


def test_no_modules_selected_exits_2(home, tmp_path, fake, capsys):
    repo = _repo(tmp_path)
    assert _run(["--env", "dev", "--repo", str(repo)], fake) == 2
    assert "没有可构建的模块" in capsys.readouterr().out
    assert fake.triggered() == []


def test_build_infers_modules_and_branch_from_repo(home, tmp_path, fake, capsys):
    repo = _repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "feat")
    _commit(repo, "order-service/x.py")
    assert _run(["--env", "dev", "--repo", str(repo), "--dry-run"], fake) == 0
    out = capsys.readouterr().out
    assert "order-service → order-dev" in out
    assert "BRANCH=feat" in out
    assert "pay-service" not in out


def test_build_defaults_repo_to_project_root(home, fake, capsys):
    repo = home.root
    _git(repo, "checkout", "-q", "-b", "main")
    _commit(repo, "README.md")
    _git(repo, "checkout", "-q", "-b", "feat")
    _commit(repo, "order-service/x.py")
    assert _run(["--env", "dev", "--dry-run"], fake) == 0
    out = capsys.readouterr().out
    assert "order-service → order-dev" in out
    assert "BRANCH=feat" in out


OLD_SHA = "a" * 40
NEW_SHA = "b" * 40
BRANCH_REF = "refs/remotes/origin/feature/x"


def _running(number=10, revision=OLD_SHA, branch_ref=BRANCH_REF):
    return InFlightBuild(
        "build",
        "order-dev",
        {"BRANCH": "feature/x"},
        number=number,
        revision=revision,
        branch_ref=branch_ref,
        url=f"{BASE}/job/order-dev/{number}/",
    )


def test_queued_duplicate_is_reused_without_triggering(home, fake, capsys):
    queued_url = fake.queue_item_url(7)
    fake.queue[queued_url] = ("order-dev", 77)
    fake.inflight["order-dev"] = [
        InFlightBuild("queue", "order-dev", {"BRANCH": "feature/x"}, item_id=7, url=queued_url)
    ]
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert fake.triggered() == []
    assert ("wait_for_build", queued_url) in fake.calls
    assert "[复用]" in out and "排队中的构建（队列 #7" in out
    assert "[SUCCESS] order-service → order-dev #77" in out


def test_queued_duplicate_no_params_job_is_reused(home, fake, capsys):
    queued_url = fake.queue_item_url(7)
    fake.queue[queued_url] = ("pay-dev", 77)
    fake.inflight["pay-dev"] = [InFlightBuild("queue", "pay-dev", {}, item_id=7, url=queued_url)]
    code = _run([
        "--env", "dev", "--module", "pay-service", "--branch", "b",
    ], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert fake.triggered() == []
    assert "[复用]" in out


def test_running_build_with_latest_commit_is_reused(home, fake, capsys, monkeypatch):
    monkeypatch.setattr(jenkins_cli, "remote_branch_tip", lambda repo, ref: NEW_SHA)
    fake.inflight["order-dev"] = [_running(revision=NEW_SHA)]
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert fake.triggered() == []
    assert ("wait_finished", "order-dev", 10) in fake.calls
    assert "[复用]" in out and "正在运行的构建 #10" in out
    assert f"已包含最新提交 {NEW_SHA[:12]}" in out
    assert "[SUCCESS] order-service → order-dev #10" in out
    assert not any(c[0] in ("stop_build", "cancel_queue_item") for c in fake.calls)


def test_running_build_with_older_commit_triggers_new_without_stopping(
    home, fake, capsys, monkeypatch
):
    monkeypatch.setattr(jenkins_cli, "remote_branch_tip", lambda repo, ref: NEW_SHA)
    fake.inflight["order-dev"] = [_running(revision=OLD_SHA)]
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x", "--no-wait"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert fake.triggered() == ["order-dev"]
    assert not any(c[0] in ("stop_build", "cancel_queue_item") for c in fake.calls)
    assert "[新构建]" in out
    assert f"基于 {OLD_SHA[:12]}" in out and f"最新提交是 {NEW_SHA[:12]}" in out


def test_running_build_missing_revision_triggers_new_without_stopping(home, fake, capsys):
    fake.inflight["order-dev"] = [_running(revision=None)]
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x", "--no-wait"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert fake.triggered() == ["order-dev"]
    assert not any(c[0] in ("stop_build", "cancel_queue_item") for c in fake.calls)
    assert "构建记录缺少提交信息" in out


def test_running_build_revision_lookup_failure_triggers_new(home, fake, capsys, monkeypatch):
    def boom(repo, ref):
        raise ModulesError("读取远端分支 feature/x 失败")

    monkeypatch.setattr(jenkins_cli, "remote_branch_tip", boom)
    fake.inflight["order-dev"] = [_running(revision=OLD_SHA)]
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x", "--no-wait"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert fake.triggered() == ["order-dev"]
    assert not any(c[0] in ("stop_build", "cancel_queue_item") for c in fake.calls)
    assert "无法确认是否包含最新代码" in out
    assert "读取远端分支 feature/x 失败" in out


def test_running_build_on_other_branch_is_ignored(home, fake, capsys, monkeypatch):
    def unexpected(repo, ref):
        raise AssertionError(f"不同分支不应查远端提交：{ref}")

    monkeypatch.setattr(jenkins_cli, "remote_branch_tip", unexpected)
    fake.inflight["order-dev"] = [
        _running(revision=NEW_SHA, branch_ref="refs/remotes/origin/feature/other")
    ]
    assert _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x", "--no-wait"], fake) == 0
    assert not any(c[0] in ("stop_build", "cancel_queue_item") for c in fake.calls)
    assert fake.triggered() == ["order-dev"]
    out = capsys.readouterr().out
    assert "[复用]" not in out


def test_queued_build_on_other_branch_is_ignored(home, fake, capsys):
    fake.inflight["order-dev"] = [
        InFlightBuild("queue", "order-dev", {"BRANCH": "feature/other"}, item_id=7)
    ]
    assert _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x", "--no-wait"], fake) == 0
    assert ("cancel_queue_item", 7) not in fake.calls
    assert fake.triggered() == ["order-dev"]
    assert "[复用]" not in capsys.readouterr().out


def test_non_branch_param_differences_do_not_prevent_reuse(home, fake, capsys, monkeypatch):
    data = yaml.safe_load((home.assets / "jenkins.yaml").read_text(encoding="utf-8"))
    data["modules"]["order-service"]["params"]["EXTRA"] = "x"
    (home.assets / "jenkins.yaml").write_text(
        yaml.safe_dump(data, sort_keys=False), encoding="utf-8"
    )
    fake.params["order-dev"].append(JobParam("EXTRA", "StringParameterDefinition", "x", []))
    monkeypatch.setattr(jenkins_cli, "remote_branch_tip", lambda repo, ref: NEW_SHA)
    fake.inflight["order-dev"] = [
        InFlightBuild(
            "build",
            "order-dev",
            {"BRANCH": "feature/x", "EXTRA": "other"},
            number=10,
            revision=NEW_SHA,
            branch_ref=BRANCH_REF,
            url=f"{BASE}/job/order-dev/10/",
        )
    ]
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert fake.triggered() == []
    assert "[复用]" in out and "正在运行的构建 #10" in out
    assert "[SUCCESS] order-service → order-dev #10" in out


def test_job_without_params_running_build_without_revision_is_not_reused(home, fake, capsys):
    fake.inflight["pay-dev"] = [InFlightBuild("build", "pay-dev", {}, number=3)]
    assert _run(["--env", "dev", "--module", "pay-service", "--branch", "b", "--no-wait"], fake) == 0
    assert not any(c[0] in ("stop_build", "cancel_queue_item") for c in fake.calls)
    assert fake.triggered() == ["pay-dev"]
    assert "构建记录缺少提交信息" in capsys.readouterr().out


def test_dry_run_reports_planned_reuse_without_triggering(home, fake, capsys, monkeypatch):
    monkeypatch.setattr(jenkins_cli, "remote_branch_tip", lambda repo, ref: NEW_SHA)
    fake.inflight["order-dev"] = [_running(revision=NEW_SHA)]
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x", "--dry-run"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert "[将复用]" in out and "正在运行的构建 #10" in out
    assert fake.triggered() == []
    assert not any(c[0] in ("stop_build", "cancel_queue_item") for c in fake.calls)


def test_dry_run_reports_planned_new_build_for_stale_running_build(
    home, fake, capsys, monkeypatch
):
    monkeypatch.setattr(jenkins_cli, "remote_branch_tip", lambda repo, ref: NEW_SHA)
    fake.inflight["order-dev"] = [_running(revision=OLD_SHA)]
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x", "--dry-run"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert "[将新建]" in out and OLD_SHA[:12] in out and NEW_SHA[:12] in out
    assert fake.triggered() == []
    assert not any(c[0] in ("stop_build", "cancel_queue_item") for c in fake.calls)


def test_force_stops_running_duplicate_and_retriggers(home, fake, capsys):
    fake.inflight["order-dev"] = [_running(revision=NEW_SHA)]
    code = _run([
        "--env", "dev", "--module", "order-service", "--branch", "feature/x",
        "--force", "--no-wait",
    ], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert ("stop_build", "order-dev", 10) in fake.calls
    assert fake.triggered() == ["order-dev"]
    assert "[取消]" in out and "停止正在运行的构建 #10" in out


def test_force_cancels_queued_duplicate_and_retriggers(home, fake, capsys):
    fake.inflight["order-dev"] = [
        InFlightBuild("queue", "order-dev", {"BRANCH": "feature/x"}, item_id=7)
    ]
    code = _run([
        "--env", "dev", "--module", "order-service", "--branch", "feature/x",
        "--force", "--no-wait",
    ], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert ("cancel_queue_item", 7) in fake.calls
    assert fake.triggered() == ["order-dev"]
    assert "取消排队中的构建（队列 #7）" in out


def test_dry_run_reports_planned_cancel_with_force(home, fake, capsys):
    fake.inflight["order-dev"] = [_running(revision=NEW_SHA)]
    code = _run([
        "--env", "dev", "--module", "order-service", "--branch", "feature/x",
        "--force", "--dry-run",
    ], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert "[将取消]" in out and "正在运行的构建 #10" in out
    assert fake.triggered() == []
    assert not any(c[0] in ("stop_build", "cancel_queue_item") for c in fake.calls)


def test_force_cancel_failure_warns_and_still_triggers(home, fake, capsys):
    fake.inflight["order-dev"] = [_running(revision=NEW_SHA)]
    fake.cancel_error = JenkinsError("当前账号无权访问任务 order-dev", "permission", "order-dev")
    code = _run([
        "--env", "dev", "--module", "order-service", "--branch", "feature/x",
        "--force", "--no-wait",
    ], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert "[取消失败]" in out
    assert fake.triggered() == ["order-dev"]


def test_queue_check_failure_warns_and_still_triggers(home, fake, capsys):
    fake.inflight_errors.add("order-dev")
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x", "--no-wait"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert "读取排队状态失败" in out
    assert fake.triggered() == ["order-dev"]


def test_one_run_reuses_its_own_queued_build_for_alias_jobs(home, fake, capsys):
    data = yaml.safe_load((home.assets / "jenkins.yaml").read_text(encoding="utf-8"))
    data["modules"]["order-alias"] = {
        "paths": ["order-alias/"],
        "jobs": {"dev": "order-dev"},
        "params": {"BRANCH": "{branch}"},
    }
    (home.assets / "jenkins.yaml").write_text(
        yaml.safe_dump(data, sort_keys=False), encoding="utf-8"
    )
    code = _run([
        "--env", "dev", "--module", "order-service", "--module", "order-alias",
        "--branch", "feature/x", "--no-wait",
    ], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert not any(c[0] in ("stop_build", "cancel_queue_item") for c in fake.calls)
    assert fake.triggered() == ["order-dev"]
    assert "[已触发] order-service → order-dev" in out
    assert "[复用] order-alias → order-dev" in out


def test_cancelled_queue_item_takes_over_replacement_queued_build(home, fake, capsys):
    fake.cancel_jobs.add("order-dev")
    replacement = fake.queue_item_url(9)
    fake.queue[replacement] = ("order-dev", 77)
    fake.cancel_replacements = [
        InFlightBuild("queue", "order-dev", {"BRANCH": "feature/x"}, item_id=9, url=replacement)
    ]
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert "[接管]" in out
    assert "[SUCCESS] order-service → order-dev #77" in out
    assert ("wait_for_build", replacement) in fake.calls


def test_aborted_build_takes_over_running_replacement(home, fake, capsys):
    fake.build_results[("order-dev", 57)] = "ABORTED"
    fake.inflight["order-dev"] = [
        InFlightBuild(
            "build", "order-dev", {"BRANCH": "feature/x"}, number=77, branch_ref=BRANCH_REF
        )
    ]
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert "[接管]" in out
    assert "[SUCCESS] order-service → order-dev #77" in out


def test_takeover_follows_a_second_cancellation_to_final_build(home, fake, capsys):
    fake.cancel_jobs.add("order-dev")
    first, second = fake.queue_item_url(9), fake.queue_item_url(10)
    fake.queue[first] = ("order-dev", 77)
    fake.queue[second] = ("order-dev", 88)
    fake.cancelled_queue_urls.add(first)
    fake.cancel_replacements = [
        InFlightBuild("queue", "order-dev", {"BRANCH": "feature/x"}, item_id=9, url=first),
        InFlightBuild("queue", "order-dev", {"BRANCH": "feature/x"}, item_id=10, url=second),
    ]
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x"], fake)
    out = capsys.readouterr().out
    assert code == 0
    assert "[SUCCESS] order-service → order-dev #88" in out


def test_cancelled_queue_item_without_replacement_reports_failure(home, fake, capsys, monkeypatch):
    monkeypatch.setattr(jenkins_cli, "TAKEOVER_WAIT_S", 0)
    fake.cancel_jobs.add("order-dev")
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x"], fake)
    out = capsys.readouterr().out
    assert code == 1
    assert "[queue] order-service → order-dev" in out
    assert "构建在排队时被取消" in out


def test_aborted_build_without_replacement_reports_failure(home, fake, capsys, monkeypatch):
    monkeypatch.setattr(jenkins_cli, "TAKEOVER_WAIT_S", 0)
    fake.build_results[("order-dev", 57)] = "ABORTED"
    code = _run(["--env", "dev", "--module", "order-service", "--branch", "feature/x"], fake)
    out = capsys.readouterr().out
    assert code == 1
    assert "[ABORTED] order-service → order-dev #57" in out
