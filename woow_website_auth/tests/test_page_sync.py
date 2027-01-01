# -*- coding: utf-8 -*-
"""規則與頁面 visibility 的同步：改綁、改類型、停用、手動設定、移除模組"""

from odoo.tests import tagged

from odoo.addons.woow_website_auth import uninstall_hook

from .common import PageRuleCase


@tagged('post_install', '-at_install', 'woow_website_auth')
class TestPageSync(PageRuleCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.other = cls._page('/wa-other', 'WAOTHER')

    def test_rebinding_releases_old_page(self):
        rule = self._static(self.generic)
        self.assertEqual(self.generic.visibility, 'connected')
        rule.website_page_id = self.other
        self.assertFalse(self.generic.visibility)
        self.assertEqual(self.other.visibility, 'connected')

    def test_switching_to_dynamic_releases_page(self):
        rule = self._static(self.generic, auth_mode='group', group_id=self.silver.id)
        self.assertEqual(self.generic.visibility, 'restricted_group')
        rule.write({'page_type': 'dynamic', 'path_prefix': '/wa-x', 'website_page_id': False})
        self.assertFalse(self.generic.visibility)
        self.assertFalse(self.generic.groups_id)

    def test_manual_protection_is_kept(self):
        """規則建立之前、或之後，別人在頁面手動設定的保護都不可被解開"""
        self.generic.visibility = 'connected'
        rule = self._static(self.generic)
        rule.website_page_id = self.other
        self.assertEqual(self.generic.visibility, 'connected')
        self.other.write({'visibility': 'restricted_group', 'groups_id': [(6, 0, self.silver.ids)]})
        rule.unlink()
        self.assertEqual(self.other.visibility, 'restricted_group')
        self.assertEqual(self.other.groups_id, self.silver)

    def test_remaining_rule_takes_over(self):
        first = self._static(self.generic, auth_mode='group', group_id=self.silver.id, sequence=1)
        self._static(self.generic, sequence=2)
        self.assertEqual(self.generic.visibility, 'restricted_group')
        first.unlink()
        self.assertEqual(self.generic.visibility, 'connected')

    def test_deactivate_and_reactivate(self):
        rule = self._static(self.generic)
        rule.active = False
        self.assertFalse(self.generic.visibility)
        rule.active = True
        self.assertEqual(self.generic.visibility, 'connected')

    def test_sync_in_website_context_does_not_copy_the_page(self):
        rule = self._static(self.other)
        rule.with_context(website_id=self.website.id).website_page_id = self.generic
        self.assertEqual(self.generic.visibility, 'connected')
        self.assertEqual(self.env['website.page'].search_count([('url', '=', '/wa-page')]), 1)

    def test_page_menu_shows_website(self):
        specific = self._page('/wa-page', 'WASPECIFIC', website=self.website, key=self.generic.key)
        names = (self.generic | specific).with_context(woow_show_website=True).mapped('display_name')
        self.assertIn('/wa-page', names[0])
        self.assertIn('[%s]' % self.website.name, names[1])
        self.assertNotEqual(names[0].split('[')[1], names[1].split('[')[1])

    def test_uninstall_hands_over_to_pages(self):
        """移除模組後，靜態規則保護的頁面仍受保護，且不牽連其他網站"""
        other_site = self.env['website'].create({'name': 'WA2'})
        specific = self._page('/wa-page', 'WASPECIFIC', website=self.website, key=self.generic.key)
        self._static(self.generic)
        self._static(self.other, website_id=other_site.id)
        uninstall_hook(self.env)
        self.assertEqual(specific.visibility, 'connected')
        self.assertFalse(self.other.visibility)
        served = self.Rule._get_served_page(other_site, '/wa-other')
        self.assertEqual((served.website_id, served.visibility), (other_site, 'connected'))

    def test_several_rules_never_loosen_the_page(self):
        """每次同步都寫最嚴的；互不包含的群組維持原本的"""
        gold = self.env.ref('woow_website_auth.group_member_gold')
        manual = self.env['res.groups'].create({'name': 'WA manual'})
        login = self._static(self.generic, sequence=1)
        silver = self._static(self.generic, sequence=2, auth_mode='group', group_id=self.silver.id)
        self.assertEqual(self.generic.groups_id, self.silver)
        login.name = 'touch'
        self.assertEqual(self.generic.groups_id, self.silver)
        best = self._static(self.generic, sequence=3, auth_mode='group', group_id=gold.id)
        self.assertEqual(self.generic.groups_id, gold)
        self._static(self.generic, sequence=0, auth_mode='group', group_id=manual.id).active = False
        self.assertEqual(self.generic.groups_id, gold)
        best.active = False
        self.assertEqual(self.generic.groups_id, self.silver)
        silver.auth_mode = 'signed_in'
        self.assertEqual(self.generic.visibility, 'connected')

    def test_uninstall_keeps_the_strictest_rule(self):
        self._static(self.generic, sequence=1)
        self._static(self.generic, sequence=2, website_id=self.website.id,
                     auth_mode='group', group_id=self.silver.id)
        other_site = self.env['website'].create({'name': 'WA2'})
        uninstall_hook(self.env)
        served = self.Rule._get_served_page(self.website, '/wa-page')
        self.assertEqual((served.website_id, served.groups_id), (self.website, self.silver))
        served = self.Rule._get_served_page(other_site, '/wa-page')
        self.assertEqual((served.website_id.id, served.visibility), (False, 'connected'))
