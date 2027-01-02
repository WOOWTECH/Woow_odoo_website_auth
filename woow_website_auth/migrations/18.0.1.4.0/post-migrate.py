# -*- coding: utf-8 -*-
"""18.0.1.4.0：整理既有規則，列出升級後適用範圍會變大的規則

- 動態規則的 path_prefix 去掉網域、語言前綴與 %XX 編碼；整理後不合法的不改值，
  只標記「請修正」。
  只在部分網站是語言前綴的也不改值：在其他網站可能本來就有作用。
- 整理後才開始生效的動態規則，若會取代同一網址上要求不同的規則，先停用並標記提醒。
- 靜態規則改成比對「頁面網址＋網站」，範圍會涵蓋到以前沒擋到的頁面時，標記提醒。
- 以前完全沒有作用、升級後卻會讓整個首頁變成要登入的規則先停用，等管理員確認。
  以前就有作用的規則不停用（停用等於把原本受保護的頁面打開）：繼續保護原本的網址，
  首頁（/）則由 KEEP_HOMEPAGE_OPEN 決定。
- 同一頁有多條規則時，現在全部都要通過；頁面原本的保護不會改成比較寬的，並標記提醒。
- 手動建立的群組以前一律不放行、現在開始放行；自訂導向填了站外網址的，也標記提醒。
- 網站專屬頁在升級前就有保護的，分不出是規則還是人設的：一律保留，並標記提醒。
- 補記「頁面目前的保護是哪條規則寫入的」，之後改綁或停用時才知道能不能還原。
- 所有標記都寫進升級紀錄；後台規則頁也會顯示，看過可以關掉。

可重複執行：處理過的規則記在 upgrade_checked，不會再處理。
"""

import logging

from odoo import SUPERUSER_ID, api

from odoo.addons.woow_website_auth.models.ir_http import (
    _BYPASS_PREFIXES, match_rule, normalize_path, normalize_prefix,
)

# 原本有作用的規則，升級後也會涵蓋首頁時：
# True＝首頁維持升級前的樣子（從 / 進來仍看得到），等管理員在規則上確認才套用；
# False＝升級後立刻套用到首頁，只標記提醒。
KEEP_HOMEPAGE_OPEN = True

_logger = logging.getLogger(__name__)


def _set(rule, **values):
    """直接寫資料庫：不觸發存檔驗證（舊資料可能不合法）與頁面同步"""
    assignments = ', '.join('%s = %%s' % column for column in values)
    rule.env.cr.execute(
        'UPDATE woow_website_auth_rule SET %s WHERE id = %%s' % assignments,
        [*values.values(), rule.id])
    rule.invalidate_recordset()


def _notice(rule, notice, detail):
    notices = (rule.upgrade_notice or '').split(',') if rule.upgrade_notice else []
    if notice in notices:
        return
    values = {'upgrade_notice': ','.join([*notices, notice])}
    if notice in ('paused', 'replaces'):
        values['active'] = False
    _set(rule, **values)
    _logger.warning(
        'woow_website_auth: rule %s (%s, active=%s) needs review [%s]: %s',
        rule.id, rule.display_path, rule.active, notice, detail)


def _homepage(rule, websites):
    """原本有作用的規則，現在也會涵蓋這些網站的首頁"""
    detail = 'homepage of website(s) %s' % websites.ids
    if not KEEP_HOMEPAGE_OPEN:
        _notice(rule, 'homepage', detail)
        return
    for website in websites:
        rule.env.cr.execute(
            'INSERT INTO woow_website_auth_rule_homepage_rel (rule_id, website_id) '
            'VALUES (%s, %s) ON CONFLICT DO NOTHING', [rule.id, website.id])
    rule.invalidate_recordset()
    _notice(rule, 'homepage_open', detail + ' stays open until confirmed')


def _check_redirect(rule):
    if rule.deny_action != 'redirect_custom' or not rule.redirect_url:
        return
    if rule._is_external_url(rule.redirect_url):
        _notice(rule, 'redirect', 'custom URL is not on this website')
    else:
        url = rule._normalize_url_vals({'redirect_url': rule.redirect_url})['redirect_url']
        if url != rule.redirect_url:
            _set(rule, redirect_url=url)


def _check_groups(rule):
    """動態規則以前用 external id 比對群組，手動建立的群組一律不放行"""
    groups = {'group': rule.group_id, 'multi_group': rule.group_ids}.get(rule.auth_mode)
    manual = groups and groups.filtered(lambda group: not group.get_external_id()[group.id])
    if manual:
        _notice(rule, 'groups', 'members of group(s) %s are now allowed' % manual.ids)


def _normalize_dynamic(rule):
    """:return: True 代表前綴改過，以前沒作用、現在開始生效"""
    old = rule.path_prefix or ''
    new = rule._clean_path_prefix(old, rule.website_id)
    bad = (
        not new.startswith('/') or new == '/' or '//' in new
        or any(ch in '?#' or ch.isspace() for ch in new)
        or (new + '/').startswith(_BYPASS_PREFIXES)
    )
    if bad and normalize_prefix(old) == '/':
        _notice(rule, 'root', 'prefix %r only covers the homepage' % old)
        return False
    if bad:
        _notice(rule, 'prefix', 'prefix %r does not match any address' % old)
        return False
    if new == old:
        return False
    if any(rule._clean_path_prefix(old, website) == normalize_prefix(old)
           for website in rule.website_id or rule.env['website'].search([])):
        _notice(rule, 'language', 'prefix %r is a language prefix on some websites only' % old)
        return False
    _set(rule, path_prefix=new)
    _logger.info('woow_website_auth: rule %s path_prefix normalized %r -> %r', rule.id, old, new)
    return new != normalize_prefix(old)


def _is_as_strict(rule, other):
    """能通過 rule 的人是否一定也通過 other"""
    if other.auth_mode == 'signed_in':
        return True
    allowed, required = (
        {'group': r.group_id, 'multi_group': r.group_ids}.get(r.auth_mode, r.group_id.browse())
        for r in (rule, other))
    return bool(allowed) and all((group | group.trans_implied_ids) & required for group in allowed)


def _pause_replacing(rules, changed):
    """現在才開始生效的規則，不可取代同一網址上要求不同的規則（最長前綴優先，會變寬）

    在新前綴底下，它取代的一定是其他規則中涵蓋這個前綴的最長那一條；更長的前綴不受影響。
    原本就有效的規則一定另外比對。停用一條之後，其他條取代的對象可能改變，所以重複到沒有變化為止。
    """
    websites = rules.env['website'].search([])
    paused = True
    while paused:
        paused = False
        for rule in changed:
            if not rule.active:
                continue
            for website in rule.website_id or websites:
                others = [
                    {'path_prefix': other.path_prefix, 'rule': other} for other in rules
                    if other.active and other != rule and (not other.website_id or other.website_id == website)]
                # 原本就有效的規則另外比一次：不可被同樣是現在才生效的規則遮住
                matches = [match_rule(others, rule.path_prefix), match_rule(
                    [other for other in others if other['rule'] not in changed], rule.path_prefix)]
                replaced = [match['rule'] for match in matches if match and not _is_as_strict(rule, match['rule'])]
                if replaced:
                    _notice(rule, 'replaces', 'would replace rule %s at %s on website %s' % (
                        replaced[-1].id, rule.path_prefix, website.id))
                    paused = True
                    break


def _check_dynamic_homepage(rules, changed):
    """homepage_url 指到受保護頁面的網站：/ 也會開始套用規則"""
    as_dicts = [{'path_prefix': rule.path_prefix, 'rule': rule} for rule in rules]
    for website in rules.env['website'].search([]):
        home = normalize_path(website.homepage_url or '/')
        match = True
        while match:
            match = match_rule([
                d for d in as_dicts
                if d['rule'].active and d['rule'].website_id in (website, website.browse())], home)
            if not match or match['rule'] not in changed or match['rule'].upgrade_checked:
                break
            _notice(match['rule'], 'paused', 'would restrict the homepage of website %s' % website.id)
        if not match or match['rule'].upgrade_checked:
            continue
        rule = match['rule']
        if home != '/' and rule._get_served_page(website, home):
            _homepage(rule, website)


def _check_static(rule):
    page = rule.website_page_id.sudo()
    if not page:
        _notice(rule, 'page', 'no page selected')
        return
    if page.website_id and rule.website_id and page.website_id != rule.website_id:
        _notice(rule, 'website', 'page belongs to website %s, rule is for website %s' % (
            page.website_id.id, rule.website_id.id))
    target = rule._get_target_page_state()
    protected = added = rule.env['website']
    for website in rule._get_rule_websites():
        served = rule._get_served_page(website, page.url)
        if rule._is_met_by(rule._get_page_state(served)):
            protected |= website
        else:
            added |= website
    homes = added.filtered(lambda website: page.url == normalize_path(website.homepage_url or '/'))
    if rule._get_page_state(page) == target:
        _set(rule, synced_page_id=page.id, synced_page_state=target)
    if homes and protected:
        _homepage(rule, homes)
    elif homes:
        _notice(rule, 'paused', 'homepage of website(s) %s' % homes.ids)
    if added - homes and rule.active:
        _notice(rule, 'starts', 'page %s on website(s) %s' % (page.url, (added - homes).ids))
    elif not added and rule.synced_page_id and rule.website_id and not page.website_id and rule.env['website'].search_count([]) > 1:
        _notice(rule, 'other_sites', 'page %s is shared by several websites' % page.url)
    if rule.active and rule._get_kept_copies():
        _notice(rule, 'copies', 'page %s has its own protected version on website(s) %s' % (
            page.url, rule._get_kept_copies().website_id.ids))
    if rule.active and rule._get_differing_page_rules():
        _notice(rule, 'several', 'page %s also has rules %s' % (
            page.url, rule._get_differing_page_rules().ids))


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Rule = env['woow.website.auth.rule']
    todo = Rule.with_context(active_test=False).search([('upgrade_checked', '=', False)])

    dynamic = todo.filtered(lambda rule: rule.page_type == 'dynamic')
    changed = dynamic.filtered(_normalize_dynamic)
    rules = Rule.search([('page_type', '=', 'dynamic')])
    _pause_replacing(rules, changed)
    _check_dynamic_homepage(rules, changed)
    for rule in changed.filtered('active'):
        _notice(rule, 'starts', 'prefix %s had no effect before' % rule.path_prefix)
    for rule in dynamic.filtered('active'):
        _check_groups(rule)

    for rule in todo.filtered(lambda rule: rule.page_type == 'static' and rule.active):
        _check_static(rule)
    for rule in todo:
        _check_redirect(rule)
    # 頁面屬性已被改回公開的：把第二道保護補回來（暫停的規則不補；手動設定的保護不動）
    Rule._sync_website_pages(todo.filtered(
        lambda rule: rule.page_type == 'static' and rule.active and not rule.synced_page_id).website_page_id)
    for rule in todo:
        _set(rule, upgrade_checked=True)
    Rule._clear_rule_cache()
