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
        independent = self._static(self.generic, sequence=9, auth_mode='group', group_id=manual.id)
        self.assertIn('independent', independent.setting_hint)
        self.assertNotIn('independent', login.setting_hint)
        independent.unlink()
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

    def _edit_on(self, website):
        """在某個網站用編輯器改共用頁：Odoo 另建該網站的專屬頁"""
        view = self.generic.view_id
        view.with_context(website_id=website.id).write({
            'arch': '<t t-name="%s"><t t-call="website.layout"><div id="wrap">WACOPY</div></t></t>' % view.key})
        copy = self.Rule._get_served_page(website, '/wa-page')
        self.assertEqual(copy.website_id, website)
        return copy

    def _forget(self, page):
        """升級前就有的頁面：沒有同步紀錄"""
        self.env.flush_all()
        self.env.cr.execute('UPDATE website_page SET woow_synced_state = NULL WHERE id = %s', [page.id])
        self.env.invalidate_all()

    def test_website_copy_follows_the_rule(self):
        other = self.env['website'].create({'name': 'WA2', 'domain': 'http://wa2.example.com'})
        for legacy in (False, True):
            with self.subTest(legacy=legacy):  # legacy：共用頁是升級前由規則保護的，之後才另建專屬頁
                rule = self._static(self.generic, auth_mode='group', group_id=self.silver.id)
                if legacy:
                    self._forget(self.generic)
                copy = self._edit_on(self.website)
                self.assertEqual(copy.groups_id, self.silver)
                self.authenticate('wauth_pg_portal', 'wauth_pg_portal')
                self.assertRedirect(self._get('/wa-page'), '/website/access-denied')
                rule.auth_mode = 'signed_in'
                self.assertEqual((copy.visibility, self.generic.visibility), ('connected', 'connected'))
                self.assertFalse(copy.groups_id)
                self.assertIn('WACOPY', self._get('/wa-page').text)
                self.assertIn('WAGENERIC', self._get('/wa-page', headers={'Host': 'wa2.example.com'}).text)
                rule.active = False
                self.authenticate(None, None)
                self.assertFalse(copy.visibility or self.generic.visibility)
                self.assertIn('WACOPY', self._get('/wa-page').text)
                rule.write({'active': True, 'auth_mode': 'group', 'group_id': self.silver.id})
                self.assertEqual(self.generic.groups_id, self.silver)
                self.assertEqual(copy.groups_id, self.silver)
                self.assertFalse(rule.visibility_conflict)
                self.assertLogin(self._get('/wa-page'), '/wa-page')
                rule.unlink()
                copy.unlink()
        self.assertEqual(self.Rule._get_served_page(other, '/wa-page'), self.generic)

    def test_website_copy_follows_rebinding_and_deletion(self):
        rule = self._static(self.generic)
        copy = self._edit_on(self.website)
        rule.website_page_id = self.other
        self.assertFalse(copy.visibility)
        rule.website_page_id = self.generic
        copy.unlink()
        copy = self._edit_on(self.website)
        self.assertEqual(copy.visibility, 'connected')
        rule.unlink()
        self.assertFalse(copy.visibility)

    def test_website_copy_changed_by_hand_is_kept(self):
        rule = self._static(self.generic, auth_mode='group', group_id=self.silver.id)
        copy = self._edit_on(self.website)
        copy.write({'visibility': 'password', 'visibility_password_display': 'secret'})
        rule.auth_mode = 'signed_in'
        self.assertEqual(copy.visibility, 'password')
        # 之後設回和規則相同的保護，仍然是手動設定的
        copy.visibility = 'connected'
        rule.active = False
        self.assertEqual(copy.visibility, 'connected')
        self.assertFalse(self.generic.visibility)
        # 手動改成公開的專屬頁由閘門負責，並提示以規則為準
        copy.visibility = ''
        rule.active = True
        self.assertFalse(copy.visibility)
        self.assertTrue(rule.visibility_conflict)
        self.assertLogin(self._get('/wa-page'), '/wa-page')

    def test_renamed_website_copy_follows_the_rule(self):
        other = self.env['website'].create({'name': 'WA2'})
        unrelated = self._page('/wa-page', 'WAUNRELATED', website=other, visibility='connected')
        rule = self._static(self.generic, auth_mode='group', group_id=self.silver.id)
        copy = self._edit_on(self.website)
        copy.name = 'renamed'
        self.assertNotEqual(copy.key, self.generic.key)
        rule.auth_mode = 'signed_in'
        self.assertEqual(copy.visibility, 'connected')
        rule.active = False
        self.assertFalse(copy.visibility)
        rule.active = True
        self.assertEqual(copy.visibility, 'connected')
        self.assertFalse(rule.visibility_conflict)
        rule.unlink()
        self.assertFalse(copy.visibility)
        self.assertEqual(unrelated.visibility, 'connected')

    def test_website_copy_is_not_looser_than_remaining_rules(self):
        """一個網站另有較嚴的規則：共用頁放寬時，該網站的專屬頁維持；那條規則停用後才跟著走"""
        other = self.env['website'].create({'name': 'WA2'})
        rule = self._static(self.generic, auth_mode='group', group_id=self.silver.id)
        copies = self._edit_on(self.website), self._edit_on(other)
        limited = self._static(self.generic, website_id=self.website.id, auth_mode='group', group_id=self.silver.id)
        rule.auth_mode = 'signed_in'
        self.assertEqual([page.visibility for page in copies], ['restricted_group', 'connected'])
        self.assertEqual(self.generic.visibility, 'connected')
        uninstalled = self.env['website.page'].browse([page.id for page in copies])
        uninstall_hook(self.env)
        self.assertEqual(uninstalled.mapped('visibility'), ['restricted_group', 'connected'])
        limited.active = False
        self.assertEqual([page.visibility for page in copies], ['connected', 'connected'])
        rule.active = False
        self.assertFalse(any(page.visibility for page in copies))

    def _silver(self):
        return {'visibility': 'restricted_group', 'groups_id': [(6, 0, self.silver.ids)]}

    def _assert_kept(self, page, marker='WA'):
        """專屬頁維持手動設的 Silver，真的用訪客去讀也讀不到"""
        self.env.invalidate_all()
        self.assertEqual((page.visibility, page.groups_id), ('restricted_group', self.silver))
        self.authenticate(None, None)
        res = self._get('/wa-page')
        self.assertNotEqual(res.status_code, 200)
        self.assertNotIn(marker, res.text)

    def _change_rule(self, change):
        """在共用頁建一條和專屬頁要求相同的規則，再用各種方式讓它不再需要這個保護"""
        rule = self._static(self.generic, auth_mode='group', group_id=self.silver.id)
        if change == 'archive':
            rule.active = False
        elif change == 'delete':
            rule.unlink()
        elif change == 'group':
            rule.group_id = self.env['res.groups'].create({'name': 'WA other group'})
            rule.active = False
        elif change == 'login':
            rule.auth_mode = 'signed_in'
            rule.active = False
        elif change == 'rebind':
            rule.website_page_id = self.other
        elif change == 'dynamic':
            rule.write({'page_type': 'dynamic', 'path_prefix': '/wa-x', 'website_page_id': False})
        elif change == 'website':
            rule.website_id = self.env['website'].create({'name': 'WA3'})
        elif change == 'reorder':
            rule.sequence = 99
            rule.homepage_pending_ids = self.website
            rule.action_dismiss_upgrade_notice()
            rule.active = False
        self.assertFalse(self.generic.visibility)

    _CHANGES = ('archive', 'delete', 'group', 'login', 'rebind', 'dynamic', 'website', 'reorder')

    def test_copy_without_record_is_kept(self):
        """升級前手動保護的專屬頁沒有紀錄：狀態剛好和規則相同，也不可以當成規則寫的"""
        copy = self._edit_on(self.website)
        for change in self._CHANGES:
            with self.subTest(change=change):
                copy.write(self._silver())
                self._forget(copy)
                self._change_rule(change)
                self._assert_kept(copy, 'WACOPY')

    def test_copy_protected_in_page_properties_is_kept(self):
        """新裝也一樣：在某個網站設定共用頁的可見性時，Odoo 才另建那個網站的專屬頁"""
        def dialog(page):
            self.env['website.page.properties'].with_user(self.designer).with_context(
                website_id=self.website.id).create({
                'target_model_id': page.id, 'website_id': self.website.id}).write(self._silver())
        ways = {
            'page': lambda page: page.write(self._silver()),
            'view': lambda page: page.view_id.write(self._silver()),
            'dialog': dialog,
        }
        for ruled_before in (False, True):
            for way, protect in ways.items():
                for change in ('archive', 'delete', 'group'):
                    with self.subTest(way=way, change=change, ruled_before=ruled_before):
                        if ruled_before:  # 共用頁以前有過規則，留有「公開」的紀錄
                            self._static(self.generic).unlink()
                        else:
                            self._forget(self.generic)
                        website_page = self.generic.with_context(website_id=self.website.id)
                        if way == 'dialog':
                            website_page = website_page.with_user(self.designer)
                        protect(website_page)
                        copy = self.Rule._get_served_page(self.website, '/wa-page')
                        self.assertEqual(copy.website_id, self.website)
                        self._change_rule(change)
                        self._assert_kept(copy, 'WAGENERIC')
                        copy.unlink()

    def test_copy_of_hand_protected_page_is_kept(self):
        """來源是手動保護的：另建的專屬頁也算手動"""
        self.generic.write(self._silver())
        self._forget(self.generic)
        copy = self._edit_on(self.website)
        self.assertEqual(copy.woow_synced_state, 'manual')
        self.generic.write({'visibility': ''})
        self._change_rule('archive')
        self._assert_kept(copy, 'WACOPY')

    def test_copy_changed_through_the_view_is_kept(self):
        """經由 view 改掉、再改回和規則相同的保護，也是手動設定"""
        rule = self._static(self.generic, auth_mode='group', group_id=self.silver.id)
        copy = self._edit_on(self.website)
        copy.view_id.write({'visibility': 'connected', 'groups_id': [(5,)]})
        copy.view_id.write(self._silver())
        rule.active = False
        self.assertFalse(self.generic.visibility)
        self._assert_kept(copy, 'WACOPY')

    def test_copy_created_with_another_protection_is_kept(self):
        """共用頁由規則管理，在某個網站改成別的保護：另建的專屬頁是手動的"""
        rule = self._static(self.generic)
        self.generic.with_context(website_id=self.website.id).write(self._silver())
        copy = self.Rule._get_served_page(self.website, '/wa-page')
        self.assertEqual((copy.website_id, copy.woow_synced_state), (self.website, 'manual'))
        self.assertEqual(self.generic.visibility, 'connected')
        rule.write({'auth_mode': 'group', 'group_id': self.silver.id})
        rule.active = False
        self.assertFalse(self.generic.visibility)
        self._assert_kept(copy, 'WAGENERIC')

    def test_cloned_page_is_kept(self):
        rule = self._static(self.generic)
        clone = self.generic.copy({'name': 'WA clone', 'url': '/wa-clone', 'website_id': self.website.id})
        self.assertEqual((clone.visibility, clone.woow_synced_state), ('connected', 'manual'))
        rule.unlink()
        self.assertEqual(clone.visibility, 'connected')

    def test_hint_about_kept_copy(self):
        copy = self._edit_on(self.website)
        rule = self._static(self.generic, auth_mode='group', group_id=self.silver.id)
        self.assertNotIn('not set by rules', rule.setting_hint or '')
        copy.write(self._silver())
        rule.invalidate_recordset()
        self.assertIn('not set by rules', rule.setting_hint)
        self.assertIn(self.website.name, rule.setting_hint)

    def test_uninstall_keeps_hand_protected_copy(self):
        copy = self._edit_on(self.website)
        copy.write(self._silver())
        self._forget(copy)
        self._static(self.generic)
        uninstall_hook(self.env)
        self.assertEqual((copy.visibility, copy.groups_id), ('restricted_group', self.silver))

    def test_pending_homepage_does_not_open_a_protected_page(self):
        """首頁待確認、專屬首頁後來被刪掉：共用頁已經受保護，同步時不可打開"""
        own = self._page('/wa-page', 'WAOWN', website=self.website, key=self.generic.key)
        rule = self._static(self.generic)
        rule.homepage_pending_ids = self.website
        own.unlink()
        rule.sequence = 99
        self.assertEqual(self.generic.visibility, 'connected')
        self.assertLogin(self._get('/wa-page'), '/wa-page')
