# -*- coding: utf-8 -*-
"""website.page：選單顯示網站名、搜尋排除受保護頁、網址異動時清規則快取"""

from odoo import _, api, fields, models


class WebsitePage(models.Model):
    _inherit = 'website.page'

    # 規則最後寫入的「保護狀態 網址」（公開為 public）；有人手動改成別的保護時為 manual。
    # Odoo 另建網站專屬頁時由 copy_data 帶上，所以專屬頁也認得出來；空白代表沒有紀錄
    woow_synced_state = fields.Char(string='Protection Written by Rules', readonly=True)

    @api.depends('name', 'url', 'website_id')
    @api.depends_context('woow_show_website')
    def _compute_display_name(self):
        """規則表單的頁面選單：同名同網址的通用頁與網站專屬頁要分得出來"""
        super()._compute_display_name()
        if self.env.context.get('woow_show_website'):
            for page in self:
                page.display_name = '%s (%s) [%s]' % (
                    page.name, page.url, page.sudo().website_id.name or _('All websites'))

    def _woow_is_managed(self):
        """目前的保護是不是規則寫入的

        只看紀錄（頁面上的，或規則記下自己同步到這一頁的），不用「狀態剛好和規則相同」
        推定；沒有紀錄一律當作手動設定的。
        """
        self.ensure_one()
        Rule = self.env['woow.website.auth.rule'].sudo().with_context(active_test=False)
        state = Rule._get_page_state(self.view_id)  # 寫入途中頁面上的相關欄位讀不到值，要看 view
        if self.woow_synced_state == 'manual':
            return False
        return self.woow_synced_state == Rule._get_sync_mark(self, state) or bool(state and Rule.search_count([
            ('synced_page_id', '=', self.id), ('synced_page_state', '=', state)], limit=1))

    def copy_data(self, default=None):
        """Odoo 替網站另建專屬頁（帶 view_id）時：來源由規則管理就帶上規則的紀錄，其餘算手動"""
        vals_list = super().copy_data(default=default)
        Rule = self.env['woow.website.auth.rule']
        for page, vals in zip(self.sudo(), vals_list):
            state = Rule._get_page_state(page.view_id)
            if (default or {}).get('view_id') and vals.get('url') == page.url and page._woow_is_managed():
                vals['woow_synced_state'] = Rule._get_sync_mark(page, state)
            else:
                vals['woow_synced_state'] = state and 'manual'
        return vals_list

    def write(self, vals):
        if not vals.keys() & {'visibility', 'groups_id'}:
            result = super().write(vals)
        else:
            by_hand = 'woow_synced_state' not in vals
            views = self.view_id
            states = views._woow_get_page_states() if by_hand else {}
            result = super(WebsitePage, self.with_context(woow_page_write=True)).write(vals)
            if by_hand:
                views._woow_mark_by_hand(states)
        if vals.keys() & {'url', 'website_id', 'view_id'}:
            # 規則快取存的是頁面網址與網站，要在寫入之後再清一次
            self.env.registry.clear_cache()
        return result

    @api.model
    def _search_get_detail(self, website, order, options):
        """沒權限的頁面整個網址排除，名稱、網址、內文與模糊比對的建議字都不會出現"""
        detail = super()._search_get_detail(website, order, options)
        if website._woow_filters_listing():
            urls = set(self.sudo().search(website.website_domain()).mapped('url'))
            hidden = [url for url in urls if not website._woow_can_open(url)]
            if hidden:
                detail['base_domain'].append([('url', 'not in', hidden)])
        return detail
