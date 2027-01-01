# -*- coding: utf-8 -*-
"""18.0.1.4.0 升級：前綴整理、範圍變大的提醒、首頁規則先停用、可重跑"""

import importlib.util

from odoo.tests import tagged
from odoo.tools import file_path, mute_logger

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
        values = dict({'synced_page_id': None, 'synced_page_state': None}, **values)
        self.env.flush_all()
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
        same = self._dyn('/wa-b')
        bad = self._legacy(self._dyn('/wa-c'), path_prefix='/%s' % code)
        self._migrate()
        self.assertEqual((rule.path_prefix, rule.upgrade_notice, rule.active), ('/wa-page', 'starts', True))
        self.assertFalse(same.upgrade_notice)
        self.assertEqual((bad.path_prefix, bad.upgrade_notice), ('/%s' % code, 'review'))

    def test_newly_effective_homepage_rules_are_paused(self):
        home = self.env.ref('website.homepage_page')
        self.env['website.page'].search([
            ('url', '=', '/'), ('website_id', '=', self.website.id)]).write({'visibility': ''})
        if not self.Rule._get_served_page(self.website, '/').website_id:
            self._page('/', 'WAHOME', website=self.website, key=home.key)
        rule = self._legacy(self._static(home))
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
        self.website.homepage_url = '/wa-page'
        code = self.website.default_lang_id.url_code
        working = self._dyn('/wa-page')
        self._migrate()
        # 原本就有作用的規則不可停用（會把 /wa-page 打開）
        self.assertEqual((working.active, working.upgrade_notice), (True, 'homepage'))
        working.unlink()
        idle = self._legacy(self._dyn('/wa-a'), path_prefix='/%s/wa-page' % code)
        self._migrate()
        self.assertEqual((idle.active, idle.upgrade_notice), (False, 'paused'))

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
