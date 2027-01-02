# -*- coding: utf-8 -*-
"""18.0.1.4.0 升級：前綴整理、範圍變大的提醒、首頁規則先停用、可重跑"""

import importlib.util
from unittest.mock import patch

from lxml import etree

from odoo.tests import tagged
from odoo.tools import file_path, mute_logger
from odoo.tools.safe_eval import safe_eval

from .common import PageRuleCase


@tagged('post_install', '-at_install', 'woow_website_auth')
class TestMigration14(PageRuleCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Rule.search([]).unlink()
        cls.Rule.with_context(active_test=False).search([]).unlink()
        spec = importlib.util.spec_from_file_location(
            'woow_website_auth_post_1_4_0',
            file_path('woow_website_auth/migrations/18.0.1.4.0/post-migrate.py'))
        cls.script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.script)

    def _legacy(self, rule, **values):
        """還原成舊版留下的樣子"""
        values = dict({'synced_page_id': None, 'synced_page_state': None, 'upgrade_checked': None}, **values)
        self.env.flush_all()
        self.env.cr.execute('UPDATE website_page SET woow_synced_state = NULL')
        self.env.cr.execute('UPDATE woow_website_auth_rule SET %s WHERE id = %%s' % ', '.join(
            '%s = %%s' % name for name in values), [*values.values(), rule.id])
        self.env.invalidate_all()
        return rule

    def _migrate(self):
        self.env.flush_all()
        with mute_logger('woow_website_auth_post_1_4_0'):
            self.script.migrate(self.env.cr, '18.0.1.3.2')
        self.env.invalidate_all()

    def test_prefix_is_cleaned_and_reported(self):
        code = self.website.default_lang_id.url_code
        rule = self._legacy(self._dyn('/wa-a'), path_prefix='/%s/wa%%2Dpage' % code)
        same = self._legacy(self._dyn('/wa-b'))
        bad = self._legacy(self._dyn('/wa-c'), path_prefix='/%s' % code)
        self._migrate()
        self.assertEqual((rule.path_prefix, rule.upgrade_notice, rule.active), ('/wa-page', 'starts', True))
        self.assertFalse(same.upgrade_notice)
        self.assertEqual((bad.path_prefix, bad.upgrade_notice), ('/%s' % code, 'prefix'))
        self.assertIn('protects nothing', bad.upgrade_notice_text)
        root = self._legacy(self._dyn('/wa-d'), path_prefix='/')
        self._migrate()
        self.assertEqual(root.upgrade_notice, 'root')

    def test_newly_effective_homepage_rules_are_paused(self):
        home = self.env.ref('website.homepage_page')
        if not self.Rule._get_served_page(self.website, '/').website_id:
            self._page('/', 'WAHOME', website=self.website, key=home.key)
        rule = self._static(home)
        # 資料庫可能已有其他網站：建立規則時專屬首頁會一起受保護，改回公開，才是「以前完全沒有作用」
        self.env['website.page'].search([
            ('url', '=', '/'), ('website_id', '!=', False)]).write({'visibility': ''})
        self._legacy(rule)
        self._migrate()
        self.assertEqual((rule.active, rule.upgrade_notice), (False, 'paused'))
        self.assertEqual(self._get('/').status_code, 200)
        # 管理員確認後啟用；重跑升級不會再停用
        rule.active = True
        rule.action_dismiss_upgrade_notice()
        self._migrate()
        self.assertTrue(rule.active)
        self.assertFalse(rule.upgrade_notice)
        self.assertLogin(self._get('/'), '/')

    def test_configured_homepage(self):
        """原本有作用的規則：繼續保護頁面網址，首頁維持看得到，確認後才一起套用"""
        self.website.homepage_url = '/wa-page'
        code = self.website.default_lang_id.url_code
        working = self._legacy(self._dyn('/wa-page'))
        self._migrate()
        self.assertEqual((working.active, working.upgrade_notice), (True, 'homepage_open'))
        self.assertIn('still be seen on the homepage', working.reminder)
        self.assertIn('WAGENERIC', self._get('/').text)
        self.assertLogin(self._get('/wa-page'), '/wa-page')
        answer = self.env['woow.website.auth.test'].create({'url': '/', 'website_id': self.website.id})
        answer.action_test()
        self.assertEqual(answer.result, 'allow')
        self.assertIn('not applied to the homepage yet', answer.reason)
        # 改名存檔不算確認
        working.name = 'renamed'
        self.assertEqual(self._get('/').status_code, 200)
        working.action_dismiss_upgrade_notice()
        self.assertLogin(self._get('/'), '/wa-page')
        answer.action_test()
        self.assertEqual(answer.result, 'login')
        self._migrate()
        self.assertFalse(working.upgrade_notice)
        working.unlink()
        idle = self._legacy(self._dyn('/wa-a'), path_prefix='/%s/wa-page' % code)
        self._migrate()
        self.assertEqual((idle.active, idle.upgrade_notice), (False, 'paused'))

    def test_configured_homepage_switched(self):
        """KEEP_HOMEPAGE_OPEN = False：立刻套用到首頁，只提醒"""
        self.website.homepage_url = '/wa-page'
        rule = self._legacy(self._dyn('/wa-page'))
        with patch.object(self.script, 'KEEP_HOMEPAGE_OPEN', False):
            self._migrate()
        self.assertEqual((rule.active, rule.upgrade_notice), (True, 'homepage'))
        self.assertLogin(self._get('/'), '/wa-page')

    def test_homepage_served_by_a_controller_stays_protected(self):
        """首頁指到網站路由：舊版從 / 進來就擋得住，不可因為升級而打開"""
        self.website.homepage_url = '/website/info'
        rule = self._legacy(self._dyn('/website/info'))
        self._migrate()
        self.assertFalse(rule.upgrade_notice)
        self.assertEqual(self._get('/').status_code, 303)

    def test_static_rule_on_homepage_of_another_website(self):
        """共用頁受保護、某網站的專屬首頁是公開的：那個網站的首頁等確認才套用"""
        other = self.env['website'].create({'name': 'WA2', 'homepage_url': '/wa-x'})
        self.website.homepage_url = '/wa-page'
        rule = self._legacy(self._static(self.generic))
        own = self._page('/wa-page', 'WASPECIFIC', website=self.website, key=self.generic.key)
        self._migrate()
        self.assertEqual((rule.upgrade_notice, rule.homepage_pending_ids), ('homepage_open', self.website))
        self.assertIn('WASPECIFIC', self._get('/').text)
        self.assertLogin(self._get('/wa-page'), '/wa-page')
        self.assertFalse(own.visibility)
        self.assertEqual(self.generic.visibility, 'connected')
        self.assertTrue(self.Rule._get_active_rules(other.id)[0]['page_url'])
        rule.action_dismiss_upgrade_notice()
        self.assertEqual(self._get('/').status_code, 303)

    def test_handmade_groups_and_external_urls_are_reported(self):
        group = self.env['res.groups'].create({'name': 'WA handmade'})
        manual = self._legacy(self._dyn('/wa-a', auth_mode='group', group_id=group.id))
        builtin = self._legacy(self._dyn('/wa-b', auth_mode='group', group_id=self.silver.id))
        custom = self._dyn('/wa-c', deny_action='redirect_custom', redirect_url='/x')
        self._legacy(custom, redirect_url='https://example.com/join')
        relative = self._dyn('/wa-d', deny_action='redirect_custom', redirect_url='/x')
        self._legacy(relative, redirect_url='wa-page')
        self._migrate()
        self.assertEqual(manual.upgrade_notice, 'groups')
        self.assertFalse(builtin.upgrade_notice)
        self.assertEqual((custom.upgrade_notice, custom.redirect_url), ('redirect', 'https://example.com/join'))
        custom.name = 'still editable'
        self.assertEqual((relative.upgrade_notice, relative.redirect_url), (False, '/wa-page'))

    def test_several_reminders_and_default_list(self):
        group = self.env['res.groups'].create({'name': 'WA handmade'})
        code = self.website.default_lang_id.url_code
        rule = self._legacy(self._dyn('/wa-a', auth_mode='group', group_id=group.id),
                            path_prefix='/%s/wa-x' % code)
        self._migrate()
        self.assertEqual(rule.upgrade_notice, 'starts,groups')
        self.assertEqual(len(rule.upgrade_notice_text.split('\n')), 2)
        # 預設列表看得到被升級停用的規則
        self._legacy(rule, active=False, upgrade_notice='paused')
        action = self.env.ref('woow_website_auth.woow_website_auth_rule_action')
        context = safe_eval(action.context)
        view = etree.fromstring(self.env.ref('woow_website_auth.woow_website_auth_rule_view_search').arch)
        domain = safe_eval(view.find(".//filter[@name='current']").get('domain'))
        self.assertTrue(context['search_default_current'])
        listed = self.Rule.with_context(**context).search(domain)
        self.assertIn(rule, listed)
        self.assertIn('Archived by the upgrade', rule.reminder)

    def test_static_rules(self):
        plain = self._page('/wa-plain', 'WAPLAIN')
        quiet = self._legacy(self._static(plain))
        copied = self._page('/wa-page', 'WASPECIFIC', website=self.website, key=self.generic.key)
        wider = self._legacy(self._static(self.generic))
        self._migrate()
        self.assertFalse(quiet.upgrade_notice)
        self.assertEqual(wider.upgrade_notice, 'starts')
        self.assertFalse(copied.visibility)
        # 補記的同步紀錄讓舊規則改綁時能還原頁面
        quiet.website_page_id = self.generic
        self.assertFalse(plain.visibility)

    def test_website_limited_rule_on_shared_page(self):
        """舊版把共用頁在所有網站都鎖住：升級不主動打開，重新存檔才改成只限該站"""
        self.env['website'].create({'name': 'WA2'})
        rule = self._static(self.generic)
        self._legacy(rule, website_id=self.website.id)
        self._migrate()
        self.assertEqual(rule.upgrade_notice, 'other_sites')
        self.assertEqual(self.generic.visibility, 'connected')
        rule.write({'name': 'saved again'})
        self.assertFalse(self.generic.visibility)
        self.assertLogin(self._get('/wa-page'), '/wa-page')

    def test_protected_website_copy_is_kept_and_reported(self):
        """升級前就有保護的專屬頁分不出是誰設的：升級後停用、刪除規則都不可打開，並提醒管理員"""
        group = {'visibility': 'restricted_group', 'groups_id': [(6, 0, self.silver.ids)]}
        for change in ('archive', 'group', 'delete'):
            with self.subTest(change=change):
                copy = self._page('/wa-page', 'WASPECIFIC', website=self.website, key=self.generic.key, **group)
                rule = self._legacy(self._static(self.generic, auth_mode='group', group_id=self.silver.id))
                self._migrate()
                self.assertEqual((rule.active, rule.upgrade_notice), (True, 'copies'))
                self.assertIn('own version', rule.upgrade_notice_text)
                self.assertEqual(rule.synced_page_id, self.generic)
                if change == 'group':
                    rule.auth_mode = 'signed_in'
                    self.assertEqual(self.generic.visibility, 'connected')
                rule.active = False
                if change == 'delete':
                    rule.unlink()
                self.env.invalidate_all()
                self.assertFalse(self.generic.visibility)
                self.assertEqual((copy.visibility, copy.groups_id), ('restricted_group', self.silver))
                self.authenticate(None, None)
                res = self._get('/wa-page')
                self.assertNotEqual(res.status_code, 200)
                self.assertNotIn('WASPECIFIC', res.text)
                copy.unlink()

    def test_rerun_changes_nothing(self):
        code = self.website.default_lang_id.url_code
        self._legacy(self._dyn('/wa-a'), path_prefix='/%s/wa-page' % code)
        self._legacy(self._static(self.generic))
        self._migrate()
        fields = ['active', 'path_prefix', 'upgrade_notice', 'synced_page_id', 'synced_page_state']
        rules = self.Rule.with_context(active_test=False).search([])
        before = rules.read(fields)
        self._migrate()
        self.assertEqual(rules.read(fields), before)

    def test_several_rules_do_not_loosen_the_page(self):
        """舊版最後儲存的規則決定頁面保護：升級後不可改寫成比較寬的，其他網站也一樣"""
        other = self.env['website'].create({'name': 'WA2', 'domain': 'http://wa2.example.com'})
        for limited in (False, True):
            with self.subTest(limited=limited):
                login = self._static(self.generic, sequence=1)
                silver = self._static(self.generic, sequence=10, website_id=limited and self.website.id,
                                      auth_mode='group', group_id=self.silver.id)
                self.generic.write({'visibility': 'restricted_group', 'groups_id': [(6, 0, self.silver.ids)]})
                self._legacy(login)
                self._legacy(silver)
                self._migrate()
                self._migrate()
                self.assertEqual(self.generic.groups_id, self.silver)
                self.assertEqual(login.upgrade_notice, 'several')
                self.assertEqual(silver.upgrade_notice, 'other_sites,several' if limited else 'several')
                login.name = 'touch'  # 儲存另一條規則也不可放寬
                self.assertEqual(self.generic.visibility, 'restricted_group')
                self.authenticate('wauth_pg_portal', 'wauth_pg_portal')
                self.assertRedirect(self._get('/wa-page'), '/website/access-denied')
                res = self._get('/wa-page', headers={'Host': 'wa2.example.com'})
                self.assertNotIn('WAGENERIC', res.text)
                if limited:
                    # 提醒寫明的做法：重新儲存限定網站的規則，其他網站才改用自己的規則
                    silver.name = 'touch'
                    self.assertEqual(self.generic.visibility, 'connected')
                    self.assertRedirect(self._get('/wa-page'), '/website/access-denied')
                (login | silver).unlink()
        self.assertTrue(other)

    def _upgrade_overlap(self, old, new, prefix, **values):
        """old 原本就有效；new 的前綴整理成 prefix 之後才會生效"""
        rule = self._legacy(new, path_prefix=prefix, **values)
        self._legacy(old)
        self._migrate()
        self.assertTrue(old.active)
        self.assertFalse(old.upgrade_notice)
        return rule

    def test_newly_effective_rule_does_not_replace_another(self):
        """最長前綴優先：以前沒作用的規則，升級後不可取代原本比較嚴的規則"""
        code = self.website.default_lang_id.url_code
        silver = {'auth_mode': 'group', 'group_id': self.silver.id}
        self._page('/wa-page/vip-room', 'WAVIP')
        for limited_old in (False, True):
            for prefix, url in [('/%s/wa-page' % code, '/wa-page'), ('/wa-page/vip%2Droom', '/wa-page/vip-room')]:
                with self.subTest(prefix=prefix, limited_old=limited_old):
                    old = self._dyn('/wa-page', website_id=limited_old and self.website.id, **silver)
                    new = self._upgrade_overlap(old, self._dyn('/wa-a', sequence=1), prefix)
                    self.assertEqual((new.active, new.path_prefix, new.upgrade_notice), (False, url, 'replaces'))
                    self.assertIn('instead of another rule', new.upgrade_notice_text)
                    self.assertIn('Archived by the upgrade', new.reminder)
                    self.authenticate('wauth_pg_portal', 'wauth_pg_portal')
                    self.assertRedirect(self._get(url), '/website/access-denied')
                    (old | new).unlink()

    def test_newly_effective_rule_that_is_not_looser_starts(self):
        code = self.website.default_lang_id.url_code
        gold = self.env.ref('woow_website_auth.group_member_gold')
        silver = {'auth_mode': 'group', 'group_id': self.silver.id}
        for old, new, prefix in [
            (self._dyn('/wa-page'), self._dyn('/wa-a', **silver), '/%s/wa-page' % code),
            (self._dyn('/wa-page', **silver), self._dyn('/wa-a', auth_mode='group', group_id=gold.id),
             '/%s/wa-page' % code),
            (self._dyn('/wa-page/x', **silver), self._dyn('/wa-a'), '/%s/wa-page' % code),
            (self._dyn('/wa-other', **silver), self._dyn('/wa-a'), '/%s/wa-page' % code),
        ]:
            self.Rule.search([('id', 'not in', (old | new).ids)]).active = False
            (old | new).active = True
            with self.subTest(old=old.path_prefix, new=new.auth_mode):
                rule = self._upgrade_overlap(old, new, prefix)
                self.assertEqual((rule.active, rule.upgrade_notice), (True, 'starts'))
                self.assertLogin(self._get('/wa-page'), '/wa-page')
            (old | new).unlink()

    def test_newly_effective_rules_among_themselves(self):
        """幾條都是現在才生效：停用一條之後，其他條要重新比對"""
        code = self.website.default_lang_id.url_code
        old = self._dyn('/wa-a', auth_mode='group', group_id=self.silver.id)
        deep = self._legacy(self._dyn('/wa-x1', sequence=1), path_prefix='/%s/wa-a/b/c' % code)
        mid = self._legacy(self._dyn('/wa-x2', sequence=2), path_prefix='/%s/wa-a/b' % code)
        alone = self._legacy(self._dyn('/wa-x3', sequence=1), path_prefix='/%s/wa-z' % code)
        strict = self._legacy(self._dyn('/wa-x4', sequence=9, auth_mode='group', group_id=self.silver.id),
                              path_prefix='/%s/wa-z' % code)
        self._legacy(old)
        self._migrate()
        self.assertEqual((old | deep | mid | alone | strict).mapped('active'), [True, False, False, False, True])

    def test_language_prefix_of_another_website_is_kept(self):
        """前綴在某個網站是語言、在另一個網站是真的網址：不改寫，原本的保護要留著"""
        french = self.env['res.lang']._activate_lang('fr_FR')
        other = self.env['website'].create({'name': 'WA2'})
        other.language_ids |= french
        prefix = '/%s/members' % french.url_code
        self.assertNotIn(french, self.website.language_ids)
        self._page(prefix, 'WAMEMBERS', website=self.website)
        rule = self._legacy(self._dyn('/wa-a'), path_prefix=prefix)
        limited = self._legacy(self._dyn('/wa-b', website_id=other.id), path_prefix='/%s/wa-b' % french.url_code)
        self._migrate()
        self.assertEqual((rule.active, rule.path_prefix, rule.upgrade_notice), (True, prefix, 'language'))
        self.assertLogin(self._get(prefix), prefix)
        self.assertEqual((limited.path_prefix, limited.upgrade_notice), ('/wa-b', 'starts'))

    def test_reordering_does_not_open_other_websites(self):
        """只拖曳排序、或只確認首頁，不算重新儲存"""
        self.env['website'].create({'name': 'WA2'})
        rule = self._static(self.generic)
        self._legacy(rule, website_id=self.website.id)
        self._migrate()
        self.assertEqual(rule.upgrade_notice, 'other_sites')
        rule.sequence = 99
        self.assertEqual(self.generic.visibility, 'connected')
        rule.homepage_pending_ids = self.website
        self.assertEqual(self.generic.visibility, 'connected')
        rule.action_dismiss_upgrade_notice()
        self.assertEqual(self.generic.visibility, 'connected')
        rule.name = 'saved again'
        self.assertFalse(self.generic.visibility)

    def test_newly_effective_rules_with_the_same_prefix(self):
        """兩條都整理成同一個前綴：各自都要和原本有效的規則比，不可只比到對方"""
        code = self.website.default_lang_id.url_code
        self._page('/wa-page/vip', 'WAVIP')
        for prefixes, url, old_first in [
            (('/%s/wa-page/vip' % code, '/wa-page/vi%70'), '/wa-page/vip', True),
            (('/%s/wa-page' % code, '/wa%2Dpage'), '/wa-page', False),
        ]:
            with self.subTest(url=url):
                rules = self.Rule.browse()
                for prefix in ('/wa-page', *prefixes) if old_first else (*prefixes, '/wa-page'):
                    group = self.silver if prefix == '/wa-page' else self.Rule.group_id
                    rule = self._dyn('/wa-tmp', auth_mode='group' if group else 'signed_in', group_id=group.id)
                    rules |= self._legacy(rule, path_prefix=prefix)
                self._migrate()
                old = rules.filtered('group_id')
                self.assertEqual((old.active, old.upgrade_notice), (True, False))
                self.assertEqual((rules - old).mapped('upgrade_notice'), ['replaces', 'replaces'])
                self.assertFalse(any((rules - old).mapped('active')))
                self.authenticate('wauth_pg_portal', 'wauth_pg_portal')
                self.assertRedirect(self._get(url), '/website/access-denied')
                rules.unlink()
