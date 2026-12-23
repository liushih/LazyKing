"""T-17674 dev 全量同步演练：临时 pre_launch + 回拨游标 + 启用 job 227，结束后恢复开关与作业状态。"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _project_paths import env_file as _env_file, workspace_dir as _workspace_dir  # noqa: E402

from probe_step import db_connect, fetch_all  # noqa: E402

JOB_ID = 227
EXECUTOR = "syncLogisticsTypeExecutor"
SYNC_TYPE = "hexin_erp_logistics_type"
MAX_WAIT_SECONDS = 1800


def exec_sql(db: str, sql: str, params: tuple = ()) -> None:
    if os.getenv("HEXIN_DB_PREFIX", "DEV") != "DEV":
        raise RuntimeError("只允许在 dev 环境执行")
    with db_connect(db, read_only=False) as conn, conn.cursor() as cur:
        cur.execute(sql, params)


def counts() -> tuple[int, int, int]:
    row = fetch_all(
        "hexin_masterdata",
        "select count(*), count(*) filter (where coalesce(trim(type_affiliation),'')<>''),"
        " count(*) filter (where coalesce(trim(third_express_account),'')<>'')"
        " from md_logistics_type where del_flag='0'",
    )[0]
    return int(row[0]), int(row[1]), int(row[2])


def progress_state():
    row = fetch_all(
        "hexin_job",
        "select sync_latest_time, sync_latest_id from job_sync_progress"
        " where job_executor=%s and type=%s",
        (EXECUTOR, SYNC_TYPE),
    )
    return row[0] if row else (None, None)


def latest_batch(start_ts: datetime):
    rows = fetch_all(
        "hexin_job",
        "select id, task_batch_status, operation_reason, create_dt from sj_job_task_batch"
        " where job_id=%s and create_dt >= %s order by id desc limit 1",
        (JOB_ID, start_ts),
    )
    return rows[0] if rows else None


def _openapi_headers() -> dict:
    import re

    import requests

    login = requests.post(
        "http://192.168.66.11:8848/nacos/v1/auth/login",
        data={"username": "nacos", "password": "nacos"},
        timeout=15,
    )
    login.raise_for_status()
    access_token = login.json()["accessToken"]
    conf = requests.get(
        "http://192.168.66.11:8848/nacos/v1/cs/configs",
        params={"dataId": "hexin-job.yml", "group": "DEFAULT_GROUP", "tenant": "dev", "accessToken": access_token},
        timeout=15,
    )
    conf.raise_for_status()
    text = conf.text
    start = text.find("snail-job:")
    segment = text[start : start + 800]
    group = re.search(r"\n\s+group:\s*\"?([^\"\n]+)\"?", segment).group(1).strip()
    token = re.search(r"\n\s+token:\s*\"?([^\"\n]+)\"?", segment).group(1).strip()
    return {"namespace": "dev", "group-name": group, "token": token}


def _openapi_post(path: str, body: dict) -> dict:
    import requests

    resp = requests.post(
        f"http://192.168.66.11:8800/snail-job{path}",
        json=body,
        headers=_openapi_headers(),
        timeout=30,
    )
    try:
        payload = resp.json()
    except Exception:
        payload = {"http_status": resp.status_code, "text": resp.text[:300]}
    if resp.status_code != 200 or payload.get("status") == 0:
        raise RuntimeError(f"{path} 失败: {payload}")
    return payload


def set_job_status(status: int) -> dict:
    import requests

    resp = requests.put(
        "http://192.168.66.11:8800/snail-job/api/job/update/status",
        json={"id": JOB_ID, "status": status},
        headers=_openapi_headers(),
        timeout=30,
    )
    payload = resp.json()
    if resp.status_code != 200 or payload.get("status") == 0:
        raise RuntimeError(f"/api/job/update/status 失败: {payload}")
    return payload


def trigger_job() -> dict:
    """调 SnailJob OpenAPI 手动触发一次作业（命名空间/组/token 取自 dev Nacos）。"""
    return _openapi_post("/api/job/trigger", {"jobId": JOB_ID, "tmpArgsStr": None})


SWITCH_ID = "2099371678645329920"
SWITCH_META = {
    "featureCode": "md.logisticsType",
    "featureName": "物流方式设置",
    "moduleCode": "masterdata",
    "jobHint": "syncLogisticsTypeExecutor,syncLogisticsTypeStorageGroupPackageExecutor,"
    "syncLogisticsTypeCarrierExecutor,syncLogisticsTypeFixedExecutor",
    "pagePath": "/masterdata/logisticsMode/logisticsType",
}


def _hexin_client():
    import os as _os
    from pathlib import Path as _Path

    env_file = _env_file()
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            _os.environ.setdefault(k.strip(), v.strip())
    sys.path.insert(0, str(_Path(__file__).resolve().parent))
    from hexin_client import HexinClient

    client = HexinClient()
    client.login(force=True)
    return client


def switch_launch_mode(mode: str) -> str:
    client = _hexin_client()
    res = client.put(f"/masterdata/launchSwitch/{SWITCH_ID}/switch", {"launchMode": mode})
    if res.code != 200:
        raise RuntimeError(f"切换上线开关失败: {res.code} {res.msg}")
    touched = client.post("/masterdata/launchSwitch/touch", SWITCH_META)
    current = (touched.data or {}).get("launchMode")
    if current != mode:
        raise RuntimeError(f"touch 校验不一致: 期望 {mode}，实际 {current}")
    return current


def main() -> int:
    os.environ.setdefault("HEXIN_DB_PREFIX", "DEV")
    started = datetime.now()

    switch_before = fetch_all(
        "hexin_masterdata",
        "select launch_mode from sys_launch_switch where feature_code='md.logisticsType'",
    )
    cursor_before = progress_state()
    job_before = fetch_all(
        "hexin_job", "select job_status, next_trigger_at from sj_job where id=%s", (JOB_ID,)
    )[0]
    counts_before = counts()
    print(f"[before] switch={switch_before} cursor={cursor_before} job={job_before} counts={counts_before}", flush=True)

    report = {
        "started_at": started.isoformat(timespec="seconds"),
        "before": {
            "switch": switch_before[0][0] if switch_before else None,
            "cursor_time": str(cursor_before[0]),
            "cursor_id": cursor_before[1],
            "job_status": job_before[0],
            "next_trigger_at": job_before[1],
            "counts": counts_before,
        },
        "completed": False,
        "error": None,
    }

    try:
        print(f"[{datetime.now():%H:%M:%S}] step switch -> pre_launch", flush=True)
        print(f"[{datetime.now():%H:%M:%S}] switch touch -> {switch_launch_mode('pre_launch')}", flush=True)

        exec_sql(
            "hexin_job",
            "update job_sync_progress set sync_latest_time=null, sync_latest_id=null, sync_end_time=null,"
            " update_time=now() where job_executor=%s and type=%s",
            (EXECUTOR, SYNC_TYPE),
        )
        print(f"[{datetime.now():%H:%M:%S}] step cursor reset", flush=True)

        enabled = set_job_status(1)
        report["enable"] = enabled
        print(f"[step] job enable -> {enabled}", flush=True)
        exec_sql(
            "hexin_job",
            "update sj_job set labels='{\"env\":\"test\"}', update_dt=now() where id=%s",
            (JOB_ID,),
        )
        print("[step] job labels -> env=test（match dev client）", flush=True)
        trigger_result = trigger_job()
        report["trigger"] = trigger_result
        print(f"[step] trigger -> {trigger_result}", flush=True)

        deadline = time.time() + MAX_WAIT_SECONDS
        last_print = 0.0
        batch_id = None
        terminal = {3: "SUCCESS", 4: "FAIL", 5: "STOP", 6: "CANCEL"}
        while time.time() < deadline:
            time.sleep(10)
            batch = latest_batch(started)
            current_counts = counts()
            state = progress_state()
            if batch and batch_id is None:
                batch_id = batch[0]
                print(f"[poll] batch={batch_id} status={batch[1]}", flush=True)
            if time.time() - last_print >= 60:
                print(
                    f"[poll] batch={batch_id} status={batch[1] if batch else None}"
                    f" cursor={state[0]} counts={current_counts}",
                    flush=True,
                )
                last_print = time.time()
            if batch and batch[1] in terminal:
                report["after"] = {
                    "batch_id": batch[0],
                    "batch_status": terminal[batch[1]],
                    "cursor_time": str(state[0]),
                    "cursor_id": state[1],
                    "counts": current_counts,
                }
                if batch[1] == 3:
                    report["completed"] = True
                    print(f"[done] batch={batch[0]} SUCCESS counts={current_counts}", flush=True)
                else:
                    report["error"] = f"批次结束状态 {terminal[batch[1]]}（id={batch[0]}）"
                    print(f"[failed] {report['error']} counts={current_counts}", flush=True)
                break
        if not report.get("after"):
            report["after"] = {"cursor_time": str(progress_state()[0]), "counts": counts()}
            report["error"] = f"{MAX_WAIT_SECONDS}s 内没有等到批次结束"
            print(f"[timeout] {report['error']}", flush=True)
    finally:
        try:
            restored_mode = switch_launch_mode(report["before"]["switch"])
            print(f"[{datetime.now():%H:%M:%S}] switch restored -> {restored_mode}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[restore-warn] switch restore failed: {exc}", flush=True)
        try:
            set_job_status(0)
        except Exception as exc:  # noqa: BLE001
            print(f"[restore-warn] set job status failed: {exc}", flush=True)
        exec_sql(
            "hexin_job",
            "update sj_job set labels='{\"env\":\"lyy\"}', next_trigger_at=%s, update_dt=now() where id=%s",
            (job_before[1], JOB_ID),
        )
        if not report["completed"] and report["before"]["cursor_time"] != "None":
            exec_sql(
                "hexin_job",
                "update job_sync_progress set sync_latest_time=%s, sync_latest_id=%s, update_time=now()"
                " where job_executor=%s and type=%s",
                (cursor_before[0], cursor_before[1], EXECUTOR, SYNC_TYPE),
            )
        final_counts = counts()
        report["restored"] = {
            "switch": report["before"]["switch"],
            "job_status": job_before[0],
            "next_trigger_at": job_before[1],
            "counts": final_counts,
        }
        print(f"[restored] switch={report['before']['switch']} job_status={job_before[0]} counts={final_counts}", flush=True)

    out = _workspace_dir() / "browser" / "probes"
    out.mkdir(parents=True, exist_ok=True)
    target = out / "t17674-dev-sync.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[report] {target}", flush=True)
    return 0 if report["completed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
