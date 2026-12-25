"""Jenkins 发版的命令行入口。token 只从项目 .env 读取，setup 经 stdin 接收。"""

from __future__ import annotations

import argparse
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from runtime.config import ConfigError  # noqa: E402
from runtime.jenkins.client import (  # noqa: E402
    BuildCancelled,
    InFlightBuild,
    JenkinsClient,
    JenkinsError,
)
from runtime.jenkins.config import (  # noqa: E402
    DEFAULT_TOKEN_KEY,
    JenkinsConfigError,
    load_jenkins_config,
    read_token,
    save_credentials,
)
from runtime.jenkins.modules import (  # noqa: E402
    ModulesError,
    branch_from_ref,
    changed_files,
    current_branch,
    infer_modules,
    remote_branch_tip,
    uncommitted_files,
    unpushed_commits,
)
from runtime.project import Project, resolve_project  # noqa: E402

EXIT_OK, EXIT_FAIL, EXIT_USAGE = 0, 1, 2

MAX_UNMAPPED_SHOWN = 20


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Jenkins 发版")
    parser.add_argument("--project")
    sub = parser.add_subparsers(dest="cmd", required=True)

    setup = sub.add_parser("setup", help="保存地址与账号；token 从 stdin 读取")
    setup.add_argument("--base-url", required=True)
    setup.add_argument("--user", required=True)

    discover = sub.add_parser("discover", help="列出任务及其参数")
    discover.add_argument("--filter", default="")

    modules = sub.add_parser("modules", help="按改动推断要构建的模块")
    modules.add_argument("--repo", default=None)

    status = sub.add_parser("status", help="查询某次构建")
    status.add_argument("--job", required=True)
    status.add_argument("--number", required=True, type=int)

    build = sub.add_parser("build", help="触发构建")
    build.add_argument("--env", required=True)
    build.add_argument("--module", action="append", default=[])
    build.add_argument("--branch")
    build.add_argument("--repo", default=None)
    build.add_argument("--sequential", action="store_true", help="前一个成功再触发下一个")
    build.add_argument("--no-wait", action="store_true", help="只触发，不等结果")
    build.add_argument("--force", action="store_true", help="取消或停止已有在途构建后重新触发")
    build.add_argument("--dry-run", action="store_true", help="只回显计划，不触发")
    return parser


def _default_client(cfg, token: str) -> JenkinsClient:
    return JenkinsClient(cfg.base_url, cfg.user, token)


def main(argv: list[str] | None = None, client_fn=None, stdin=None) -> int:
    args = _build_parser().parse_args(argv)
    client_fn = client_fn or _default_client
    stdin = stdin if stdin is not None else sys.stdin

    try:
        project = resolve_project(args.project)
        if args.cmd == "setup":
            return _setup(args, project, client_fn, stdin)

        cfg = load_jenkins_config(project)
        if args.cmd == "modules":
            return _modules(cfg, Path(args.repo) if args.repo else project.root)

        client = client_fn(cfg, read_token(project, cfg.token_key))
        if args.cmd == "discover":
            return _discover(client, args.filter)
        if args.cmd == "status":
            return _status(client, args.job, args.number)
        if args.cmd == "build":
            return _build(cfg, client, args, project)
    except JenkinsConfigError as exc:
        print(f"[配置] {exc}")
        return EXIT_USAGE
    except ConfigError as exc:
        print(f"[配置] {exc}")
        return EXIT_USAGE
    except JenkinsError as exc:
        print(f"[{exc.kind}] {exc}")
        return EXIT_FAIL
    except ModulesError as exc:
        print(f"[git] {exc}")
        return EXIT_FAIL

    return EXIT_USAGE


def _setup(args, project: Project, client_fn, stdin) -> int:
    token = stdin.read().strip()
    if not token:
        try:
            token = read_token(project, DEFAULT_TOKEN_KEY)
        except JenkinsConfigError:
            token = ""
    if not token:
        print(
            "[配置] stdin 中没有 token，项目 .env 也没有 JENKINS_TOKEN："
            "请先运行 config.py set-secret JENKINS_TOKEN"
        )
        return EXIT_USAGE

    warnings = save_credentials(project, args.base_url, args.user, token)
    for warning in warnings:
        print(warning)
    cfg = load_jenkins_config(project)
    client = client_fn(cfg, token)
    try:
        who = client.whoami()
    except JenkinsError as exc:
        print(f"已保存配置，但验证失败：[{exc.kind}] {exc}")
        return EXIT_FAIL
    print(f"已保存配置与 {cfg.token_key}；已验证：登录为 {who}")
    return EXIT_OK


def _discover(client, keyword: str) -> int:
    needle = keyword.lower()
    for job in client.list_jobs():
        if needle and needle not in job.lower():
            continue
        print(job)
        try:
            params = client.job_params(job)
        except JenkinsError as exc:
            print(f"  （无法读取参数：{exc}）")
            continue
        for p in params:
            default = "无" if p.default is None else p.default
            line = f"  - {p.name} ({p.type}) 默认={default}"
            if p.choices:
                line += f" 可选={','.join(p.choices)}"
            print(line)
    return EXIT_OK


def _modules(cfg, repo: Path) -> int:
    branch = current_branch(repo)
    changed = changed_files(repo, cfg.baseline)
    hit, unmapped = infer_modules(changed, cfg.modules)
    pushed = unpushed_commits(repo, branch)

    print(f"分支：{branch}")
    print(f"基线：{cfg.baseline}")
    print(f"命中模块：{', '.join(m.name for m in hit)}" if hit else "无命中模块")
    if unmapped:
        print(f"未映射文件（{len(unmapped)}）：")
        for path in unmapped[:MAX_UNMAPPED_SHOWN]:
            print(f"  {path}")
        if len(unmapped) > MAX_UNMAPPED_SHOWN:
            print(f"  另有 {len(unmapped) - MAX_UNMAPPED_SHOWN} 个")
    print("未推送提交：远端无该分支" if pushed is None else f"未推送提交：{pushed}")
    _print_uncommitted(repo)
    return EXIT_OK if hit else EXIT_FAIL


def _print_uncommitted(repo: Path) -> None:
    pending = uncommitted_files(repo)
    if not pending:
        return
    print(f"未提交的改动（{len(pending)}，不会被构建，也未计入模块推断）：")
    for path in pending[:MAX_UNMAPPED_SHOWN]:
        print(f"  {path}")
    if len(pending) > MAX_UNMAPPED_SHOWN:
        print(f"  另有 {len(pending) - MAX_UNMAPPED_SHOWN} 个")


def _status(client, job: str, number: int) -> int:
    status = client.build_status(job, number)
    if status.building:
        label = "BUILDING"
    else:
        label = status.result or "UNKNOWN"
    print(f"[{label}] {job} #{number} {status.url}")
    return EXIT_OK if label in ("SUCCESS", "BUILDING") else EXIT_FAIL


@dataclass
class PlannedBuild:
    module: str
    job: str
    params: dict[str, str] | None
    branch: str = ""
    branch_params: dict[str, str] = field(default_factory=dict)


def _select_modules(cfg, args, repo: Path):
    if args.module:
        by_name = {m.name: m for m in cfg.modules}
        unknown = [name for name in args.module if name not in by_name]
        if unknown:
            raise JenkinsConfigError(
                f"未知模块：{', '.join(unknown)}；可用：{', '.join(by_name) or '（无）'}"
            )
        wanted = set(args.module)
        return [m for m in cfg.modules if m.name in wanted]

    hit, unmapped = infer_modules(changed_files(repo, cfg.baseline), cfg.modules)
    if unmapped:
        print(f"提示：{len(unmapped)} 个改动文件未映射到任何模块，不会构建")
    _print_uncommitted(repo)
    if not hit:
        raise JenkinsConfigError("没有可构建的模块：改动未命中任何模块，请用 --module 指定")
    return hit


def _preflight(client, modules, env: str, branch: str) -> list[PlannedBuild]:
    """先于任何触发请求，对所有选中的模块整体检查；有任何问题就一个都不触发。"""
    problems: list[str] = []
    jobs: dict[str, str] = {}
    for module in modules:
        job = module.jobs.get(env)
        if job is None:
            problems.append(
                f"模块 {module.name} 没有环境 {env} 的任务（已配置：{', '.join(module.jobs)}）"
            )
        else:
            jobs[module.name] = job
    if problems:
        raise JenkinsConfigError("\n".join(problems))

    planned: list[PlannedBuild] = []
    for module in modules:
        job = jobs[module.name]
        raw_params = {k: v.replace("{branch}", branch) for k, v in module.params.items()}
        branch_params = {
            k: v for k, v in raw_params.items() if "{branch}" in module.params[k]
        }
        declared = client.job_params(job)
        names = {p.name for p in declared}
        unknown = sorted(set(raw_params) - names)
        missing = [p.name for p in declared if p.required and p.name not in raw_params]
        if unknown:
            problems.append(f"任务 {job} 不认识参数 {', '.join(unknown)}（模块 {module.name}）")
        if missing:
            problems.append(f"任务 {job} 缺少必填参数 {', '.join(missing)}（模块 {module.name}）")
        planned.append(
            PlannedBuild(
                module.name,
                job,
                raw_params if declared else None,
                branch=branch,
                branch_params=branch_params,
            )
        )
    if problems:
        raise JenkinsConfigError("\n".join(problems))
    return planned


def _describe(item: PlannedBuild) -> str:
    params = ",".join(f"{k}={v}" for k, v in (item.params or {}).items()) or "无"
    return f"{item.module} → {item.job} 参数={params}"


_QUEUE_ITEM_PATH = re.compile(r"/queue/item/(\d+)/?$")


def _queue_item_id(queue_url: str) -> int | None:
    match = _QUEUE_ITEM_PATH.search(urlsplit(queue_url).path)
    return int(match.group(1)) if match else None


def _branch_matches(item: PlannedBuild, active: InFlightBuild) -> bool | None:
    """按 Jenkins 记录的分支判断是否同分支；无分支参数的任务固定构建同一分支。"""
    if not item.branch_params:
        return True
    if active.kind == "build":
        if not active.branch_ref:
            return None
        actual = branch_from_ref(active.branch_ref)
        if actual is None:
            return None
        return actual == item.branch
    return all(active.params.get(k) == v for k, v in item.branch_params.items())


def _short_sha(sha: str | None) -> str:
    return (sha or "")[:12] or "未知"


@dataclass
class ExistingPlan:
    reuse: InFlightBuild | None = None
    note: str = ""
    not_reused: list[tuple[InFlightBuild, str]] = field(default_factory=list)
    cancel: list[InFlightBuild] = field(default_factory=list)


def _in_flight(client, item: PlannedBuild) -> list[InFlightBuild]:
    try:
        return client.in_flight(item.job)
    except JenkinsError as exc:
        print(f"[{exc.kind}] {item.module} → {item.job} 读取排队状态失败，照常触发：{exc}")
        return []


def _plan_existing(
    client,
    item: PlannedBuild,
    repo: Path,
    *,
    force: bool = False,
    own_queue_ids: set[int] | None = None,
) -> ExistingPlan:
    active = _in_flight(client, item)
    candidates = [build for build in active if _branch_matches(item, build) is not False]
    if not candidates:
        return ExistingPlan()
    if force:
        own = own_queue_ids or set()
        cancel = [
            build
            for build in candidates
            if build.item_id not in own and build.queue_id not in own
        ]
        return ExistingPlan(cancel=cancel)

    queued = [build for build in candidates if build.kind == "queue"]
    if queued:
        return ExistingPlan(reuse=queued[0], note="开始时会拉取最新代码")

    tips: dict[str, tuple[str | None, str | None]] = {}
    plan = ExistingPlan()
    for build in candidates:
        if not build.revision:
            plan.not_reused.append((build, "构建记录缺少提交信息"))
            continue
        if not build.branch_ref:
            plan.not_reused.append((build, "构建记录缺少分支信息"))
            continue
        if build.branch_ref not in tips:
            try:
                tip = remote_branch_tip(repo, build.branch_ref)
                error = None if tip else f"远端没有 {build.branch_ref} 对应的分支"
            except ModulesError as exc:
                tip, error = None, str(exc)
            tips[build.branch_ref] = (tip, error)
        tip, error = tips[build.branch_ref]
        if error:
            plan.not_reused.append((build, f"无法确认是否包含最新代码：{error}"))
            continue
        if build.revision == tip:
            plan.reuse = build
            plan.note = f"已包含最新提交 {_short_sha(tip)}"
            return plan
        plan.not_reused.append(
            (build, f"基于 {_short_sha(build.revision)}，最新提交是 {_short_sha(tip)}")
        )
    return plan


def _reuse_label(active: InFlightBuild, note: str) -> str:
    if active.kind == "queue":
        return f"排队中的构建（队列 #{active.item_id}，{note}）"
    return f"正在运行的构建 #{active.number}（{note}）"


def _new_build_note(item: PlannedBuild, plan: ExistingPlan) -> str | None:
    if not plan.not_reused:
        return None
    details = "；".join(
        f"#{build.number} {reason}" if build.number is not None else reason
        for build, reason in plan.not_reused
    )
    return f"[新构建] {item.module} → {item.job} 不复用已有构建（{details}），另触发新构建"


def _active_label(active: InFlightBuild) -> str:
    if active.kind == "queue":
        return f"取消排队中的构建（队列 #{active.item_id}）"
    return f"停止正在运行的构建 #{active.number}"


def _cancel_existing(client, item: PlannedBuild, builds: list[InFlightBuild]) -> None:
    for active in builds:
        try:
            if active.kind == "queue":
                client.cancel_queue_item(active.item_id)
            else:
                client.stop_build(item.job, active.number)
        except JenkinsError as exc:
            print(f"[取消失败] {item.module} → {item.job} {_active_label(active)}：{exc}")
            continue
        print(f"[取消] {item.module} → {item.job} {_active_label(active)}，重新触发")


TAKEOVER_WAIT_S = 10.0
TAKEOVER_POLL_S = 2.0
MAX_TAKEOVERS = 5


def _replacement(
    client, item: PlannedBuild, own_queue_ids: set[int], exclude_build: int | None = None
):
    """找同任务、同分支的在途构建；对方可能还没来得及触发，观望一会儿再放弃。"""
    deadline = time.monotonic() + TAKEOVER_WAIT_S
    while True:
        try:
            active = client.in_flight(item.job)
        except JenkinsError as exc:
            print(f"[{exc.kind}] {item.module} → {item.job} 读取排队状态失败：{exc}")
            return None
        for build in active:
            if _branch_matches(item, build) is not True:
                continue
            if build.item_id is not None and build.item_id in own_queue_ids:
                continue
            if build.queue_id is not None and build.queue_id in own_queue_ids:
                continue
            if exclude_build is not None and build.number == exclude_build:
                continue
            return build
        if time.monotonic() >= deadline:
            return None
        time.sleep(TAKEOVER_POLL_S)


def _takeover_line(item: PlannedBuild, build: InFlightBuild, reason: str) -> str:
    if build.kind == "queue":
        target = f"排队中的新构建（队列 #{build.item_id}）"
    else:
        target = f"正在运行的构建 #{build.number}"
    return f"[接管] {item.module} → {item.job} {reason}，改为跟踪{target}"


@dataclass
class BuildTarget:
    queue_url: str | None = None
    number: int | None = None
    triggered: bool = False


def _build(cfg, client, args, project: Project) -> int:
    repo = Path(args.repo) if args.repo else project.root
    modules = _select_modules(cfg, args, repo)
    branch = args.branch or current_branch(repo)
    planned = _preflight(client, modules, args.env, branch)

    if args.dry_run:
        print(f"分支：{branch}  环境：{args.env}  Jenkins：{cfg.base_url}")
        for item in planned:
            print(_describe(item))
            plan = _plan_existing(client, item, repo, force=args.force)
            if plan.cancel:
                for active in plan.cancel:
                    print(f"[将取消] {item.module} → {item.job} {_active_label(active)}")
            elif plan.reuse:
                print(
                    f"[将复用] {item.module} → {item.job} "
                    f"{_reuse_label(plan.reuse, plan.note)}"
                )
            else:
                note = _new_build_note(item, plan)
                if note:
                    print(note.replace("[新构建]", "[将新建]", 1))
        return EXIT_OK

    timeout_s = cfg.build_timeout_minutes * 60
    ok = True
    own_queue_ids: set[int] = set()

    def finish(item: PlannedBuild, target: BuildTarget) -> bool:
        number = target.number
        queue_url = target.queue_url
        takeovers = 0
        while True:
            try:
                if queue_url is not None:
                    number = client.wait_for_build(queue_url, timeout_s)
                    queue_url = None
                status = client.wait_finished(item.job, number, timeout_s)
            except BuildCancelled as exc:
                replacement = (
                    _replacement(client, item, own_queue_ids)
                    if takeovers < MAX_TAKEOVERS
                    else None
                )
                if replacement is None:
                    print(f"[queue] {item.module} → {item.job} {exc} {exc.url or ''}".rstrip())
                    return False
                takeovers += 1
                print(_takeover_line(item, replacement, "原排队构建被同任务的新构建取代"))
                number = replacement.number
                queue_url = (
                    None
                    if replacement.kind == "build"
                    else client.queue_item_url(replacement.item_id)
                )
                continue
            except JenkinsError as exc:
                print(f"[{exc.kind}] {item.module} → {item.job} {exc} {exc.url or ''}".rstrip())
                return False
            result = status.result or "UNKNOWN"
            if result == "ABORTED" and takeovers < MAX_TAKEOVERS:
                replacement = _replacement(
                    client, item, own_queue_ids, exclude_build=status.number
                )
                if replacement is not None:
                    takeovers += 1
                    print(
                        _takeover_line(
                            item, replacement, f"原构建 #{status.number} 被同任务的新构建取代"
                        )
                    )
                    number = replacement.number
                    queue_url = (
                        None
                        if replacement.kind == "build"
                        else client.queue_item_url(replacement.item_id)
                    )
                    continue
            print(f"[{result}] {item.module} → {item.job} #{status.number} {status.url}")
            if result != "SUCCESS":
                try:
                    print("--- 控制台末尾 ---")
                    print(client.console_tail(item.job, status.number))
                except JenkinsError as exc:
                    print(f"（读取控制台失败：{exc}）")
            return result == "SUCCESS"

    def start(item: PlannedBuild) -> BuildTarget | None:
        plan = _plan_existing(
            client, item, repo, force=args.force, own_queue_ids=own_queue_ids
        )
        if plan.cancel:
            _cancel_existing(client, item, plan.cancel)
        elif plan.reuse:
            active = plan.reuse
            if active.kind == "queue":
                queue_url = client.queue_item_url(active.item_id)
                if active.item_id is not None:
                    own_queue_ids.add(active.item_id)
                print(
                    f"[复用] {item.module} → {item.job} "
                    f"{_reuse_label(active, plan.note)} {queue_url}"
                )
                return BuildTarget(queue_url=queue_url)
            line = (
                f"[复用] {item.module} → {item.job} "
                f"{_reuse_label(active, plan.note)} {active.url or ''}"
            )
            print(line.rstrip())
            return BuildTarget(number=active.number)
        else:
            note = _new_build_note(item, plan)
            if note:
                print(note)
        try:
            queue_url = client.trigger(item.job, item.params)
        except JenkinsError as exc:
            print(f"[{exc.kind}] {item.module} → {item.job} {exc}")
            return None
        item_id = _queue_item_id(queue_url)
        if item_id is not None:
            own_queue_ids.add(item_id)
        return BuildTarget(queue_url=queue_url, triggered=True)

    if args.sequential:
        for index, item in enumerate(planned):
            target = start(item)
            if target is None or (not args.no_wait and not finish(item, target)):
                ok = False
                for rest in planned[index + 1:]:
                    print(f"[未触发] {rest.module} → {rest.job}")
                break
            if args.no_wait and target.triggered:
                print(f"[已触发] {item.module} → {item.job} 队列 {target.queue_url}")
        return EXIT_OK if ok else EXIT_FAIL

    started: list[tuple[PlannedBuild, BuildTarget]] = []
    for item in planned:
        target = start(item)
        if target is None:
            ok = False
        else:
            started.append((item, target))
    for item, target in started:
        if args.no_wait:
            if target.triggered:
                print(f"[已触发] {item.module} → {item.job} 队列 {target.queue_url}")
        elif not finish(item, target):
            ok = False
    return EXIT_OK if ok else EXIT_FAIL


if __name__ == "__main__":
    raise SystemExit(main())
