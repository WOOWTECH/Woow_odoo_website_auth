# -*- coding: utf-8 -*-
"""搜尋、/pages、自動完成與 sitemap 不列出目前使用者沒有權限的頁面"""

from urllib.parse import urlsplit

from odoo import models

from .ir_http import _DESIGNER_GROUP


class Website(models.Model):
    _inherit = 'website'

    def _woow_filters_listing(self):
        """要不要過濾清單：沒有規則、或使用者是網站設計者（要編輯與連結頁面）時不過濾"""
        return bool(
            self.env['woow.website.auth.rule']._get_active_rules(self.id)
            and not self.env.user._has_group(_DESIGNER_GROUP))

    def _woow_can_open(self, url):
        """目前使用者在本網站能不能開 url（站外或相對網址不判斷）"""
        path = urlsplit(url or '').path
        return not path.startswith('/') or not self.env['ir.http']._woow_check_url(
            self, self.env.user, path)[1]

    def _get_website_pages(self, domain=None, order='name', limit=None):
        pages = super()._get_website_pages(domain=domain, order=order, limit=limit)
        website = self.get_current_website()
        if website._woow_filters_listing():
            pages = pages.filtered(lambda page: website._woow_can_open(page.url))
        return pages

    def _enumerate_pages(self, query_string=None, force=False):
        website = self or self.get_current_website()
        filters = website._woow_filters_listing()
        for loc in super()._enumerate_pages(query_string=query_string, force=force):
            if not filters or website._woow_can_open(loc['loc']):
                yield loc

    def _search_render_results(self, search_details, limit):
        """其他模組的搜尋結果（文章、活動、商品…）指向受保護網址時也不顯示"""
        website = self.get_current_website()
        if website._woow_filters_listing():
            for detail in search_details:
                if 'website_url' in detail['results']._fields:
                    detail['results'] = detail['results'].filtered(
                        lambda record: website._woow_can_open(record.website_url))
        return super()._search_render_results(search_details, limit)
