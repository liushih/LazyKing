"""轮询 MR 是否出现评审意见：有新评论就打印一行并退出（供 Monitor 使用）。"""

from __future__ import annotations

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
BASE = "http://git.hexincorp.cn:36359/api/v4"
PROJECT = urllib.parse.quote("hexincloud/hexincloud", safe="")


def _token() -> str:
    values = {}
    for line in ENV.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    return values.get("GITLAB_TOKEN_HEXINCLOUD", "")


def _get(path: str, token: str):
    req = urllib.request.Request(BASE + path, headers={"PRIVATE-TOKEN": token})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read())


def main() -> None:
    mr = int(sys.argv[1]) if len(sys.argv) > 1 else 4591
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    token = _token()
    if not token:
        print("ERROR 缺少 GITLAB_TOKEN_HEXINCLOUD")
        return
    for _ in range(rounds):
        try:
            disc = _get(f"/projects/{PROJECT}/merge_requests/{mr}/discussions", token)
            notes = [n for d in disc for n in d["notes"]]
            if notes:
                print(f"REVIEW_READY mr=!{mr} notes={len(notes)}")
                return
        except Exception as ex:  # noqa: BLE001 - 网络抖动不该中断轮询
            print(f"poll error: {type(ex).__name__}")
        time.sleep(45)
    print(f"REVIEW_TIMEOUT mr=!{mr}")


if __name__ == "__main__":
    main()
