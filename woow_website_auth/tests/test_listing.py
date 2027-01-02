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
                'options': dict(dict.fromkeys((
                    'displayDescription', 'displayDetail', 'displayExtraDetail', 'displayExtraLink', 'displayImage'), True), **options)}}))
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

    def _count_as(self, login, term='WAHIDDENWORD'):
        self.authenticate(login, login)
        return self._autocomplete(term)['results_count']

    def test_visible_to_allowed_users_and_designers(self):
        """頁面本身是公開的：清單只受規則影響，有權限的人一定看得到"""
        self._dyn('/wa-hidden-url', auth_mode='group', group_id=self.silver.id)
        for login, count in [('wauth_pg_portal', 0), ('wauth_pg_silver', 1), ('wauth_pg_designer', 1)]:
            with self.subTest(login=login):
                self.assertEqual(self._count_as(login), count)

    def test_static_rule_lists_the_page_like_odoo_does(self):
        """靜態規則會同步頁面的可見性：有權限的人看到的，和沒有規則、只設可見性時一樣

        Odoo 各版對「有設可見性的頁面」要不要列進搜尋並不一致，所以用同設定的對照頁比，
        規則不可以比 Odoo 多濾掉；沒權限的人一律看不到。例如新版核心的 view_rule_visibility_portal
        不讓 portal 使用者在搜尋看到限定群組的頁面，即使他在群組裡、直接開得了。
        """
        native = self._page('/wa-native-url', 'WANATIVEWORD')
        for mode, state in [
            ('group', {'visibility': 'restricted_group', 'groups_id': [(6, 0, self.silver.ids)]}),
            ('signed_in', {'visibility': 'connected', 'groups_id': [(5,)]}),
        ]:
            native.write(state)
            rule = self._static(self.secret, auth_mode=mode, group_id=mode == 'group' and self.silver.id)
            self.assertEqual(self.secret.visibility, native.visibility)
            with self.subTest(mode=mode):
                for login in ('wauth_pg_silver', 'wauth_pg_designer'):
                    self.assertEqual(self._count_as(login), self._count_as(login, 'WANATIVEWORD'), login)
                self.authenticate('wauth_pg_silver', 'wauth_pg_silver')
                self.assertIn('WAHIDDENWORD', self._get('/wa-hidden-url').text)
                if mode == 'group':
                    self.assertEqual(self._count_as('wauth_pg_portal'), 0)
                self.authenticate(None, None)
                self.assertEqual(self._autocomplete('WAHIDDENWORD')['results_count'], 0)
            rule.unlink()

    def test_hidden_when_any_static_rule_refuses(self):
        self._static(self.secret, sequence=1)
        self._static(self.secret, sequence=2, auth_mode='group', group_id=self.silver.id)
        self.secret.write({'visibility': '', 'groups_id': [(5,)]})
        self.assertEqual(self._count_as('wauth_pg_portal'), 0)
        self.assertNotIn('/wa-hidden-url', self._get('/pages?search=WAHIDDEN').text)
        self.assertNotIn('/wa-hidden-url', self._get('/sitemap.xml').text)
        self.assertEqual(self._count_as('wauth_pg_silver'), 1)

    def test_other_models_do_not_leak_count_or_suggestion(self):
        """文章等非頁面的結果：筆數、建議字都只算看得到的"""
        if 'blog.post' not in self.env:
            self.skipTest('website_blog is not installed')
        hidden, shown = self.env['blog.blog'].create([{'name': 'WA hidden'}, {'name': 'WA shown'}])
        self.env['blog.post'].create([
            {'name': 'Zyxsecretword %s' % i, 'blog_id': hidden.id, 'is_published': True} for i in range(7)])
        rule = self._dyn('/blog/%s' % self.env['ir.http']._slug(hidden))
        for search_type in ('all', 'blog_posts_only'):
            with self.subTest(search_type=search_type):
                self.assertEqual(self._autocomplete('Zyxsecretword', search_type)['results_count'], 0)
                self.assertNotIn('zyxsecretword', str(self._autocomplete('Zyxsecretwerd', search_type)).lower())
        # 前幾筆都看不到時，要往後補滿，筆數也要對
        self.env['blog.post'].create([
            {'name': 'Zyxsecretword x%s' % i, 'blog_id': shown.id, 'is_published': True} for i in range(6)])
        found = self._autocomplete('Zyxsecretword', 'blog_posts_only')
        self.assertEqual((found['results_count'], len(found['results'])), (6, 5))
        self.authenticate('wauth_pg_portal', 'wauth_pg_portal')
        self.assertEqual(self._autocomplete('Zyxsecretword', 'blog_posts_only')['results_count'], 13)
        self.authenticate(None, None)
        rule.active = False
        self.assertEqual(self._autocomplete('Zyxsecretword', 'blog_posts_only')['results_count'], 13)

    def test_protected_blog_name_is_hidden(self):
        """部落格沒有 website_url 欄位：名稱也不可以出現在沒權限的人的自動完成"""
        if 'blog.blog' not in self.env:
            self.skipTest('website_blog is not installed')
        hidden, _shown = self.env['blog.blog'].create([{'name': 'Qzxblogword Zqhidden'}, {'name': 'Qzxblogword Zqshown'}])
        slug = self.env['ir.http']._slug(hidden)
        self.assertEqual(self._autocomplete('Qzxblogword', 'blogs_only')['results_count'], 2)
        for prefix in ('/blog/%s' % slug, '/blog/%s' % hidden.id):
            rule = self._dyn(prefix)
            for search_type in ('blogs', 'blogs_only', 'all'):
                with self.subTest(prefix=prefix, search_type=search_type):
                    found = self._autocomplete('Qzxblogword', search_type)
                    self.assertEqual(found['results_count'], 1)
                    self.assertNotIn('zqhidden', str(found).lower())
                    self.assertIn('zqshown', str(found).lower())
                    # 沒有輸入搜尋字時也不列出名稱
                    self.assertNotIn('zqhidden', str(self._autocomplete('', search_type)).lower())
            self.authenticate('wauth_pg_portal', 'wauth_pg_portal')
            self.assertEqual(self._autocomplete('Qzxblogword', 'blogs_only')['results_count'], 2)
            self.authenticate(None, None)
            rule.active = False
