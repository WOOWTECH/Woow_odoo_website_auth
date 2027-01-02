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

    def _woow_filter_results(self, detail, results):
        """搜尋結果只留目前使用者能開的

        沒有 website_url 欄位的模型（例如部落格）網址是顯示時才組出來的，而且用的是 id；
        規則填的是網址列上的「名稱-id」，兩種都要能開。
        """
        if 'website_url' in results._fields:
            return results.filtered(lambda record: self._woow_can_open(record.website_url))
        name = detail['mapping'].get('website_url', {}).get('name')
        if not name or not results:
            return results
        urls = {data['id']: data.get(name) or '' for data in results._search_render_results(
            detail['fetch_fields'], detail['mapping'], detail['icon'], len(results))}
        slug = self.env['ir.http']._slug

        def can_open(record):
            url = urls.get(record.id, '')
            named = '/'.join(slug(record) if part == str(record.id) else part for part in url.split('/'))
            return self._woow_can_open(url) and self._woow_can_open(named)
        return results.filtered(can_open)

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
            if results._name == 'website.page':
                continue
            if detail['count'] > len(results):
                # 只取了前 limit 筆：要看全部才知道可以開的有幾筆，也才能補滿
                results = self.env[detail['model']]._search_fetch(detail, fuzzy_term or search, None, order)[0]
            visible = website._woow_filter_results(detail, results)
            detail.update(results=visible[:limit] if limit else visible, count=len(visible))
        count = sum(detail['count'] for detail in details)
        return count, details, count and fuzzy_term

    def _search_render_results(self, search_details, limit):
        """其他模組的搜尋結果（文章、活動、商品…）指向受保護網址時也不顯示"""
        website = self.get_current_website()
        if website._woow_filters_listing():
            for detail in search_details:
                detail['results'] = website._woow_filter_results(detail, detail['results'])
        return super()._search_render_results(search_details, limit)
