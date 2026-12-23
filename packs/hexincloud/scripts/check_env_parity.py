"""三环境对象对平：包裹质检表、加工字段、返架字典、加工权限。"""
from __future__ import annotations
import os, sys
from pathlib import Path
import psycopg

import sys as _sys
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in _sys.path:
    _sys.path.insert(0, str(_HERE))
from _project_paths import env_file

ENV_FILE = env_file()
vals = {}
for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        vals[k.strip()] = v.strip()

def rows(prefix, db, sql, params=()):
    with psycopg.connect(host=vals[f"{prefix}_HOST"], port=vals[f"{prefix}_PORT"],
                         user=vals[f"{prefix}_USER"], password=vals[f"{prefix}_PASSWORD"],
                         dbname=db, connect_timeout=10) as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()

for prefix in ("DEV", "TEST", "UAT"):
    print("=====", prefix)
    print("  oms_package_qc 表:", rows(prefix, "hexin_oms",
        "select string_agg(table_name, ',' order by table_name) from information_schema.tables "
        "where table_schema='public' and table_name like 'oms_package_qc%%'"))
    print("  oms_qc_inspection 质检新增列:", rows(prefix, "hexin_oms",
        "select string_agg(column_name, ',' order by column_name) from information_schema.columns "
        "where table_name='oms_qc_inspection' and column_name in "
        "('assign_by','review_defective_qty','related_picking_order_no','qc_type','source_doc_type')"))
    print("  返架字典:", rows(prefix, "hexin_masterdata",
        "select string_agg(dict_type||'='||dict_value, ',' order by dict_type, dict_value) from sys_dict_data "
        "where (dict_type='wms_return_rack_source_doc_type' and dict_value in ('PROCESSING_QC','PROCESSING_CANCEL','PACKAGE_QC')) "
        "or (dict_type='wms_return_rack_source_type' and dict_value='PROCESSING')"))
    print("  包裹质检菜单数:", rows(prefix, "hexin_masterdata",
        "select count(*) from sys_menu where perms like 'oms:packageQc%%' or perms like 'wms:packageQc%%'"))
    print("  加工权限:", rows(prefix, "hexin_masterdata",
        "select string_agg(perms, ',' order by perms) from sys_menu where perms in "
        "('wms:processingPlan:qcConfirm','wms:processingOutbound:notifyQc','wms:processingOutbound:cancel')"))
