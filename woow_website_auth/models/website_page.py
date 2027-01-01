# -*- coding: utf-8 -*-
"""website.page：選單顯示網站名、搜尋排除受保護頁、網址異動時清規則快取"""

from odoo import _, api, fields, models


class WebsitePage(models.Model):
    _inherit = 'website.page'

    # 規則最後寫入的「保護狀態 網址」（公開為 public）；有人手動改成別的保護時為 manual。
    # Odoo 另建網站專屬頁時會一起複製，所以專屬頁也認得出來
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

    def write(self, vals):
        Rule = self.env['woow.website.auth.rule']
        by_hand = vals.keys() & {'visibility', 'groups_id'} and 'woow_synced_state' not in vals
        states = {page: Rule._get_page_state(page) for page in self} if by_hand else {}
        result = super().write(vals)
        for page, state in states.items():
            new_state = Rule._get_page_state(page)
            if new_state != state:
                super(WebsitePage, page).write({'woow_synced_state': new_state and 'manual'})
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
