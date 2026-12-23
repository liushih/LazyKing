"""加工出库提货单附件上传：接管原生文件选择框。"""

from __future__ import annotations

import tempfile
from pathlib import Path


def upload_delivery_file(ctx) -> None:
    page = ctx.page
    tmp = Path(tempfile.gettempdir()) / "processing_delivery_attachment.txt"
    tmp.write_text("processing outbound delivery attachment\n", encoding="utf-8")
    item = page.get_by_text("上传提货单附件", exact=True).last
    with page.expect_file_chooser(timeout=20000) as chooser:
        ctx.watch.click(item)
    chooser.value.set_files(str(tmp))
