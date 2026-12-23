"""轮询 MR 3561 合并状态；合并后打印结果并退出 0。"""

import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import sys as _sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))
from _project_paths import env_file

ENV = env_file()
PROJECT = "hexincloud/hexincloud"
MR_IID = 3561
POLL_SECONDS = 60
MAX_MINUTES = 600


def token() -> str:
    for line in ENV.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("GITLAB_TOKEN_HEXINCLOUD="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("缺少 GITLAB_TOKEN_HEXINCLOUD")


def fetch():
    base = "http://git.hexincorp.cn:36359/api/v4/projects/" + urllib.parse.quote(PROJECT, safe="")
    req = urllib.request.Request(f"{base}/merge_requests/{MR_IID}")
    req.add_header("PRIVATE-TOKEN", token())
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def main() -> None:
    deadline = time.time() + MAX_MINUTES * 60
    last = None
    while time.time() < deadline:
        try:
            d = fetch()
        except Exception as exc:  # 网络抖动不终止监听
            print(f"[warn] 查询失败: {exc}", flush=True)
            time.sleep(POLL_SECONDS)
            continue
        state = d.get("state")
        if state != last:
            print(
                f"[状态] {state} conflicts={d.get('has_conflicts')} "
                f"merge_status={d.get('merge_status')} merged_at={d.get('merged_at')}",
                flush=True,
            )
            last = state
        if state in ("merged", "closed"):
            print(json.dumps({
                "state": state,
                "merged_at": d.get("merged_at"),
                "merge_commit_sha": d.get("merge_commit_sha"),
                "target_branch": d.get("target_branch"),
            }, ensure_ascii=False), flush=True)
            return
        time.sleep(POLL_SECONDS)
    print("[超时] 10 小时内未合并，停止监听", flush=True)
    sys.exit(2)


if __name__ == "__main__":
    main()
