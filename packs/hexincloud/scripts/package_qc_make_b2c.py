"""T-16603 造一条 B2C 包裹：低库存 SKU、生成包裹、保存质检要求。"""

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

ORDER_ID = "905677963935846423"
ORDER_ITEM_ID = "905677963994566678"
ORDER_NO = "AMZ261104123380"


def _sql(statement: str, commit: bool = False) -> list[str]:
    cmd = [str(PY), str(QUERY), "--env", "dev",
           "--db", "hexin_oms", "--sql", statement]
    if commit:
        cmd.append("--commit")
    out = subprocess.check_output(cmd, cwd=str(ROOT), text=True, encoding="utf-8", errors="replace")
    return [line for line in out.splitlines() if line and "行，影响" not in line]


def _post(page, base: str, path: str, body: dict) -> dict:
    result = page.evaluate(
        """async ([url, body, clientId]) => {
            const token = localStorage.getItem('Admin-Token');
            const r = await fetch(url, {
                method: 'POST',
                headers: {
                    'Authorization': 'Bearer ' + token,
                    'clientid': clientId,
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify(body)
            });
            return {status: r.status, body: await r.text()};
        }""",
        [base + path, body, CLIENT_ID],
    )
    if result["status"] != 200:
        raise AssertionError(f"{path} HTTP {result['status']}：{result['body'][:300]}")
    return json.loads(result["body"])


def make_b2c_package(ctx) -> None:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    page.goto(f"{base}/index")

    existing = _sql(
        f"select p.id, p.package_no from oms_package p where p.order_id = {ORDER_ID} and p.del_flag = '0'",
    )
    if existing:
        package_id, package_no = existing[0].split("\t")[:2]
    else:
        _sql(
            f"update oms_order set fulfillment_type = 'b_to_c' where id = {ORDER_ID} and order_status = 'wait_review'",
            commit=True,
        )
        created = _post(page, base, "/dev-api/oms/order/generatePackage", {
            "orderId": ORDER_ID,
            "dispatchType": "manual",
            "packages": [[{"orderItemId": ORDER_ITEM_ID, "planShipQty": 1}]],
        })
        if created.get("code") != 200 or not created.get("data"):
            raise AssertionError(f"生成包裹失败：{json.dumps(created, ensure_ascii=False)[:400]}")
        rows = _sql(
            f"select id, package_no, coalesce(shipping_method, '') from oms_package "
            f"where order_id = {ORDER_ID} and del_flag = '0' order by create_time desc limit 1",
        )
        if not rows:
            raise AssertionError("生成包裹后查不到包裹")
        fields = rows[0].split("\t")
        package_id, package_no = fields[0], fields[1]
        if fields[2] != "b_to_c":
            raise AssertionError(f"包裹发货方式 {fields[2]!r}，期望 b_to_c")

    requirement = _sql(
        f"select id from oms_package_qc_requirement where package_id = {package_id} "
        "and outbound_order_id is null",
    )
    if not requirement:
        saved = _post(page, base, "/dev-api/oms/packageQc/requirement", {
            "packageId": package_id,
            "needQc": True,
            "inspectionCategory": "pkg_normal",
            "execution": "full_inspection",
            "remark": "T-16603 全不发分支验证",
            "transferred": False,
            "shortage": False,
        })
        if saved.get("code") != 200:
            raise AssertionError(f"保存质检要求失败：{json.dumps(saved, ensure_ascii=False)[:400]}")

    target = Path(ctx.workspace_dir) / "artifacts" / "package-qc-b2c-setup.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({
        "order_no": ORDER_NO,
        "package_id": package_id,
        "package_no": package_no,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
