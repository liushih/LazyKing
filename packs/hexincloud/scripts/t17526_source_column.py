"""探针：读取提货单列表首屏的「来源」列展示，以及接口返回的 sourceType 分布。"""

from __future__ import annotations

import json


def dump_source_column(ctx) -> None:
    result = ctx.page.evaluate(
        """async () => {
          const token = localStorage.getItem('Admin-Token');
          const headers = {
            Authorization: 'Bearer ' + token,
            clientid: 'e5cd7e4891bf95d1d19206ce24a7b32e'
          };
          const resp = await fetch('/prod-api/wms/deliveryOrder/list?pageNum=1&pageSize=100', { headers });
          const body = await resp.json();
          const rows = Array.isArray(body.rows) ? body.rows : [];
          const byType = rows.reduce((acc, row) => {
            const key = row.sourceType || 'NULL';
            acc[key] = (acc[key] || 0) + 1;
            return acc;
          }, {});
          const table = document.querySelector('table');
          const headerCells = table
            ? Array.from(table.querySelectorAll('thead th')).map((th) => th.textContent.trim())
            : [];
          const bodyRows = table
            ? Array.from(table.querySelectorAll('tbody tr')).map((tr) =>
                Array.from(tr.querySelectorAll('td')).map((td) => td.textContent.trim())
              )
            : [];
          return {
            code: body.code,
            total: body.total,
            sourceTypes: byType,
            processSample: rows.filter((row) => row.sourceType === 'PROCESS').slice(0, 3).map((row) => row.deliveryNo),
            salesSample: rows.filter((row) => row.sourceType === 'SALES').slice(0, 3).map((row) => row.deliveryNo),
            headers: headerCells,
            rowCount: bodyRows.length,
            firstRows: bodyRows.slice(0, 5)
          };
        }"""
    )
    print("SOURCE_COLUMN " + json.dumps(result, ensure_ascii=False))
