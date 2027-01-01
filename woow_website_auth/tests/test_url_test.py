# -*- coding: utf-8 -*-
"""「測試網址」：結果要和真正開網址一致；網站欄位的提示與檢查"""

import json
from urllib.parse import urlsplit

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

from .common import PageRuleCase


@tagged('post_install', '-at_install', 'woow_website_auth')
class TestUrlTest(PageRuleCase):

    def _test(self, url, user=None, website=None):
        record = self.env['woow.website.auth.test'].with_user(self.designer).create({
            'url': url, 'website_id': (website or self.website).id,
            'visitor': 'user' if user else 'public', 'user_id': user and user.id})
        record.action_test()
        return record.sudo()

    def test_same_answer_as_the_real_request(self):
        """每條規則、每種身分都真的開一次網址來對照"""
        rules = [
            lambda: self._dyn('/wa-page'),
            lambda: self._dyn('/wa-page', auth_mode='group', group_id=self.silver.id),
            lambda: self._dyn('/wa-page', deny_action='render_403'),
            lambda: self._dyn('/wa-page', deny_action='redirect_custom', redirect_url='/website/info'),
            lambda: self._static(self.generic),
            lambda: self._static(self.generic, auth_mode='group', group_id=self.silver.id),
            lambda: self._static(self.generic, deny_action='render_403'),
            lambda: self._static(self.generic, deny_action='redirect_custom', redirect_url='/wa-page'),
            lambda: self._dyn('/website/search/page'),  # 別名：/website/search 也適用
        ]
        users = [None, self.portal, self.silver_user, self.designer]
        for index, make in enumerate(rules):
            rule = make()
            for user in users:
                self.authenticate(user and user.login, user and user.login)
                for url in ('/wa-page', '/website/search', '/website/info'):
                    with self.subTest(rule=index, user=user and user.login, url=url):
                        answer = self._test(url, user)
                        real = self._get(url)
                        if answer.result == 'allow':
                            self.assertEqual(real.status_code, 200)
                            self.assertFalse(answer.denying_rule_id)
                        elif answer.result == 'forbidden':
                            self.assertEqual(real.status_code, 403)
                            self.assertEqual(answer.denying_rule_id, rule)
                        else:
                            self.assertRedirect(real, urlsplit(answer.redirect_url).path)
                            self.assertEqual(answer.denying_rule_id, rule)
            rule.active = False

    def test_page_visibility_is_part_of_the_answer(self):
        """頁面屬性的可見性（Odoo 原生）也算進去，逐一和真正的請求對照"""
        manual = self.env['res.groups'].create({'name': 'WA page group'})
        states = [{'visibility': ''}, {'visibility': 'connected'}, {'visibility': 'password'},
                  {'visibility': 'restricted_group', 'groups_id': [(6, 0, manual.ids)]},
                  {'visibility': 'restricted_group', 'groups_id': [(6, 0, self.silver.ids)]}]
        status = {'allow': 200, 'password': 403, 'forbidden': 403, 'login': 303, 'denied': 303}
        for with_rule in (False, True):
            for index, vals in enumerate(states):
                self.Rule.search([]).unlink()
                self.generic.write(vals)
                if with_rule:
                    self._static(self.generic)
                for user in (None, self.portal, self.silver_user, self.designer):
                    with self.subTest(rule=with_rule, state=index, user=user and user.login):
                        self.authenticate(user and user.login, user and user.login)
                        answer, real = self._test('/wa-page', user), self._get('/wa-page')
                        self.assertEqual(real.status_code, status[answer.result], answer.result)
                        self.assertEqual('visibility_password' in real.text, answer.result == 'password')

    def test_missing_and_redirected_pages(self):
        self.assertEqual(self._test('/wa-none').result, 'not_found')
        self.assertEqual(self._get('/wa-none').status_code, 404)
        answer = self._test('/WA-PAGE')
        self.assertEqual((answer.result, answer.redirect_url), ('redirect', '/wa-page'))
        self.assertRedirect(self._get('/WA-PAGE'), '/wa-page')
        self.generic.is_published = False
        self.assertEqual(self._test('/wa-page').result, 'not_found')
        self.assertEqual(self._test('/wa-page', self.designer).result, 'allow')

    # ---- 規則和頁面可見性衝突 ----
    def test_conflict_warning(self):
        rule = self._static(self.generic)
        self.assertFalse(rule.visibility_conflict)
        self.generic.visibility = ''
        rule.invalidate_recordset()
        self.assertIn('This rule decides', rule.visibility_warning)
        self.assertLogin(self._get('/wa-page'), '/wa-page')
        self.generic.visibility = 'password'
        rule.invalidate_recordset()
        self.assertIn('asked for the password', rule.visibility_warning)
        self.assertIn('Password', rule.visibility_conflict)
        self.generic.visibility = 'connected'
        rule.invalidate_recordset()
        self.assertFalse(rule.visibility_conflict)

    def test_conflict_warning_groups(self):
        gold = self.env.ref('woow_website_auth.group_member_gold')
        self.generic.write({'visibility': 'restricted_group', 'groups_id': [(6, 0, self.silver.ids)]})
        for vals, conflict in [
            ({}, True),
            ({'auth_mode': 'group', 'group_id': gold.id}, False),  # Gold 隱含 Silver
            ({'auth_mode': 'multi_group', 'group_ids': [(6, 0, [gold.id, self.env.ref('base.group_user').id])]}, True),
        ]:
            rule = self._dyn('/wa-page', **vals)
            with self.subTest(vals=vals):
                self.assertEqual(bool(rule.visibility_warning), conflict)
            rule.active = False
            self.assertFalse(rule.visibility_warning)

    def test_no_conflict_for_website_limited_rule_on_shared_page(self):
        rule = self._static(self.generic, website_id=self.website.id)
        rule.invalidate_recordset()
        self.assertFalse(self.generic.visibility)
        self.assertFalse(rule.visibility_conflict)
        self.assertLogin(self._get('/wa-page'), '/wa-page')

    def test_page_deleted_or_moved_is_hinted(self):
        page = self._page('/wa-gone', 'WAGONE')
        rule = self._static(page, website_id=self.website.id)
        self.assertFalse(rule.reminder or rule.setting_hint)
        own = self._page('/wa-moved', 'WAMOVED', website=self.website, key=page.key)
        rule.invalidate_recordset()
        self.assertIn('/wa-moved', rule.setting_hint)
        self.assertTrue(rule.reminder)
        cover = self._static(own)
        rule.invalidate_recordset()
        self.assertFalse(rule.reminder)
        cover.unlink()
        own.unlink()
        page.unlink()
        rule.invalidate_recordset()
        self.assertEqual(rule.reminder, 'Page deleted')
        self.assertIn('protects nothing', rule.setting_hint)

    def test_no_conflict_for_ordinary_use(self):
        """動態規則保護公開頁、另一條規則同步寫入的狀態，都不算衝突"""
        dynamic = self._dyn('/wa-page')
        self.assertFalse(dynamic.visibility_conflict)
        static = self._static(self.generic, auth_mode='group', group_id=self.silver.id)
        (dynamic | static).invalidate_recordset()
        self.assertFalse(dynamic.visibility_conflict or static.visibility_conflict)

    def test_configured_homepage(self):
        self.website.homepage_url = '/wa-page'
        rule = self._static(self.generic)
        answer = self._test('/')
        self.assertEqual((answer.result, answer.denying_rule_id), ('login', rule))
        self.assertIn('/wa-page', answer.reason)

    def test_full_address_and_language(self):
        self._dyn('/wa-page')
        code = self.website.default_lang_id.url_code
        for url in ('https://www.example.com/%s/wa-page?x=1#y' % code, '/wa%2Dpage/', 'wa-page'):
            with self.subTest(url=url):
                self.assertEqual(self._test(url).result, 'login')

    def test_never_checked_addresses(self):
        self.env['ir.attachment'].create({'name': 'wa.pdf', 'url': '/wa-page/wa.pdf', 'raw': b'x'})
        for url in ('/web/login', '/odoo', '/sitemap.xml', '/wa-page/wa.pdf'):
            with self.subTest(url=url):
                answer = self._test(url)
                self.assertTrue(answer.never_checked)
                self.assertTrue(answer.reason)
        self.assertFalse(self._test('/wa-page').never_checked)

    def test_files_and_attachments_are_never_protected(self):
        """就算在受保護的網址底下，附件與模組檔案也不經過規則：和真正的請求對照"""
        self._dyn('/wa-page')
        self._dyn('/web_editor')
        self.env['ir.attachment'].create({'name': 'wa.pdf', 'url': '/wa-page/wa.pdf', 'raw': b'x'})
        for url in ('/wa-page/wa.pdf', '/web_editor/static/src/js/editor/snippets.options.js'):
            with self.subTest(url=url):
                answer = self._test(url)
                self.assertEqual((answer.result, answer.never_checked), ('allow', True))
                self.assertFalse(answer.rule_ids or answer.denying_rule_id)
                self.assertEqual(self._get(url).status_code, 200)
        # 沒有內容的附件不會送出，規則照樣適用
        self.env['ir.attachment'].create({'name': 'wa.txt', 'url': '/wa-page/wa.txt', 'type': 'binary'})
        self.assertEqual(self._test('/wa-page/wa.txt').result, 'login')
        self.assertLogin(self._get('/wa-page/wa.txt'), '/wa-page/wa.txt')

    def test_address_that_always_needs_login(self):
        for rule in (None, self._dyn('/my', deny_action='redirect_custom', redirect_url='/website/info')):
            self.Rule.search([]).write({'active': False})
            if rule:
                rule.active = True
            with self.subTest(rule=bool(rule)):
                answer = self._test('/my')
                self.assertEqual(answer.result, 'login')
                self.assertFalse(answer.denying_rule_id)
                self.assertIn('always requires signing in', answer.reason)
                self.assertRedirect(self._get('/my'), '/web/login')
        self.assertEqual(self._test('/my', self.portal).result, 'allow')

    def test_custom_redirect_as_really_sent(self):
        rule = self._dyn('/wa-page', deny_action='redirect_custom', redirect_url='wa-next')
        self.assertEqual(rule.redirect_url, '/wa-next')
        for url in ('https://example.com/join', '//example.com/join', 'www.example.com', '/\\example.com'):
            with self.subTest(url=url), self.assertRaises(ValidationError):
                rule.redirect_url = url
        # 既有資料：沒有經過存檔檢查
        for stored, status, target in [
            ('wa-next', 303, '/wa-next'), ('https://example.com/join?x=1', 303, '/join?x=1'),
            ('wa-page', 403, False), ('https://example.com/wa-page', 403, False),
        ]:
            with self.subTest(stored=stored):
                self.env.flush_all()
                self.env.cr.execute('UPDATE woow_website_auth_rule SET redirect_url = %s WHERE id = %s', [
                    stored, rule.id])
                self.env.invalidate_all()
                self.env.registry.clear_cache()
                answer, real = self._test('/wa-page'), self._get('/wa-page')
                self.assertEqual(real.status_code, status)
                self.assertEqual(answer.redirect_url, target)
                if target:
                    location = urlsplit(real.headers['Location'])
                    self.assertEqual(location._replace(scheme='', netloc='').geturl(), target)

    def test_looking_at_another_website_keeps_its_routes(self):
        """後台查別的網站時，那個網站的 308／404 網址改寫不可失效"""
        other = self.env['website'].create({'name': 'WA2', 'domain': 'http://wa2.example.com'})
        self.env['website.rewrite'].create([
            {'name': 'wa 308', 'redirect_type': '308', 'url_from': '/website/info', 'url_to': '/wa-info',
             'website_id': other.id},
            {'name': 'wa 404', 'redirect_type': '404', 'url_from': '/website/search', 'website_id': other.id}])
        rule = self._dyn('/wa-info', website_id=other.id, active=False)

        def call(model, method, args):
            res = self.url_open('/web/dataset/call_kw', headers={'Content-Type': 'application/json'}, data=json.dumps({
                'jsonrpc': '2.0', 'method': 'call',
                'params': {'model': model, 'method': method, 'args': args, 'kwargs': {}}})).json()
            self.assertNotIn('error', res)
            return res['result']

        def look_hint():
            return call('woow.website.auth.rule', 'read', [rule.ids, ['setting_hint']])[0]['setting_hint']

        def look_test():
            ident = call('woow.website.auth.test', 'create', [{'url': '/wa-info', 'website_id': other.id}])
            call('woow.website.auth.test', 'action_test', [[ident]])
            return call('woow.website.auth.test', 'read', [[ident], ['result']])[0]['result']

        def look_without_request():
            self.env.invalidate_all()
            return bool(rule.setting_hint)

        # 沒有 request 時核心不套用改寫，所以找不到 /wa-info
        for look, expected in [(look_hint, False), (look_test, 'allow'), (look_without_request, True)]:
            with self.subTest(look=look.__name__):
                self.env.registry.clear_cache('routing')
                self.authenticate('wauth_pg_designer', 'wauth_pg_designer')
                answer = look()
                self.assertEqual(self._get('/website/info').status_code, 200)
                self.authenticate(None, None)
                host = {'Host': 'wa2.example.com'}
                res = self._get('/website/info', headers=host)
                self.assertEqual((res.status_code, urlsplit(res.headers.get('Location', '')).path), (308, '/wa-info'))
                self.assertEqual(self._get('/wa-info', headers=host).status_code, 200)
                self.assertEqual(self._get('/website/search', headers=host).status_code, 404)
                self.assertEqual(answer, expected)

    def test_notes(self):
        self._dyn('/WA-Page')
        self.assertIn('/WA-Page', self._test('/wa-page').reason)
        self.generic.visibility = 'password'
        self.assertIn('With Password', self._test('/wa-page').reason)

    def test_other_website(self):
        other = self.env['website'].create({'name': 'WA2'})
        self._dyn('/wa-page', website_id=other.id)
        self.assertEqual(self._test('/wa-page').result, 'allow')
        self.assertEqual(self._test('/wa-page', website=other).result, 'login')

    def test_changes_nothing(self):
        rule = self._static(self.generic)
        before = (rule.read(), self.generic.read(['visibility', 'write_date']))
        self._test('/wa-page')
        self.assertEqual((rule.read(), self.generic.read(['visibility', 'write_date'])), before)

    def test_only_rule_managers(self):
        for user in (self.portal, self.silver_user):
            with self.assertRaises(AccessError):
                self.env['woow.website.auth.test'].with_user(user).create({
                    'url': '/', 'website_id': self.website.id})

    def test_open_from_rule(self):
        rule = self._static(self.generic)
        context = rule.with_user(self.designer).action_open_test()['context']
        self.assertEqual(context, {'default_url': '/wa-page', 'default_website_id': self.website.id})

    # ---- 網站欄位 ----
    def test_empty_website_is_spelled_out(self):
        rule = self._dyn('/wa-page')
        self.assertEqual(rule.website_scope, 'All websites')
        self.env['website'].create({'name': 'WA2'})
        rule.invalidate_recordset()
        self.assertIn('all %s websites' % self.env['website'].search_count([]), rule.setting_hint)
        rule.website_id = self.website
        self.assertEqual(rule.website_scope, self.website.name)
        self.assertFalse(rule.setting_hint)

    def test_static_rule_website_must_match_page(self):
        other = self.env['website'].create({'name': 'WA2'})
        page = self._page('/wa-own', 'WAOWN', website=self.website)
        with self.assertRaises(ValidationError):
            self._static(page, website_id=other.id)
        rule = self._static(page)
        self.assertEqual(rule.website_scope, self.website.name)
        with self.assertRaises(ValidationError):
            rule.website_id = other
        rule.website_id = self.website

    def test_prefix_without_any_page_is_hinted(self):
        self.assertIn('No page or route', self._dyn('/wa-nothing', website_id=self.website.id).setting_hint)
        for prefix in ('/website', '/website/search/page', '/wa-page'):
            with self.subTest(prefix=prefix):
                self.assertFalse(self._dyn(prefix, website_id=self.website.id).setting_hint)
