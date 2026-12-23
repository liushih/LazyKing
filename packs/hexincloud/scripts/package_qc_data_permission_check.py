"""T-16603 包裹列表数据权限。用户配置店铺范围后只能看到该店铺的包裹。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import sys as _sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))

from _project_paths import query_script, repo_root, toolkit_python

ROOT = repo_root()
PY = toolkit_python()
QUERY = query_script()
CLIENT_ID = "e5cd7e4891bf95d1d19206ce24a7b32e"
USER_ID = 624175565


def _sql(statement: str) -> list[str]:
    cmd = [str(PY), str(QUERY), "--env", "dev",
           "--db", "hexin_oms", "--sql", statement]
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    return [line for line in out.splitlines() if line and "行，影响" not in line]


def _fetch(page, url: str) -> dict:
    result = page.evaluate(
        """async ([url, clientId]) => {
            const token = localStorage.getItem('Admin-Token');
            const r = await fetch(url, {headers: {'Authorization': 'Bearer ' + token, 'clientid': clientId}});
            return {status: r.status, body: await r.text()};
        }""",
        [url, CLIENT_ID],
    )
    if result["status"] != 200:
        raise AssertionError(f"{url} HTTP {result['status']}")
    return json.loads(result["body"])


def _put(page, url: str, body: dict) -> dict:
    result = page.evaluate(
        """async ([url, body, clientId]) => {
            const token = localStorage.getItem('Admin-Token');
            const r = await fetch(url, {
                method: 'PUT',
                headers: {
                    'Authorization': 'Bearer ' + token,
                    'clientid': clientId,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify(body)
            });
            return {status: r.status, body: await r.text()};
        }""",
        [url, body, CLIENT_ID],
    )
    if result["status"] != 200:
        raise AssertionError(f"{url} HTTP {result['status']}：{result['body'][:300]}")
    return json.loads(result["body"])


def _set_user_store_scope(ctx, store_ids: list[int]) -> None:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    page.goto(f"{base}/index")
    body = _put(page, f"{base}/dev-api/masterdata/user/dataScope", {
        "userId": USER_ID,
        "scopeTypes": ["7"] if store_ids else [],
        "storeIds": store_ids,
    })
    if body.get("code") != 200:
        raise AssertionError(f"保存用户数据权限失败：{json.dumps(body, ensure_ascii=False)[:300]}")


def setup_user_scope(ctx) -> None:
    _set_user_store_scope(ctx, [int(ctx.vars.get("store_id", "19561"))])


def restore_user_scope(ctx) -> None:
    _set_user_store_scope(ctx, [])


def check_data_permission(ctx) -> None:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    expected_user = ctx.vars.get("expected_user", "13998804413")
    store_id = ctx.vars.get("store_id", "19561")

    page.goto(f"{base}/purchase/qc/packageQc")
    page.locator(".delivery-status-tab").first.wait_for(state="visible", timeout=30000)

    info = _fetch(page, f"{base}/dev-api/masterdata/user/getInfo")
    data = info.get("data") or {}
    user = data.get("user") or {}
    user_name = user.get("userName") or data.get("userName")
    if user_name != expected_user:
        raise AssertionError(f"当前登录账号是 {user_name!r}，期望 {expected_user!r}")

    inside = _sql(
        "select package_no from oms_package where del_flag = '0' "
        f"and store_id = {store_id} and create_time < now() - interval '1 day' "
        "order by create_time desc limit 1",
    )
    outside = _sql(
        "select package_no from oms_package where del_flag = '0' and store_id is not null "
        f"and store_id <> {store_id} and create_time < now() - interval '1 day' "
        "order by create_time desc limit 1",
    )
    if not inside:
        raise AssertionError(f"店铺 {store_id} 没有可验证的包裹")
    if not outside:
        raise AssertionError("找不到店铺范围外的包裹，无法验证过滤")

    inside_body = _fetch(
        page,
        f"{base}/dev-api/oms/package/list?pageNum=1&pageSize=20&packageNoKeyword={inside[0]}",
    )
    inside_rows = inside_body.get("rows") or []
    if inside_body.get("total") != 1 or len(inside_rows) != 1:
        raise AssertionError(f"范围内包裹 {inside[0]} 查不到：total={inside_body.get('total')}")
    if str(inside_rows[0].get("storeId")) != store_id:
        raise AssertionError(f"范围内包裹店铺 {inside_rows[0].get('storeId')}，期望 {store_id}")

    outside_body = _fetch(
        page,
        f"{base}/dev-api/oms/package/list?pageNum=1&pageSize=20&packageNoKeyword={outside[0]}",
    )
    if outside_body.get("total") != 0 or (outside_body.get("rows") or []):
        raise AssertionError(
            f"范围外包裹 {outside[0]} 被查到了：total={outside_body.get('total')}"
        )

    first_page = _fetch(page, f"{base}/dev-api/oms/package/list?pageNum=1&pageSize=200")
    rows = first_page.get("rows") or []
    if not rows:
        raise AssertionError("包裹列表首页为空，无法验证数据权限")
    leaked = sorted({str(row.get("storeId")) for row in rows} - {store_id})
    if leaked:
        raise AssertionError(f"列表出现店铺范围外的数据：{leaked[:10]}")
