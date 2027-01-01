# -*- coding: utf-8 -*-
"""搜尋、/pages、自動完成與 sitemap 不列出目前使用者沒有權限的頁面"""

from urllib.parse import urlsplit

from odoo import models

from .ir_http import _DESIGNER_GROUP


class Website(models.Model):
    _inherit = 'website'

    def _woow_filters_listing(self):
        """要不要過濾清單：使用者通過所有規則、或是網站設計者（要編輯與連結頁面）時不過濾"""
        user = self.env.user
        return not user._has_group(_DESIGNER_GROUP) and any(
            not self.env['ir.http']._woow_rule_allows(rule, user)
            for rule in self.env['woow.website.auth.rule']._get_active_rules(self.id))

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

    def _search_with_fuzzy(self, search_type, search, limit, order, options):
        """有輸入搜尋字時，筆數與建議字也不計入不能開的結果（頁面已在查詢條件排除）"""
        count, details, fuzzy_term = super()._search_with_fuzzy(search_type, search, limit, order, options)
        website = self.get_current_website()
        if not search or not website._woow_filters_listing():
            return count, details, fuzzy_term
        for detail in details:
            results = detail['results']
            if results._name == 'website.page' or 'website_url' not in results._fields:
                continue
            if detail['count'] > len(results):
                # 只取了前 limit 筆：要看全部才知道可以開的有幾筆，也才能補滿
                results = self.env[detail['model']]._search_fetch(detail, fuzzy_term or search, None, order)[0]
            visible = results.filtered(lambda record: website._woow_can_open(record.website_url))
            detail.update(results=visible[:limit] if limit else visible, count=len(visible))
        count = sum(detail['count'] for detail in details)
        return count, details, count and fuzzy_term

    def _search_render_results(self, search_details, limit):
        """其他模組的搜尋結果（文章、活動、商品…）指向受保護網址時也不顯示"""
        website = self.get_current_website()
        if website._woow_filters_listing():
            for detail in search_details:
                if 'website_url' in detail['results']._fields:
                    detail['results'] = detail['results'].filtered(
                        lambda record: website._woow_can_open(record.website_url))
        return super()._search_render_results(search_details, limit)
