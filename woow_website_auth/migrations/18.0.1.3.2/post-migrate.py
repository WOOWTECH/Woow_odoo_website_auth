# -*- coding: utf-8 -*-
"""18.0.1.3.2：原文改為英文後，補上 noupdate 資料的英文原文

security.xml 的會員分類與 Silver／Gold 群組放在 noupdate="1"，-u 時不會重寫，
英文介面會繼續看到舊的中文原文。只在 en_US 值仍是舊版預設中文時才改成英文；
管理員自己改過的內容不動。系統有啟用 zh_TW 時，中文原字保留在 zh_TW。

可重複執行：已經是英文的資料不會再被更新。
"""

import logging

_logger = logging.getLogger(__name__)

# (xmlid 名稱, 資料表, 欄位, 舊版中文原文, 英文原文)
_NOUPDATE_TEXTS = [
    ('module_category_membership', 'ir_module_category', 'description',
     '會員等級管理', 'Manage membership levels'),
    ('group_member_silver', 'res_groups', 'comment',
     '銀級會員，繼承 Portal 權限', 'Silver members; inherits Portal access'),
    ('group_member_gold', 'res_groups', 'comment',
     '金級會員，繼承 Silver 權限（自動包含 Portal）',
     'Gold members; inherits Silver access (Portal is included automatically)'),
]


def migrate(cr, version):
    if not version:
        return
    cr.execute("SELECT 1 FROM res_lang WHERE code = 'zh_TW' AND active")
    has_zh_tw = bool(cr.fetchone())
    for name, table, field, old, new in _NOUPDATE_TEXTS:
        keep = 'jsonb_build_object(\'zh_TW\', %(old)s::text)' if has_zh_tw else "'{}'::jsonb"
        cr.execute(f"""
            UPDATE {table} t
               SET {field} = {keep} || t.{field} || jsonb_build_object('en_US', %(new)s::text)
              FROM ir_model_data d
             WHERE d.module = 'woow_website_auth' AND d.name = %(name)s
               AND d.res_id = t.id
               AND t.{field}->>'en_US' = %(old)s
        """, {'name': name, 'old': old, 'new': new})
        if cr.rowcount:
            _logger.info('woow_website_auth: %s.%s source text is now English', name, field)
