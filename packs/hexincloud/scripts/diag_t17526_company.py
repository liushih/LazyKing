"""诊断：页面内直接调用公司主体字典接口，确认 id=56 是否返回。"""

from __future__ import annotations

import json


def dump_company_dict(ctx) -> None:
    result = ctx.page.evaluate(
        """async () => {
          const token = localStorage.getItem('Admin-Token');
          const tokenInfo = {
            rawPrefix: token ? token.slice(0, 12) : null,
            rawLength: token ? token.length : 0,
            keys: Object.keys(localStorage)
          };
          let resp;
          let path;
          for (const base of ['/prod-api', '/dev-api', '']) {
            resp = await fetch(base + '/masterdata/company/redis', {
              headers: {
                Authorization: 'Bearer ' + token,
                clientid: 'e5cd7e4891bf95d1d19206ce24a7b32e'
              }
            });
            const text = await resp.clone().text();
            if (text.trim().startsWith('{')) {
              path = base || '(root)';
              break;
            }
          }
          const body = await resp.json();
          const list = Array.isArray(body.data) ? body.data : [];
          const listResp = await fetch('/prod-api/wms/deliveryOrder/list?pageNum=1&pageSize=10', {
            headers: {
              Authorization: 'Bearer ' + token,
              clientid: 'e5cd7e4891bf95d1d19206ce24a7b32e'
            }
          });
          const listBody = await listResp.json();
          const rows = Array.isArray(listBody.rows) ? listBody.rows : [];
          return {
            path,
            tokenInfo,
            status: resp.status,
            code: body.code,
            count: list.length,
            has56: list.some((item) => String(item.id) === '56'),
            listCount: rows.length,
            firstRows: rows.slice(0, 5).map((row) => ({
              deliveryNo: row.deliveryNo,
              sourceType: row.sourceType,
              shippingCompanyId: row.shippingCompanyId,
              deliveryStatus: row.deliveryStatus
            })),
            sample: list.slice(0, 3).map((item) => ({ id: item.id, name: item.companyName }))
          };
        }"""
    )
    print("COMPANY_DICT_RESULT " + json.dumps(result, ensure_ascii=False))
