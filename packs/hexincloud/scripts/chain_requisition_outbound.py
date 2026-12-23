"""领用出库链路：部门领用申请 → 审批 → 现场交接出库 → 拣货/核单 → 确认交付（已发放）。

申请人用非 admin 账号（HEXIN_REQ_USERNAME/PASSWORD），审批用当前 admin 账号。
领用不允许申请人自审，两个账号缺一不可。
交付方式固定 ONSITE；寄送（SHIPPING）需要真实运单号，未接入。
"""

from __future__ import annotations

import os
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import probe_step  # noqa: E402  (同目录脚本)
from chain import ChainError, _get, _post  # noqa: E402
from hexin_client import HexinClient  # noqa: E402
import hexin_client as _hexin_client  # noqa: E402

DEFAULTS = {
    "warehouse_id": 565,
    "company_id": 46,
    "dept_id": 1844462,
    "responsible_user_id": 624175565,
    "sku_id": 286524,
    "sku": "MT240027-WH1-L",
    "quantity": 2,
    "picker_user_id": 1,
}


def _apply_env(ctx: dict) -> dict:
    env = dict(ctx.get("env") or {})
    base = (env.get("base_url") or "").rstrip("/")
    if base:
        _hexin_client.BASE_URL = base
        probe_step.BASE_URL = base
    if env.get("db_prefix"):
        os.environ["HEXIN_DB_PREFIX"] = env["db_prefix"]
    out = dict(DEFAULTS)
    for key in DEFAULTS:
        if env.get(key) not in (None, ""):
            out[key] = int(env[key]) if isinstance(DEFAULTS[key], int) else env[key]
    return out


def _client(role: str) -> HexinClient:
    """role=applicant 用领用申请人账号；role=approver 用当前 admin 账号。"""
    token_dir = _hexin_client.TOKEN_DIR
    env_name = os.getenv("HEXIN_ENV_NAME", "dev")
    if role == "applicant":
        username = os.getenv("HEXIN_REQ_USERNAME")
        password = os.getenv("HEXIN_REQ_PASSWORD")
        if not username or not password:
            raise ChainError("login", "缺少申请人账号：在 .env 配置 HEXIN_REQ_USERNAME/HEXIN_REQ_PASSWORD")
        _hexin_client.USERNAME = username
        _hexin_client.PASSWORD = password
        _hexin_client.TOKEN_FILE = token_dir / f".token_req_{env_name}.json"
    else:
        _hexin_client.USERNAME = os.getenv("HEXIN_USERNAME", "admin")
        _hexin_client.PASSWORD = os.getenv("HEXIN_PASSWORD", "")
        _hexin_client.TOKEN_FILE = token_dir / f".token_{env_name}.json"
    client = HexinClient()
    # 必须在切换下一个角色的全局账号之前登录并缓存 token，login 惰性执行会串号
    client.login()
    return client


def _status(client: HexinClient, app_id: str) -> str:
    res = _get(client, "detail", f"/wms/requisition/{app_id}")
    return str((res.data or {}).get("status") or "")


def _create_application(applicant: HexinClient, cfg: dict, purpose: str) -> str:
    body = {
        "warehouseId": cfg["warehouse_id"],
        "companyId": cfg["company_id"],
        "deptId": cfg["dept_id"],
        "responsibleUserId": cfg["responsible_user_id"],
        "purpose": purpose,
        "applicationType": "DEPARTMENT",
        "research": False,
        "details": [{"skuId": cfg["sku_id"], "quantity": cfg["quantity"]}],
    }
    res = _post(applicant, "apply", "/wms/requisition", body)
    app_id = str(res.data)
    if not app_id or app_id == "None":
        raise ChainError("apply", f"未返回领用申请ID：{res}")
    return app_id


def _application_line_id(app_id: str) -> int:
    rows = probe_step.fetch_all(
        "hexin_wms",
        "select id from wms_requisition_line where application_id=%s order by id limit 1",
        (int(app_id),),
    )
    if not rows:
        raise ChainError("apply", f"领用申请 {app_id} 没有明细")
    return rows[0][0]


def _submit(applicant: HexinClient, app_id: str) -> None:
    _post(applicant, "submit", f"/wms/requisition/{app_id}/submit",
          {"requestKey": f"req-submit-{app_id}"})


def _approve(approver: HexinClient, app_id: str, timeout: int = 30) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = _status(approver, app_id)
        if status == "APPROVED":
            return
        if status != "PENDING":
            raise ChainError("approve", f"领用申请状态异常：{status}")
        _post(approver, "approve", f"/wms/requisition/{app_id}/approve",
              {"requestKey": f"req-approve-{app_id}", "pass": True})
        time.sleep(2)
    raise ChainError("approve", "领用申请审批 30 秒内未通过")


def _upload_attachment(client: HexinClient) -> str:
    res = client.post_multipart(
        "/resource/oss/upload",
        files={"file": ("requisition.png", probe_step.PROBE_PNG, "image/png")},
    )
    if not res.ok or not (res.data or {}).get("ossId"):
        raise ChainError("handover", f"交接凭证上传失败：{res}")
    return str(res.data["ossId"])


def _create_outbound(applicant: HexinClient, app_id: str, line_id: int, qty: int) -> dict:
    body = {
        "requestKey": f"req-outbound-{app_id}-{uuid.uuid4().hex[:8]}",
        "deliveryMode": "ONSITE",
        "details": [{"applicationLineId": line_id, "quantity": qty}],
    }
    res = _post(applicant, "outbound", f"/wms/requisition/{app_id}/outbounds", body)
    data = res.data or {}
    doc_id = str(data.get("id") or "")
    if not doc_id:
        raise ChainError("outbound", f"未返回出库单ID：{res}")
    return {"doc_id": doc_id, "out_no": data.get("outboundNo") or f"LYC{doc_id}"}


def _handover(applicant: HexinClient, doc_id: str) -> None:
    oss_id = _upload_attachment(applicant)
    _post(applicant, "handover", f"/wms/requisition/outbounds/{doc_id}/handover", {
        "requestKey": f"req-handover-{doc_id}",
        "attachmentIds": [oss_id],
        "signedBy": "adapter",
        "remark": "adapter 领用出库造数",
    })


def _plan_ids(out_no: str) -> list[int]:
    rows = probe_step.fetch_all(
        "hexin_wms",
        "select id from wms_picking_plan where outbound_order_no=%s and del_flag='0'",
        (out_no,),
    )
    return [row[0] for row in rows]


def _bind_and_print(client: HexinClient, out_no: str, picker_id: int) -> list[str]:
    plan_ids = _plan_ids(out_no)
    if not plan_ids:
        raise ChainError("print", f"未找到拣货计划 {out_no}")
    _post(client, "print", "/wms/pickingPlan/bindPicker",
          {"planIds": plan_ids, "bindTargetPicker": picker_id, "bindWaitPickOnly": True})
    row = probe_step.fetch_all(
        "hexin_wms",
        "select picking_group, warehouse_id, picker from wms_picking_plan where id=%s",
        (plan_ids[0],),
    )[0]
    picking_group, warehouse_id, picker = row
    res = _post(client, "print", "/wms/pickingPlan/printAdvance", {
        "planIds": plan_ids,
        "pickingGroup": picking_group,
        "warehouseId": warehouse_id,
        "picker": picker,
        "pickingPrintType": "picking",
        "pickingPrintTime": time.strftime("%Y-%m-%d %H:%M:%S"),
        "pickingPrintMethod": "piece_picking",
    })
    data = res.data or {}
    nos = data.get("pickingOrderNos") or ([data["pickingOrderNo"]] if data.get("pickingOrderNo") else [])
    if not nos:
        raise ChainError("print", f"未生成拣货单：{res}")
    return nos


def _complete_pick(client: HexinClient, picking_order_nos: list[str]) -> None:
    for picking_order_no in picking_order_nos:
        rows = probe_step.fetch_all(
            "hexin_wms",
            "select outbound_order_no, picking_sku, operation_qty, inventory_id, loc_id "
            "from wms_picking_detail where picking_order_no=%s and del_flag='0'",
            (picking_order_no,),
        )
        details = [
            {"outboundOrderNo": out_no, "pickingSku": sku, "operationQty": int(qty),
             "inventoryId": inventory_id, "locId": loc_id}
            for out_no, sku, qty, inventory_id, loc_id in rows
        ]
        _post(client, "pick", "/wms/pickList/completePick",
              {"orders": [{"pickingOrderNo": picking_order_no, "details": details}]})


def _check(client: HexinClient, out_no: str, warehouse_id: int) -> None:
    """领用无包裹，按「包裹编号核单」：packageNo 就是出库单号（拣货计划 package_no）。"""
    _post(client, "check-scan", "/wms/checkTask/scanPackage", {
        "packageNo": out_no,
        "warehouseId": warehouse_id,
    })
    _post(client, "check-weight", "/wms/checkTask/submitWeight/package", {
        "packageNo": out_no,
        "ckWeight": 1,
        "outboundOrderNo": out_no,
    })


def _assert_status(out_no: str, expect: str) -> None:
    rows = probe_step.fetch_all(
        "hexin_wms",
        "select out_status from wms_order_out where out_no=%s and del_flag='0'",
        (out_no,),
    )
    got = rows[0][0] if rows else "无出库单"
    if got != expect:
        raise ChainError("verify", f"出库单 {out_no} 状态 {got}，期望 {expect}")


def run(ctx, resp=None) -> dict:
    cfg = _apply_env(ctx)
    os.environ["HEXIN_ENV_NAME"] = str((ctx.get("env") or {}).get("name") or "dev")
    external_no = ctx["external_no"]
    stop_at = (ctx.get("stop_at") or "SHIPPED").upper()

    def stage(name: str) -> None:
        ctx["stage"] = name

    stage("登录")
    applicant = _client("applicant")
    approver = _client("approver")

    stage("创建领用申请")
    app_id = _create_application(applicant, cfg, f"adapter-{external_no}")
    ctx["application_id"] = app_id
    line_id = _application_line_id(app_id)

    stage("提交审批")
    _submit(applicant, app_id)
    stage("审批")
    _approve(approver, app_id)

    stage("创建领用出库单")
    outbound = _create_outbound(applicant, app_id, line_id, cfg["quantity"])
    ctx.update(outbound)
    out_no = outbound["out_no"]
    if stop_at in ("ALLOCATED", "WAIT_PICK", "待拣货"):
        stage("完成")
        return {"application_id": app_id, "out_no": out_no}

    stage("登记交接凭证")
    _handover(applicant, outbound["doc_id"])

    stage("绑定拣货员并打印")
    picking_order_nos = _bind_and_print(approver, out_no, cfg["picker_user_id"])
    stage("完成拣货")
    _complete_pick(approver, picking_order_nos)
    stage("核单")
    _check(approver, out_no, cfg["warehouse_id"])

    if stop_at in ("WAIT_SEND", "待发货", "待交付"):
        _assert_status(out_no, "WAIT_SEND")
        stage("完成")
        return {"application_id": app_id, "out_no": out_no}

    stage("确认交付")
    _post(applicant, "issue", f"/wms/requisition/outbounds/{outbound['doc_id']}/issue", {
        "requestKey": f"req-issue-{outbound['doc_id']}",
    })
    _assert_status(out_no, "SEND")
    stage("完成")
    return {"application_id": app_id, "out_no": out_no}
