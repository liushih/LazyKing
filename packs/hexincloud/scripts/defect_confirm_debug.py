"""调试：直接调用疵品进出确认接口并落盘响应，定位业务错误。"""

from __future__ import annotations

import json
from pathlib import Path


def confirm_and_dump(ctx) -> None:
    page = ctx.page
    confirm_id = ctx.vars["confirm_id"]
    result = page.evaluate(
        """async (id) => {
            const token = localStorage.getItem('Admin-Token');
            const headers = {'Content-Type': 'application/json'};
            if (token) headers['Authorization'] = 'Bearer ' + token;
            headers['clientid'] = 'e5cd7e4891bf95d1d19206ce24a7b32e';
            const r = await fetch('/dev-api/wms/defectInOutConfirm/' + id + '/confirm', {
                method: 'POST', headers
            });
            return {status: r.status, body: await r.text()};
        }""",
        str(confirm_id),
    )
    out = Path(ctx.workspace_dir) / "browser" / "probes" / "defect-confirm-response.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
