"""重建 dev 的 md_company 缓存：先读全量公司 ID，再逐个调用按 ID 查询让应用写回缓存。"""

from __future__ import annotations

import json


def rebuild_company_cache(ctx) -> None:
    result = ctx.page.evaluate(
        """async () => {
          const token = localStorage.getItem('Admin-Token');
          const headers = {
            Authorization: 'Bearer ' + token,
            clientid: 'e5cd7e4891bf95d1d19206ce24a7b32e'
          };
          const allResp = await fetch('/prod-api/masterdata/company/redis', { headers });
          const allBody = await allResp.json();
          const ids = (Array.isArray(allBody.data) ? allBody.data : []).map((item) => item.id);
          const failures = [];
          for (const id of ids) {
            const resp = await fetch('/prod-api/masterdata/company/' + id, { headers });
            const body = await resp.json();
            if (body.code !== 200) {
              failures.push({ id, code: body.code, msg: body.msg });
            }
          }
          const afterResp = await fetch('/prod-api/masterdata/company/redis', { headers });
          const afterBody = await afterResp.json();
          const after = Array.isArray(afterBody.data) ? afterBody.data : [];
          return {
            ids: ids.length,
            failures,
            afterCount: after.length,
            has56: after.some((item) => String(item.id) === '56'),
            sampleIds: after.slice(0, 5).map((item) => item.id)
          };
        }"""
    )
    print("COMPANY_CACHE_REBUILD " + json.dumps(result, ensure_ascii=False))
