# -*- coding: utf-8 -*-
"""靜態規則的適用範圍與拒絕行為（HTTP）"""

from urllib.parse import parse_qs, quote, urlsplit

from odoo.tests import tagged

from .common import PageRuleCase


@tagged('post_install', '-at_install', 'woow_website_auth')
class TestPageRules(PageRuleCase):

    # ---- 拒絕行為 ----
    def test_static_redirect_login(self):
        self._static(self.generic)
        self.assertLogin(self._get('/wa-page'), '/wa-page')
        res = self._get('/wa-page?debug=1')
        self.assertEqual(res.status_code, 303)
        self.assertNotIn('Traceback', res.text)

    def test_static_redirect_custom(self):
        self._static(self.generic, deny_action='redirect_custom', redirect_url='/website/info')
        self.assertRedirect(self._get('/wa-page'), '/website/info')

    def test_static_redirect_custom_to_itself_returns_403(self):
        self._static(self.generic, deny_action='redirect_custom', redirect_url='/wa-page?x=1')
        self.assertEqual(self._get('/wa-page').status_code, 403)

    def test_static_redirect_to_homepage_serving_the_same_page_returns_403(self):
        self.website.homepage_url = '/wa-page'
        self._static(self.generic, deny_action='redirect_custom', redirect_url='/')
        self.assertEqual(self._get('/wa-page').status_code, 403)
        self.assertEqual(self._get('/').status_code, 403)

    def test_static_group(self):
        self._static(self.generic, auth_mode='group', group_id=self.silver.id)
        self.authenticate('wauth_pg_portal', 'wauth_pg_portal')
        self.assertRedirect(self._get('/wa-page'), '/website/access-denied')
        self.authenticate('wauth_pg_silver', 'wauth_pg_silver')
        self.assertIn('WAGENERIC', self._get('/wa-page').text)

    def test_render_403_shows_the_website_error_page(self):
        """動態、靜態、沒有頁面的路徑都回網站樣式的 403，不含頁面內容"""
        rules = [
            lambda: self._static(self.generic, deny_action='render_403'),
            lambda: self._dyn('/wa-page', deny_action='render_403'),
        ]
        for make in rules:
            rule = make()
            with self.subTest(page_type=rule.page_type):
                res = self._get('/wa-page')
                self.assertEqual(res.status_code, 403)
                self.assertIn('403: Forbidden', res.text)
                self.assertIn('id="wrapwrap"', res.text)
                self.assertNotIn('WAGENERIC', res.text)
            rule.active = False
        self._dyn('/website/info', deny_action='render_403')
        res = self._get('/website/info')
        self.assertEqual(res.status_code, 403)
        self.assertIn('403: Forbidden', res.text)

    # ---- 登入後返回 ----
    def test_login_returns_to_full_address(self):
        rule = self._dyn('/wa-page')
        for _ in range(2):
            self.assertLogin(self._get('/wa-page?a=1&b=%2F%2Fx'), '/wa-page?a=1&b=%2F%2Fx')
            rule.active = False
            rule = self._static(self.generic)

    def test_login_return_is_always_local(self):
        self._dyn('/wa-page')
        IrHttp = type(self.env['ir.http'])
        for path in ('//evil.test/wa-page', '/\\evil.test', '\\/evil.test', '///evil.test'):
            with self.subTest(path=path):
                url = IrHttp._woow_deny_url(
                    self.website, {'deny_action': 'redirect_login'}, self.website.user_id,
                    '/' + quote(path.lstrip('/\\')))
                back = parse_qs(urlsplit(url).query)['redirect'][0]
                self.assertTrue(back.startswith('/evil.test'))
        res = self._get('/wa-page?redirect=https://evil.test')
        self.assertLogin(res, '/wa-page?redirect=https://evil.test')

    def test_post_returns_to_path_only(self):
        self._dyn('/wa-page')
        res = self.url_open('/wa-page?a=1', data={'x': '1'}, allow_redirects=False)
        self.assertLogin(res, '/wa-page')

    def test_login_then_back_to_non_ascii_page(self):
        page = self._page('/wa-tmp', 'WACJK')
        self.env.cr.execute("UPDATE website_page SET url = '/關於' WHERE id = %s", (page.id,))
        self.env.invalidate_all()
        self._dyn('/關於')
        self.assertLogin(self._get('/關於?a=1'), quote('/關於') + '?a=1')

    # ---- 適用範圍 ----
    def test_rule_on_shared_page_covers_website_copy(self):
        self._page('/wa-page', 'WASPECIFIC', website=self.website, key=self.generic.key)
        self._static(self.generic)
        self.assertLogin(self._get('/wa-page'), '/wa-page')

    def test_rule_on_shared_homepage(self):
        self._static(self.env.ref('website.homepage_page'))
        self.assertLogin(self._get('/'), '/')
        # 不可把人鎖在登入與後台外面
        self.assertEqual(self._get('/web/login').status_code, 200)
        self.authenticate('admin', 'admin')
        self.assertEqual(self._get('/odoo').status_code, 200)

    def test_configured_homepage_follows_the_rule(self):
        self.website.homepage_url = '/wa-page'
        for make in (lambda: self._dyn('/wa-page'), lambda: self._static(self.generic)):
            rule = make()
            with self.subTest(page_type=rule.page_type):
                self.assertLogin(self._get('/'), '/wa-page')
            rule.active = False
        self.assertIn('WAGENERIC', self._get('/').text)

    def test_rule_survives_page_set_public_by_hand(self):
        self._static(self.generic)
        self.generic.visibility = ''
        self.assertLogin(self._get('/wa-page'), '/wa-page')

    def test_rule_follows_renamed_page(self):
        self._static(self.generic)
        self._get('/wa-page')
        self.generic.url = '/wa-renamed'
        self.assertLogin(self._get('/wa-renamed'), '/wa-renamed')

    def test_designer_can_open_static_page(self):
        self._static(self.generic, auth_mode='group', group_id=self.silver.id)
        self.authenticate('wauth_pg_designer', 'wauth_pg_designer')
        self.assertIn('WAGENERIC', self._get('/wa-page').text)

    def test_website_limited_rule(self):
        """填了網站只限該站：共用頁在其他網站照常公開"""
        other = self.env['website'].create({'name': 'WA2'})
        rule = self._static(self.generic, website_id=other.id)
        self.assertIn('WAGENERIC', self._get('/wa-page').text)
        self.assertFalse(self.generic.visibility)
        rule.website_id = self.website
        self.assertLogin(self._get('/wa-page'), '/wa-page')

    def test_page_of_one_website_does_not_affect_others(self):
        other = self.env['website'].create({'name': 'WA2'})
        theirs = self._page('/wa-page', 'WAOTHER', website=other, key=self.generic.key)
        self._static(theirs)
        self.assertIn('WAGENERIC', self._get('/wa-page').text)

    # ---- 群組 ----
    def test_group_without_external_id(self):
        group = self.env['res.groups'].create({'name': 'WA manual group'})
        self.silver_user.groups_id |= group
        modes = [{'auth_mode': 'group', 'group_id': group.id},
                 {'auth_mode': 'multi_group', 'group_ids': [(6, 0, group.ids)]}]
        for vals in modes:
            rule = self._dyn('/wa-page', **vals)
            with self.subTest(auth_mode=rule.auth_mode):
                self.authenticate('wauth_pg_silver', 'wauth_pg_silver')
                self.assertEqual(self._get('/wa-page').status_code, 200)
                self.authenticate('wauth_pg_portal', 'wauth_pg_portal')
                self.assertRedirect(self._get('/wa-page'), '/website/access-denied')
            rule.active = False

    def test_all_static_rules_of_a_page_must_pass(self):
        """同一頁多條規則：不論順序、限不限網站，全部通過才放行；其他網站只看自己的規則"""
        other = self.env['website'].create({'name': 'WA2', 'domain': 'http://wa2.example.com'})
        silver = {'auth_mode': 'group', 'group_id': self.silver.id}
        for limited in (False, True):
            for login_first in (True, False):
                with self.subTest(limited=limited, login_first=login_first):
                    rules = self._static(self.generic, sequence=1 if login_first else 10)
                    rules |= self._static(
                        self.generic, sequence=5, website_id=limited and self.website.id, **silver)
                    self.assertEqual(
                        self.generic.visibility, 'connected' if limited else 'restricted_group')
                    self.authenticate('wauth_pg_portal', 'wauth_pg_portal')
                    self.assertRedirect(self._get('/wa-page'), '/website/access-denied')
                    res = self._get('/wa-page', headers={'Host': 'wa2.example.com'})
                    self.assertEqual(res.status_code == 200, limited)
                    answer = self.env['woow.website.auth.test'].create({
                        'url': '/wa-page', 'website_id': self.website.id,
                        'visitor': 'user', 'user_id': self.portal.id})
                    answer.action_test()
                    self.assertEqual((answer.result, answer.rule_ids), ('denied', rules))
                    self.assertEqual(answer.denying_rule_id.auth_mode, 'group')
                    for rule in rules:
                        self.assertIn('meet all of them', rule.setting_hint)
                        self.assertEqual(rule.reminder, 'Several rules for this page')
                    self.authenticate('wauth_pg_silver', 'wauth_pg_silver')
                    self.assertIn('WAGENERIC', self._get('/wa-page').text)
                    self.authenticate(None, None)
                    self.assertLogin(self._get('/wa-page'), '/wa-page')
                    self.assertEqual(self._get('/wa-page', headers={'Host': 'wa2.example.com'}).status_code, 303)
                    rules.unlink()
                    self.assertFalse(self.generic.visibility)
        self.assertTrue(other)

    def test_debug_403_has_no_traceback(self):
        self._static(self.generic, deny_action='render_403')
        res = self._get('/wa-page?debug=1')
        self.assertEqual(res.status_code, 403)
        self.assertNotIn('Traceback', res.text)
