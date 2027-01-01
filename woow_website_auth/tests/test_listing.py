# -*- coding: utf-8 -*-
"""搜尋、/pages、自動完成、sitemap 依規則過濾"""

import json

from odoo.tests import tagged

from .common import PageRuleCase


@tagged('post_install', '-at_install', 'woow_website_auth')
class TestListing(PageRuleCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.secret = cls._page('/wa-hidden-url', 'WAHIDDENWORD')

    def _autocomplete(self, term, search_type='pages', **options):
        res = self.url_open(
            '/website/snippet/autocomplete', headers={'Content-Type': 'application/json'},
            data=json.dumps({'jsonrpc': '2.0', 'method': 'call', 'params': {
                'search_type': search_type, 'term': term,
                'options': dict({'displayDescription': True}, **options)}}))
        return res.json()['result']

    def _make_rules(self):
        """動態、靜態各跑一次；靜態另把頁面的 visibility 清掉，確認看的是規則"""
        rule = self._dyn('/wa-hidden-url')
        yield 'dynamic'
        rule.active = False
        rule = self._static(self.secret)
        self.secret.visibility = ''
        yield 'static'
        rule.active = False

    def test_public_sees_the_page_without_rule(self):
        self.assertEqual(self._autocomplete('WAHIDDENWORD')['results_count'], 1)
        self.assertIn('/wa-hidden-url', self._get('/pages?search=WAHIDDEN').text)
        self.assertIn('/wa-hidden-url', self._get('/sitemap.xml').text)

    def test_hidden_from_visitors(self):
        for page_type in self._make_rules():
            with self.subTest(page_type=page_type):
                self.assertEqual(self._autocomplete('WAHIDDENWORD')['results_count'], 0)
                self.assertEqual(self._autocomplete('WAHIDDENWORD', 'all')['results_count'], 0)
                # 打錯字的建議字也不可洩漏
                self.assertNotIn('wahiddenword', str(self._autocomplete('WAHIDDENWERD')).lower())
                for url in ('/pages?search=WAHIDDEN', '/website/search?search=WAHIDDENWORD'):
                    self.assertNotIn('/wa-hidden-url', self._get(url).text)

    def test_sitemap_is_refreshed_when_rules_change(self):
        self.assertIn('/wa-hidden-url', self._get('/sitemap.xml').text)
        for page_type in self._make_rules():
            with self.subTest(page_type=page_type):
                self.assertNotIn('/wa-hidden-url', self._get('/sitemap.xml').text)
        self.assertIn('/wa-hidden-url', self._get('/sitemap.xml').text)

    def test_sitemap_skips_protected_controller(self):
        self.assertIn('/website/info', self._get('/sitemap.xml').text)
        self._dyn('/website/info')
        self.assertNotIn('/website/info', self._get('/sitemap.xml').text)

    def test_shared_page_does_not_show_up_instead(self):
        """專屬頁被排除時，不可改列出同網址的通用頁"""
        self._page('/wa-page', 'WASPECIFICWORD', website=self.website, key=self.generic.key)
        self._dyn('/wa-page')
        self.assertEqual(self._autocomplete('WAGENERIC')['results_count'], 0)
        self.assertEqual(self._autocomplete('WASPECIFICWORD')['results_count'], 0)

    def test_visible_to_allowed_users_and_designers(self):
        self._static(self.secret, auth_mode='group', group_id=self.silver.id)
        for login, count in [('wauth_pg_portal', 0), ('wauth_pg_silver', 1), ('wauth_pg_designer', 1)]:
            with self.subTest(login=login):
                self.authenticate(login, login)
                self.assertEqual(self._autocomplete('WAHIDDENWORD')['results_count'], count)
