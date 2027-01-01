# -*- coding: utf-8 -*-
"""18.0.1.4.0：整理既有規則，列出升級後適用範圍會變大的規則

- 動態規則的 path_prefix 去掉網域、語言前綴與 %XX 編碼；整理後不合法的不改值，
  只標記「請修正」。
- 靜態規則改成比對「頁面網址＋網站」，範圍會涵蓋到以前沒擋到的頁面時，標記提醒。
- 以前完全沒有作用、升級後卻會讓整個首頁變成要登入的規則先停用，等管理員確認。
  以前就有作用的規則不停用（停用等於把原本受保護的頁面打開），只標記提醒。
- 補記「頁面目前的保護是哪條規則寫入的」，之後改綁或停用時才知道能不能還原。
- 所有標記都寫進升級紀錄；後台規則頁也會顯示，看過可以關掉。

可重複執行：已處理過的規則（有提醒、或已有頁面同步紀錄）不會再處理。
"""

import logging

from odoo import SUPERUSER_ID, api

from odoo.addons.woow_website_auth.models.ir_http import (
    _BYPASS_PREFIXES, match_rule, normalize_path, normalize_prefix,
)

_logger = logging.getLogger(__name__)


def _set(rule, **values):
    """直接寫資料庫：不觸發存檔驗證（舊資料可能不合法）與頁面同步"""
    assignments = ', '.join('%s = %%s' % column for column in values)
    rule.env.cr.execute(
        'UPDATE woow_website_auth_rule SET %s WHERE id = %%s' % assignments,
        [*values.values(), rule.id])
    rule.invalidate_recordset()


def _notice(rule, notice, detail):
    if rule.upgrade_notice:
        return
    values = {'upgrade_notice': notice}
    if notice == 'paused':
        values['active'] = False
    _set(rule, **values)
    _logger.warning(
        'woow_website_auth: rule %s (%s, active=%s) needs review [%s]: %s',
        rule.id, rule.display_path, rule.active, notice, detail)


def _normalize_dynamic(rule):
    """:return: True 代表前綴改過，以前沒作用、現在開始生效"""
    old = rule.path_prefix or ''
    new = rule._clean_path_prefix(old, rule.website_id)
    bad = (
        not new.startswith('/') or new == '/' or '//' in new
        or any(ch in '?#' or ch.isspace() for ch in new)
        or (new + '/').startswith(_BYPASS_PREFIXES)
    )
    if bad:
        _notice(rule, 'review', 'prefix %r cannot take effect' % old)
        return False
    if new == old:
        return False
    _set(rule, path_prefix=new)
    _logger.info('woow_website_auth: rule %s path_prefix normalized %r -> %r', rule.id, old, new)
    return new != normalize_prefix(old)


def _check_dynamic_homepage(rules, changed):
    """homepage_url 指到受保護頁面的網站：/ 也會開始套用規則"""
    as_dicts = [{'path_prefix': rule.path_prefix, 'rule': rule} for rule in rules]
    for website in rules.env['website'].search([]):
        home = normalize_path(website.homepage_url or '/')
        match = match_rule(
            [d for d in as_dicts if d['rule'].website_id in (website, website.browse())], home)
        if not match:
            continue
        rule = match['rule']
        if rule in changed:
            _notice(rule, 'paused', 'would restrict the homepage of website %s' % website.id)
        elif rule._get_served_page(website, home):
            _notice(rule, 'homepage', 'now also applies to the homepage of website %s' % website.id)


def _check_static(rule):
    page = rule.website_page_id.sudo()
    if rule.synced_page_id or rule.upgrade_notice:
        return
    if not page:
        _notice(rule, 'review', 'no page selected')
        return
    if page.website_id and rule.website_id and page.website_id != rule.website_id:
        _notice(rule, 'review', 'page belongs to website %s, rule is for website %s' % (
            page.website_id.id, rule.website_id.id))
    target = rule._get_target_page_state()
    protected, added = [], []
    for website in rule._get_rule_websites():
        served = rule._get_served_page(website, page.url)
        (protected if rule._get_page_state(served) == target else added).append(website)
    homes = [
        website.id for website in added
        if page.url == normalize_path(website.homepage_url or '/')
    ]
    if rule._get_page_state(page) == target:
        _set(rule, synced_page_id=page.id, synced_page_state=target)
    if homes:
        _notice(rule, 'homepage' if protected else 'paused',
                'homepage of website(s) %s' % homes)
    elif added:
        _notice(rule, 'starts', 'page %s on website(s) %s' % (page.url, [w.id for w in added]))
    elif rule.synced_page_id and rule.website_id and not page.website_id and rule.env['website'].search_count([]) > 1:
        _notice(rule, 'other_sites', 'page %s is shared by several websites' % page.url)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Rule = env['woow.website.auth.rule']

    dynamic = Rule.with_context(active_test=False).search([('page_type', '=', 'dynamic')])
    changed = dynamic.filtered(_normalize_dynamic)
    _check_dynamic_homepage(dynamic.filtered('active'), changed)
    for rule in changed.filtered('active'):
        _notice(rule, 'starts', 'prefix %s had no effect before' % rule.path_prefix)

    for rule in Rule.search([('page_type', '=', 'static')]):
        _check_static(rule)
    # 頁面屬性已被改回公開的：把第二道保護補回來（暫停的規則不補；手動設定的保護不動）
    Rule._sync_website_pages(Rule.search([
        ('page_type', '=', 'static'), ('synced_page_id', '=', False)]).website_page_id)
    Rule._clear_rule_cache()
