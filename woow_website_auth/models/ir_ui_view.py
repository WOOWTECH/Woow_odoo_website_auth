# -*- coding: utf-8 -*-
"""ir.ui.view：直接改 view 的可見性、或寫入時另建網站專屬頁，也要記得是手動設定的"""

from odoo import models


class View(models.Model):
    _inherit = 'ir.ui.view'

    def write(self, vals):
        if not vals.keys() & {'visibility', 'groups_id'} or self.env.context.get('woow_page_write'):
            return super().write(vals)  # 從 website.page 寫入的由那邊記
        before = self._woow_get_page_states()
        result = super().write(vals)
        self._woow_mark_by_hand(before)
        return result

    def _woow_get_page_states(self):
        """這些 view 和同 key 的其他網站版本，所屬頁面目前的保護狀態：{view: state}"""
        Rule = self.env['woow.website.auth.rule']
        views = self.sudo().with_context(active_test=False).filtered('page_ids')
        keys = [key for key in views.mapped('key') if key]
        if keys:
            views |= views.search([('key', 'in', keys)])
        return {view: Rule._get_page_state(view) for view in views if view.page_ids}

    def _woow_mark_by_hand(self, before):
        """保護被規則以外的寫入改過的頁面記為手動；這次寫入才另建的專屬頁和來源的共用頁比"""
        sources = {view.key: state for view, state in before.items() if not view.website_id}
        for view, state in self._woow_get_page_states().items():
            if state != before.get(view, sources.get(view.key, '')):
                view.page_ids.write({'woow_synced_state': state and 'manual'})
