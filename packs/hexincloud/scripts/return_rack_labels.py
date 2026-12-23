"""返架中心字典中文校验：切到「全部」页签，读取加工来源行的来源类型/单据类型/前节点文案。"""

from __future__ import annotations

import json
import time
from pathlib import Path

TARGET_TASK_NOS = ["RR26111701016", "RR26111701015"]


def labels(ctx) -> None:
    page = ctx.page
    base = ctx.vars["BASE_URL"].rstrip("/")
    out = Path(ctx.workspace_dir) / "artifacts" / f"return-rack-labels-{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)

    page.goto(f"{base}/index")
    page.wait_for_url(lambda url: "/login" not in url, timeout=30000)
    page.wait_for_timeout(800)

    page.goto(f"{base}/wms/outboundOps/returnRack")
    page.locator(".return-rack-status-tab").first.wait_for(state="visible", timeout=30000)
    page.locator(".return-rack-status-tab", has_text="全部").first.click()
    page.wait_for_timeout(1200)

    rows = page.evaluate(
        """(targets) => {
            const result = [];
            for (const tr of document.querySelectorAll('table tbody tr')) {
                const text = tr.innerText || '';
                if (targets.some((t) => text.includes(t))) {
                    result.push({ text: text.replace(/\\s+/g, ' ').trim() });
                }
            }
            return result;
        }""",
        TARGET_TASK_NOS,
    )
    page.screenshot(path=str(out / "return-rack-all.png"))
    (out / "rows.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    english = [token for token in ("PROCESSING_QC", "PROCESSING_CANCEL", "PROCESSING") if any(token in row["text"] for row in rows)]
    if english:
        raise AssertionError(f"页面仍显示英文枚举：{english}；行内容：{rows}")
    if not rows:
        raise AssertionError(f"未在「全部」页签找到目标返架任务 {TARGET_TASK_NOS}")
    print(str(out))
