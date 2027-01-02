# -*- coding: utf-8 -*-
"""網站存取控制規則模型

定義 woow.website.auth.rule，用於管理靜態與動態頁面的存取控制規則。
包含規則的 CRUD、靜態頁面同步邏輯、以及 ormcache 快取機制。
"""

import re
from urllib.parse import unquote, urlsplit

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import escape_psql, ormcache

from .ir_http import _BYPASS_PREFIXES, match_rule, normalize_prefix, path_under_prefix, route_static_prefix

# path_prefix 不允許出現的字元：query／fragment 分隔字元
_PREFIX_FORBIDDEN_CHARS = ('?', '#')

# 系統自己寫的欄位：更新時不必重新同步頁面、也不必清快取
_TECHNICAL_FIELDS = {'synced_page_id', 'synced_page_state', 'upgrade_notice', 'upgrade_checked'}

# 核心 /sitemap.xml 產生的快取附件
_SITEMAP_URL_RE = re.compile(r'^/sitemap-\d+-[0-9a-f]{8}(-\d+)?\.xml$')


class WoowWebsiteAuthRule(models.Model):
    """網站存取控制規則"""

    _name = 'woow.website.auth.rule'
    _description = 'Website Page Access Rule'
    _order = 'sequence, id'

    # ----------------------------------------------------------------
    # 基本欄位
    # ----------------------------------------------------------------
    sequence = fields.Integer(
        string='Sequence',
        default=10,
        help='Dynamic pages: when several rules match, the longest URL prefix '
             'wins; this order only breaks ties between prefixes of the same '
             'length (lower number = higher priority). Static pages: when the '
             'same page has several rules, people must meet all of them; this '
             'order only decides which rule is shown or redirects first. Drag '
             'to reorder.',
    )
    name = fields.Char(
        string='Rule Name',
        required=True,
    )
    active = fields.Boolean(
        string='Active',
        default=True,
    )
    website_id = fields.Many2one(
        'website',
        string='Website',
        help='Leave empty to apply the rule to all websites. A static page that belongs to '
             'one website is only restricted on that website.',
    )

    # ----------------------------------------------------------------
    # 頁面類型
    # ----------------------------------------------------------------
    page_type = fields.Selection(
        [
            ('dynamic', 'Dynamic Page'),
            ('static', 'Static Page'),
        ],
        string='Page Type',
        required=True,
        default='dynamic',
        help='Dynamic Page: protects an address and everything below it. Use it for a whole section, '
             'e.g. /shop also covers /shop/cart and every product.\n'
             'Static Page: protects one single page made with the website editor, e.g. "About Us" or the homepage.',
    )
    path_prefix = fields.Char(
        string='URL Prefix',
        help='Used for dynamic pages, e.g. /appointment.\n'
             'Matching respects path boundaries and is case-sensitive: /event '
             'matches /event and /event/..., but not /eventx; other route '
             'aliases of the same controller (e.g. /events, /events/page/2) '
             'follow this rule too.\n'
             'When several rules match the same path, the longest prefix wins; '
             'the sequence only breaks ties. All rules picked for the request '
             'path and its aliases must be passed.\n'
             'A full address copied from the browser can be pasted: the domain, '
             'the language prefix and a trailing / are removed on save. The '
             'prefix cannot be / and cannot contain ?, # or whitespace.',
    )
    website_page_id = fields.Many2one(
        'website.page',
        string='Static Page',
        help='Select the static page to protect',
        ondelete='set null',
    )

    # ----------------------------------------------------------------
    # 驗證模式
    # ----------------------------------------------------------------
    auth_mode = fields.Selection(
        [
            ('signed_in', 'Any Signed-in User'),
            ('group', 'Specific Group'),
            ('multi_group', 'Multiple Groups (Any)'),
        ],
        string='Authentication Mode',
        required=True,
        default='signed_in',
    )
    group_id = fields.Many2one(
        'res.groups',
        string='Specific Group',
        help='Used when the authentication mode is "Specific Group"',
    )
    group_ids = fields.Many2many(
        'res.groups',
        'woow_website_auth_rule_groups_rel',
        'rule_id',
        'group_id',
        string='Group List',
        help='Used when the authentication mode is "Multiple Groups (Any)"; a user in any of these groups is allowed',
    )

    # ----------------------------------------------------------------
    # 顯示用欄位
    # ----------------------------------------------------------------
    display_path = fields.Char(
        string='Path',
        compute='_compute_display_path',
    )

    website_scope = fields.Char(
        string='Applies To',
        compute='_compute_website_scope',
    )
    setting_hint = fields.Text(
        string='Setting Hint',
        compute='_compute_setting_hint',
    )
    visibility_conflict = fields.Char(
        string='Page Visibility Conflict',
        compute='_compute_visibility_conflict',
    )
    visibility_warning = fields.Text(
        string='Page Visibility Warning',
        compute='_compute_visibility_conflict',
    )
    reminder = fields.Char(
        string='Reminder',
        compute='_compute_reminder',
    )
    # 升級留下的提醒：代碼用逗號分隔，文字見 _get_notice_texts；管理員看過就清掉
    upgrade_notice = fields.Char(
        string='Needs Review After Upgrade',
        readonly=True,
        copy=False,
    )
    upgrade_notice_text = fields.Text(
        string='Upgrade Notice',
        compute='_compute_upgrade_notice_text',
    )
    upgrade_checked = fields.Boolean(
        string='Checked by the Upgrade',
        readonly=True,
        copy=False,
    )
    homepage_pending_ids = fields.Many2many(
        'website',
        'woow_website_auth_rule_homepage_rel',
        'rule_id',
        'website_id',
        string='Homepage Not Covered Yet',
        readonly=True,
        copy=False,
        help='On these websites the rule protects its own address, but not yet the same page opened as the homepage',
    )

    # ----------------------------------------------------------------
    # 頁面同步紀錄：只有「目前狀態＝本規則寫入的狀態」才視為由規則管理，
    # 別人在頁面屬性手動設定的保護不會被覆寫或解開
    # ----------------------------------------------------------------
    synced_page_id = fields.Many2one(
        'website.page',
        string='Synchronized Page',
        readonly=True,
        copy=False,
        index='btree_not_null',
        ondelete='set null',
    )
    synced_page_state = fields.Char(
        string='Synchronized Page State',
        readonly=True,
        copy=False,
    )

    # ----------------------------------------------------------------
    # 拒絕行為
    # ----------------------------------------------------------------
    deny_action = fields.Selection(
        [
            ('redirect_login', 'Redirect to Login Page'),
            ('redirect_custom', 'Redirect to Custom URL'),
            ('render_403', 'Show 403 Page'),
        ],
        string='Deny Action',
        required=True,
        default='redirect_login',
    )
    redirect_url = fields.Char(
        string='Redirect URL',
        help='Used when the deny action is "Redirect to Custom URL", e.g. /membership/upgrade',
    )

    # ================================================================
    # Computed Fields
    # ================================================================

    @api.depends('page_type', 'path_prefix', 'website_page_id', 'website_page_id.url')
    def _compute_display_path(self):
        """計算顯示用路徑，依 page_type 顯示 path_prefix 或 website.page 的 URL"""
        for rule in self:
            if rule.page_type == 'dynamic':
                rule.display_path = rule.path_prefix or ''
            elif rule.page_type == 'static' and rule.website_page_id:
                rule.display_path = rule.website_page_id.url or rule.website_page_id.name
            else:
                rule.display_path = ''

    @api.depends('page_type', 'website_id', 'website_page_id')
    def _compute_website_scope(self):
        """列表用：網站空白代表全部網站，要看得出來"""
        for rule in self:
            page = rule.website_page_id if rule.page_type == 'static' else rule.website_page_id.browse()
            rule.website_scope = (
                page.sudo().website_id or rule.website_id).name or _('All websites')

    @api.depends('active', 'page_type', 'path_prefix', 'website_id', 'website_page_id')
    def _compute_setting_hint(self):
        """不擋存檔、但管理員應該知道的事"""
        for rule in self:
            rule.setting_hint = '\n'.join(rule._get_setting_hints()) or False

    def _get_setting_hints(self):
        """:return: list of str"""
        self.ensure_one()
        hints = []
        existing = self.page_type == 'dynamic' and self._get_case_mismatch()
        if existing:
            hints.append(_('The website uses "%(existing)s", which differs from this prefix only in '
                           'upper/lower case. Matching is case-sensitive, so the rule will not apply to it.',
                           existing=existing))
        elif self.page_type == 'dynamic' and self.path_prefix and not self._prefix_has_target():
            hints.append(_('No page or route was found under this prefix, so there is nothing to protect right now.'))
        if self._is_page_missing():
            hints.append(_('The page of this rule was deleted, so the rule protects nothing. '
                           'Choose another page or archive the rule.'))
        for copy in self._get_uncovered_copies():
            hints.append(_('The website "%(website)s" has its own version of this page at %(url)s. '
                           'This rule does not cover it; create a rule for that page if needed.',
                           website=copy.website_id.name, url=copy.url))
        for copy in self._get_kept_copies():
            hints.append(_('The website "%s" has its own version of this page, and its visibility was not set by '
                           'rules. It stays as it is when this rule is changed, archived or deleted. '
                           'Change it in the page properties if needed.', copy.website_id.name))
        others = self._get_differing_page_rules()
        if others:
            hints.append(_('Other rules with different requirements also cover this page (%s). '
                           'People must meet all of them.', ', '.join(others.mapped('name'))))
            state = self._get_target_page_state()
            if any(not self._is_met_by(rule._get_target_page_state()) and not rule._is_met_by(state)
                   for rule in others):
                hints.append(_('The groups of these rules are independent: people must belong to all of '
                               'them to open the page.'))
        page = self.website_page_id if self.page_type == 'static' else self.website_page_id.browse()
        count = self.env['website'].search_count([])
        if count > 1 and not self.website_id and not page.sudo().website_id:
            hints.append(_('No website is selected, so this rule applies to all %s websites.', count))
        return hints

    @api.model
    def _get_notice_texts(self):
        """升級提醒代碼 → 說明"""
        return {
            'starts': _('After the last upgrade this rule also applies to pages it did not reach before. '
                        'Please check that this is what you want.'),
            'homepage': _('After the last upgrade this rule also applies to the homepage of a website. '
                          'Please check that this is what you want.'),
            'homepage_open': _('The page of this rule is also the homepage of a website. The rule still protects the '
                               'address of the page, but the page can currently be seen by opening the homepage, '
                               'as before the upgrade. Confirm to apply the rule to the homepage too.'),
            'paused': _('This rule had no effect before the last upgrade and would now restrict the homepage '
                        'of a website, so it was archived. Check it, then activate it again if you need it.'),
            'replaces': _('This rule had no effect before the last upgrade. It would now apply instead of another rule '
                          'with different requirements for the same address, so it was archived. Check both rules, '
                          'then activate it again if you need it.'),
            'language': _('The URL prefix of this rule starts with a language code that only some websites use, so it '
                          'was kept as it is. It has no effect on the websites that use this language. Please create '
                          'one rule per website.'),
            'other_sites': _('The page of this rule is shared by several websites and is still restricted on '
                             'all of them. Save the rule again to restrict only the selected website.'),
            'copies': _('A website has its own version of this page that was already restricted before the last '
                        'upgrade. There is no record of whether a rule or a person restricted it, so it stays '
                        'restricted even when this rule is changed, archived or deleted. '
                        'Please check its page properties.'),
            'several': _('The page of this rule has several rules with different requirements. Since the last upgrade '
                         'people must meet all of them. The existing page protection was not loosened. '
                         'Please check that this is what you want.'),
            'groups': _('This rule uses a group that was created by hand. Before the upgrade the members of that '
                        'group were refused; now they can open the pages. Please check who is in the group.'),
            'redirect': _('The custom URL of this rule points to another website. Visitors are sent to the same '
                          'path on this website instead. Please correct the custom URL.'),
            'prefix': _('No page address can match the URL prefix of this rule, so it protects nothing. '
                        'Please correct the prefix.'),
            'root': _('The URL prefix "/" only covers the homepage, not the whole website. '
                      'Please use a static page rule for the homepage.'),
            'page': _('This rule has no page, so it protects nothing. Choose a page or archive the rule.'),
            'website': _('The page of this rule belongs to another website than the one selected. The rule only '
                         'protects the page on the website of the page. Please correct the page or the website.'),
        }

    @api.depends('upgrade_notice')
    @api.depends_context('lang')
    def _compute_upgrade_notice_text(self):
        texts = self._get_notice_texts()
        for rule in self:
            rule.upgrade_notice_text = '\n'.join(
                texts[code] for code in (rule.upgrade_notice or '').split(',') if code in texts) or False

    @api.depends('active', 'upgrade_notice', 'page_type', 'website_id', 'website_page_id')
    @api.depends_context('lang')
    def _compute_reminder(self):
        """列表用：需要管理員處理的事，短句"""
        for rule in self:
            reminders = []
            codes = (rule.upgrade_notice or '').split(',')
            if {'paused', 'replaces'} & set(codes) and not rule.active:
                reminders.append(_('Archived by the upgrade, please check'))
            elif 'homepage_open' in codes:
                reminders.append(_('This page can still be seen on the homepage, please confirm'))
            elif codes != ['']:
                reminders.append(_('Please check after the upgrade'))
            if rule._is_page_missing():
                reminders.append(_('Page deleted'))
            elif rule._get_uncovered_copies():
                reminders.append(_('A website has its own version at another address'))
            if rule._get_differing_page_rules():
                reminders.append(_('Several rules for this page'))
            rule.reminder = ', '.join(reminders) or False

    def _is_page_missing(self):
        """已存檔的靜態規則，頁面後來被刪掉"""
        return self.page_type == 'static' and bool(self._origin) \
            and not self.website_page_id and not self._origin.website_page_id

    def _get_differing_page_rules(self):
        """同一個網站的同一個頁面網址上，要求和本規則不同的其他靜態規則"""
        url = self.website_page_id.sudo().url
        if not self.active or self.page_type != 'static' or not url:
            return self.browse()
        return self.sudo().search([
            ('active', '=', True), ('page_type', '=', 'static'), ('website_page_id.url', '=', url),
            ('id', 'not in', self._origin.ids),
        ]).filtered(lambda rule: rule._get_target_page_state() != self._get_target_page_state()
                    and rule._get_rule_websites() & self._get_rule_websites())

    def _get_uncovered_copies(self):
        """規則選的是共用頁，網站卻另有改過網址的專屬版本，而且沒有規則涵蓋它"""
        page = self.website_page_id.sudo()
        if not self.active or self.page_type != 'static' or not page or page.website_id:
            return page.browse()
        return self._website_pages().search([
            ('key', '=', page.key), ('url', '!=', page.url),
            ('website_id', 'in', self._get_rule_websites().ids),
        ]).filtered(lambda copy: not self.env['ir.http']._woow_find_rules(
            copy.website_id, [copy.url], copy.url))

    def _get_kept_copies(self):
        """規則選的是共用頁，同網址的網站專屬版本卻另有不是規則寫入的保護：規則不會動它"""
        page = self.website_page_id.sudo()
        if self.page_type != 'static' or not page or page.website_id:
            return page.browse()
        return self._website_pages().search([
            ('url', '=', page.url), ('website_id', 'in', self._get_rule_websites().ids),
        ]).filtered(lambda copy: copy.visibility and not copy._woow_is_managed())

    @api.depends('active', 'page_type', 'path_prefix', 'website_id', 'website_page_id',
                 'auth_mode', 'group_id', 'group_ids', 'homepage_pending_ids')
    def _compute_visibility_conflict(self):
        """規則和頁面屬性的「可見性」不一致時，說明以哪個為準、訪客會看到什麼"""
        for rule in self:
            labels, lines = [], []
            for page in rule._get_conflicting_pages():
                if not page.visibility:
                    labels.append(_('Public: this rule decides'))
                    lines.append(_('The page "%s" is set to Public in its page properties. This rule decides: '
                                   'visitors who do not meet it still cannot open the page.', page.url))
                elif page.visibility == 'password':
                    labels.append(_('Password: both apply'))
                    lines.append(_('The page "%s" also asks for a password in its page properties. Both apply: '
                                   'visitors must meet this rule first and are then asked for the password.',
                                   page.url))
                else:
                    labels.append(_('Restricted group: both apply'))
                    lines.append(_('The page "%(page)s" is also limited to a group (%(groups)s) in its page '
                                   'properties. Both apply: visitors who meet this rule but are not in that '
                                   'group see a 403 page.',
                                   page=page.url, groups=', '.join(page.groups_id.mapped('full_name')) or '-'))
            rule.visibility_conflict = ', '.join(dict.fromkeys(labels)) or False
            rule.visibility_warning = '\n'.join(lines) or False

    def _get_conflicting_pages(self):
        """本規則涵蓋、但頁面屬性另有不同設定的頁面（其他規則同步寫入的不算）"""
        self.ensure_one()
        Page = self._website_pages()
        conflicts = Page.browse()
        if not self.active or not (self.website_page_id if self.page_type == 'static' else self.path_prefix):
            return conflicts
        for website in self._get_rule_websites():
            if self.page_type == 'static':
                pages = self._get_served_page(website, self.website_page_id.sudo().url)
            else:
                rules = self._get_active_rules(website.id)
                pages = Page.browse()
                for page in Page.search(website.website_domain(), order='website_id asc'):
                    if not path_under_prefix(page.url, self.path_prefix) or page.url in pages.mapped('url'):
                        continue
                    chosen = match_rule(rules, page.url)
                    if not chosen or len(chosen['path_prefix']) <= len(self.path_prefix):
                        pages |= page
            conflicts |= pages.filtered(self._conflicts_with_page)
        return conflicts

    def _conflicts_with_page(self, page):
        if not page.visibility:
            # 動態規則保護公開頁、共用頁＋限定網站（不同步），都是正常用法；其他靜態規則
            # 存檔後會同步，還是公開就是有人改過，頁面屬性看起來會和實際不同
            if self.page_type != 'static' or page.woow_synced_state == 'public' or self.homepage_pending_ids or (self.website_id and not page.website_id):
                return False
            return bool(self._origin) and page.id not in (
                self.website_page_id - self._origin.website_page_id).ids
        if page.visibility == 'connected' \
                or page.woow_synced_state == self._get_sync_mark(page, self._get_page_state(page)) \
                or self.sudo().search_count([
                ('synced_page_id', '=', page.id),
                ('synced_page_state', '=', self._get_page_state(page))], limit=1):
            return False  # 通過任何規則的人都已登入；或是規則自己寫入的狀態
        if page.visibility == 'restricted_group' and self.auth_mode != 'signed_in':
            groups = self.group_ids if self.auth_mode == 'multi_group' else self.group_id
            return any(not (group | group.trans_implied_ids) & page.groups_id for group in groups.sudo())
        return True

    def _prefix_has_target(self):
        """目前有沒有頁面或網站路由落在前綴內（只用來提示）"""
        self.ensure_one()
        prefix = self.path_prefix
        IrHttp = self.env['ir.http']
        for website in self.website_id or self.env['website'].search([]):
            urls = self._website_pages().search(website.website_domain()).mapped('url')
            routes = (
                route_static_prefix(route.rule)
                for route in IrHttp._woow_routing_map(website).iter_rules()
                if route.endpoint.routing.get('website'))
            if any(path_under_prefix(path, prefix) for path in (*urls, *routes)) \
                    or IrHttp._woow_routing_rule_for(website, prefix) is not None:
                return True
        return False

    def _get_case_mismatch(self):
        """前綴和現有頁面／路由只差大小寫時，回傳現有的寫法；否則 False"""
        self.ensure_one()
        prefix = self.path_prefix or ''
        if prefix == prefix.lower() == prefix.upper() or not prefix.startswith('/'):
            return False
        website = self.website_id or self.env['website'].search([], limit=1)
        paths = self._website_pages().search([
            ('url', '=ilike', escape_psql(prefix)),
            ('website_id', 'in', [False] + (self.website_id or self.env['website'].search([])).ids),
        ]).mapped('url')
        paths += [
            static for static in map(
                route_static_prefix,
                (route.rule for route in self.env['ir.http']._woow_routing_map(website).iter_rules()))
            if static.lower() == prefix.lower()
        ]
        return bool(paths) and prefix not in paths and paths[0]

    # ================================================================
    # Constraints
    # ================================================================

    @api.constrains('page_type', 'auth_mode')
    def _check_static_multi_group(self):
        """靜態頁面不支援 multi_group 驗證模式

        Odoo 原生 website.page 的 groups_id 只支援單一 group，
        因此靜態頁面規則的 auth_mode 不允許 multi_group。
        """
        for rule in self:
            if rule.page_type == 'static' and rule.auth_mode == 'multi_group':
                raise ValidationError(
                    _('Static pages do not support multi-group auth mode. '
                      'Rule: %s', rule.name)
                )

    @api.constrains('page_type', 'website_page_id')
    def _check_static_page_required(self):
        """靜態頁面規則必須選擇一個 website.page"""
        for rule in self:
            if rule.page_type == 'static' and not rule.website_page_id:
                raise ValidationError(
                    _('Static page rules require selecting a page. Rule: %s',
                      rule.name)
                )

    @api.constrains('page_type', 'website_id', 'website_page_id')
    def _check_static_page_website(self):
        """靜態頁面屬於某個網站時，規則不可指定另一個網站（不會有任何作用）"""
        for rule in self:
            page_website = rule.website_page_id.sudo().website_id
            if rule.page_type == 'static' and rule.website_id and page_website \
                    and page_website != rule.website_id:
                raise ValidationError(
                    _('The page "%(page)s" belongs to the website "%(page_website)s", not to '
                      '"%(website)s". Choose the same website or a page of that website. '
                      'Rule: %(rule)s',
                      page=rule.website_page_id.sudo().name, page_website=page_website.name,
                      website=rule.website_id.name, rule=rule.name)
                )

    @api.constrains('auth_mode', 'group_id')
    def _check_group_required(self):
        """auth_mode 為 group 時必須指定 group_id"""
        for rule in self:
            if rule.auth_mode == 'group' and not rule.group_id:
                raise ValidationError(
                    _('Group auth mode requires selecting a group. Rule: %s',
                      rule.name)
                )

    @api.constrains('auth_mode', 'group_ids')
    def _check_multi_group_required(self):
        """auth_mode 為 multi_group 時必須至少指定一個 group"""
        for rule in self:
            if rule.auth_mode == 'multi_group' and not rule.group_ids:
                raise ValidationError(
                    _('Multi-group auth mode requires at least one group. '
                      'Rule: %s', rule.name)
                )

    @api.constrains('deny_action', 'redirect_url')
    def _check_redirect_url(self):
        """deny_action 為 redirect_custom 時必須提供 redirect_url"""
        for rule in self:
            if rule.deny_action == 'redirect_custom' and not rule.redirect_url:
                raise ValidationError(
                    _('Custom redirect requires a URL. Rule: %s', rule.name)
                )

    @api.constrains('redirect_url')
    def _check_redirect_url_xss(self):
        """Block dangerous URL schemes to prevent XSS attacks.

        Reject javascript:, data:, and vbscript: URL schemes which could
        be used for cross-site scripting if rendered in a browser redirect.
        """
        _dangerous_schemes = ('javascript:', 'data:', 'vbscript:')
        for rule in self:
            if not rule.redirect_url:
                continue
            url_lower = rule.redirect_url.strip().lower()
            # Also handle obfuscation attempts with leading whitespace/control chars
            url_cleaned = ''.join(url_lower.split())
            for scheme in _dangerous_schemes:
                if url_cleaned.startswith(scheme):
                    raise ValidationError(
                        _('Redirect URL contains a dangerous scheme '
                          '(%(scheme)s). Rule: %(rule)s',
                          scheme=scheme.rstrip(':'),
                          rule=rule.name)
                    )

    @api.constrains('redirect_url')
    def _check_redirect_url_local(self):
        """導向一律留在本站（request.redirect(local=True)），站外網址不會照填的送出"""
        for rule in self:
            if rule.redirect_url and self._is_external_url(rule.redirect_url):
                raise ValidationError(
                    _('The custom URL must be an address on this website, without the domain, '
                      'e.g. /membership/upgrade. Redirecting to another website is not supported. '
                      'Rule: %s', rule.name)
                )

    @api.constrains('page_type', 'path_prefix')
    def _check_path_prefix(self):
        """動態頁面的 path_prefix 必須以 / 開頭

        確保 path_prefix 格式正確，防止無效的 URL 前綴規則。
        """
        for rule in self:
            if rule.page_type != 'dynamic':
                continue
            if not rule.path_prefix:
                raise ValidationError(
                    _('Dynamic page rules require a URL prefix. Rule: %s',
                      rule.name)
                )
            prefix = rule.path_prefix
            if not prefix.startswith('/'):
                raise ValidationError(
                    _('URL prefix must start with /. Rule: %s', rule.name)
                )
            if any(ch.isspace() for ch in prefix):
                raise ValidationError(
                    _('URL prefix must not contain whitespace. Rule: %s',
                      rule.name)
                )
            if any(ch in prefix for ch in _PREFIX_FORBIDDEN_CHARS):
                raise ValidationError(
                    _('URL prefix must not contain "?" or "#" (query strings '
                      'and fragments are not matched). Rule: %s', rule.name)
                )
            if not prefix.strip('/'):
                raise ValidationError(
                    _('URL prefix "/" is not allowed: it would only match the '
                      'homepage, not the whole site. Use a static page rule '
                      'for the homepage. Rule: %s', rule.name)
                )
            if '//' in prefix or prefix != normalize_prefix(prefix):
                raise ValidationError(
                    _('URL prefix must not contain empty segments ("//") or a '
                      'trailing "/". Rule: %s', rule.name)
                )
            if (prefix + '/').startswith(_BYPASS_PREFIXES):
                raise ValidationError(
                    _('URL prefix %(prefix)s is under a path that is never '
                      'intercepted (backend, assets, sitemap, login…), so the '
                      'rule would have no effect. Rule: %(rule)s',
                      prefix=prefix, rule=rule.name)
                )

    # ================================================================
    # CRUD 覆寫
    # ================================================================

    @api.model
    def _strip_lang(self, path, website=None):
        """去掉語言前綴（/en/shop → /shop）：比對規則時核心已經把語言從路徑拿掉"""
        languages = (website or self.env['website'].search([])).sudo().language_ids
        first, _sep, rest = path[1:].partition('/')
        if path.startswith('/') and first in languages.mapped('url_code') + languages.mapped('code'):
            return '/' + rest
        return path

    @api.model
    def _clean_path_prefix(self, prefix, website=None):
        """把管理員貼上的網址整理成比對用的前綴：去網域、解碼 %XX、去語言前綴、去尾端斜線

        整理後仍不合法（?、#、空白、只剩 /）時交給 constraint 拒絕。
        """
        prefix = (prefix or '').strip()
        if re.match(r'https?://', prefix, re.IGNORECASE):
            url = urlsplit(prefix)
            prefix = (url.path or '/') + (url.query and '?' + url.query) + (url.fragment and '#' + url.fragment)
        try:
            prefix = unquote(prefix, errors='strict')
        except UnicodeDecodeError:
            pass
        return normalize_prefix(self._strip_lang(prefix, website))

    @api.model
    def _is_external_url(self, url):
        """有沒有寫網域或協定（www. 開頭也算，那是漏寫 https:// 的站外網址）"""
        url = url.strip()
        return bool(re.match(r'[a-z][a-z0-9+.-]*:|[/\\\\]{2}|www\.', url, re.IGNORECASE))

    def _normalize_url_vals(self, vals):
        """存檔前正規化 path_prefix 與 redirect_url"""
        redirect_url = vals.get('redirect_url')
        if redirect_url and isinstance(redirect_url, str):
            redirect_url = redirect_url.strip()
            if redirect_url and not redirect_url.startswith('/') and not self._is_external_url(redirect_url):
                redirect_url = '/' + redirect_url
            vals['redirect_url'] = redirect_url
        prefix = vals.get('path_prefix')
        if prefix and isinstance(prefix, str):
            website_id = vals['website_id'] if 'website_id' in vals else len(self) == 1 and self.website_id.id
            vals['path_prefix'] = self._clean_path_prefix(
                prefix, website_id and self.env['website'].browse(website_id))
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        """建立規則後，同步靜態頁面並清除快取"""
        vals_list = [dict(self._normalize_url_vals(dict(vals)), upgrade_checked=True) for vals in vals_list]
        records = super().create(vals_list)
        self._sync_website_pages(records.website_page_id)
        self._clear_rule_cache()
        return records

    def write(self, vals):
        """更新規則時同步靜態頁面並清除快取；改綁、改類型、停用時原本的頁面也要處理"""
        if vals.keys() <= _TECHNICAL_FIELDS:
            return super().write(vals)
        vals = self._normalize_url_vals(dict(vals))
        pages = self.website_page_id | self.sudo().synced_page_id
        result = super().write(vals)
        # 拖曳排序、確認首頁都不算重新儲存：還在所有網站受保護的舊規則不可因此打開其他網站
        saved = self if vals.keys() - {'sequence', 'homepage_pending_ids'} else self.browse()
        self._sync_website_pages(pages | self.website_page_id, saved=saved)
        self._clear_rule_cache()
        return result

    def unlink(self):
        """刪除規則前先停用，讓頁面依剩下的規則重新同步"""
        self.write({'active': False})
        return super().unlink()

    # ================================================================
    # 靜態頁面同步邏輯
    # ================================================================

    @api.model
    def _get_page_state(self, page):
        """website.page 目前的保護狀態（公開為空字串）"""
        if page.visibility == 'restricted_group':
            return 'restricted_group:%s' % ','.join(map(str, sorted(page.groups_id.ids)))
        return page.visibility or ''

    def _get_target_page_state(self):
        """本規則應寫到頁面上的保護狀態"""
        self.ensure_one()
        if self.auth_mode == 'group':
            return 'restricted_group:%s' % (self.group_id.id or '')
        return 'connected'

    def _is_met_by(self, state):
        """能通過頁面保護狀態 state 的人，是否一定也通過本規則"""
        self.ensure_one()
        visibility, _sep, groups = state.partition(':')
        if self.auth_mode != 'group':
            return visibility in ('connected', 'restricted_group')
        allowed = self.env['res.groups'].sudo().browse(int(group) for group in groups.split(',') if group)
        return bool(allowed) and all(
            self.group_id in group | group.trans_implied_ids for group in allowed)

    def _get_strictest(self):
        """頁面只能存一種保護：從第一條開始，只換成更嚴的（互不包含的群組維持原本的）"""
        strictest = self[:1]
        for rule in self[1:]:
            state = rule._get_target_page_state()
            if state != strictest._get_target_page_state() and strictest._is_met_by(state):
                strictest = rule
        return strictest

    @api.model
    def _sync_website_pages(self, pages, saved=None):
        """將規則同步到 website.page 的 visibility 與 groups_id（第二道保護）

        同步方向：rule → website.page（單向）
        - auth_mode = signed_in → visibility = 'connected', groups_id = False
        - auth_mode = group → visibility = 'restricted_group', groups_id = group_id
        - 沒有啟用中的規則 → 還原為公開

        只動「公開」或「有紀錄是規則寫入的」頁面，手動設定的保護一律保留；沒有紀錄的
        也當手動，不因為狀態剛好和規則相同就認定是規則寫的。
        規則限定網站、頁面卻是各網站共用時不同步，否則會連其他網站一起鎖住；
        這種情況由 ir.http 的閘門負責。

        同一頁有多條規則時寫入最嚴的一種，不可比目前管理它的規則寬。升級前就同步到
        共用頁的限定網站規則也算在內，直到管理員重新儲存那條規則（saved）為止。

        網站編輯器會替網站另建專屬頁，並複製當時的保護與紀錄。同網址、狀態還是規則寫入的
        專屬頁一併處理；被人改過的不動（改成公開的由閘門負責）。
        """
        saved = saved if saved is not None else self.browse()
        Rule = self.sudo().with_context(active_test=False)
        # 先記下每一頁由哪些規則管理：同步過程會改寫同步紀錄
        todo = []
        pages = pages.sudo().exists()
        for page in pages | self._get_same_pages(pages.filtered(lambda page: not page.website_id)):
            sources = page | (page.website_id and self._get_same_pages(page).filtered(
                lambda source: not source.website_id) or page)
            managers = Rule.search([('synced_page_id', 'in', sources.ids)])
            todo.append((page, managers, page._woow_is_managed()))
        for page, managers, managed in todo:
            state = self._get_page_state(page)
            if not managed and (state or page not in pages):
                if state and page.woow_synced_state:
                    page.with_context(no_cow=True).write({'woow_synced_state': 'manual'})
                managers.filtered(lambda rule: rule.synced_page_id == page).write(
                    {'synced_page_id': False, 'synced_page_state': False})
                continue
            rules = Rule.search([
                ('active', '=', True),
                ('page_type', '=', 'static'),
                '|', ('website_page_id', '=', page.id),
                '&', ('website_page_id.url', '=', page.url), ('website_page_id.website_id', '=', False),
            ]).filtered(lambda rule: page.website_id or rule.website_page_id == page)
            rules = (rules & managers) | rules  # 目前管理這一頁的排最前面
            rules = rules.filtered(lambda rule: not rule.website_id or rule.website_id == page.website_id or (
                rule in managers and rule not in saved and rule._get_target_page_state() == state))
            # 還沒確認要套用到首頁：公開的頁面設了可見性會連首頁一起鎖住，先只靠閘門保護頁面網址
            rule = rules.filtered(lambda rule: state or not any(
                self._get_served_page(website, page.url) == page
                for website in rule.homepage_pending_ids))._get_strictest()
            managers.filtered(lambda rule: rule.synced_page_id == page).write(
                {'synced_page_id': False, 'synced_page_state': False})
            target = rule._get_target_page_state() if rule else ''
            vals = {'woow_synced_state': self._get_sync_mark(page, target)}
            if target != state:
                vals.update(
                    visibility=target.split(':')[0],
                    groups_id=[(6, 0, rule.group_id.ids if rule.auth_mode == 'group' else [])])
            # no_cow：context 帶 website_id 時也要寫在這一頁，不要另外複製一份
            page.with_context(no_cow=True).write(vals)
            if rule.website_page_id == page:
                rule.write({'synced_page_id': page.id, 'synced_page_state': target})

    @api.model
    def _get_sync_mark(self, page, state):
        """規則把 page 寫成 state 時留下的紀錄"""
        return '%s %s' % (state, page.url) if state else 'public'

    @api.model
    def _get_same_pages(self, pages):
        """同網址的共用版本與各網站專屬版本

        改過名稱的專屬頁 key 會換掉，所以目前狀態是規則寫入的也算；其他同網址的頁面不算。
        """
        Page = self.env['website.page'].sudo().with_context(active_test=False)
        result = Page.browse()
        for page in pages:
            for same in Page.search([('url', '=', page.url), ('id', '!=', page.id)]):
                copy = page if page.website_id else same
                if same.key == page.key or copy.woow_synced_state == self._get_sync_mark(
                        copy, self._get_page_state(copy)):
                    result |= same
        return result

    def _get_rule_websites(self):
        """規則適用的網站；頁面屬於單一網站時以頁面的網站為準"""
        self.ensure_one()
        page_website = self.website_page_id.sudo().website_id if self.page_type == 'static' else self.website_id
        return page_website or self.website_id or self.env['website'].sudo().search([])

    @api.model
    def _website_pages(self):
        """網站實際會顯示的頁面（規則列表的動作帶 active_test=False，這裡要排除封存的頁面）"""
        return self.env['website.page'].sudo().with_context(active_test=True)

    @api.model
    def _get_served_page(self, website, url):
        """網站在 url 實際顯示的頁面（網站專屬頁優先，和核心 _serve_page 相同）"""
        return self._website_pages().search(
            [('url', '=', url)] + website.website_domain(), order='website_id asc', limit=1)

    def _handover_to_page_visibility(self):
        """移除模組前：只靠閘門保護的頁面，改由頁面本身的 visibility 接手"""
        for website in self.env['website'].sudo().search([]):
            rules = self.sudo().browse(
                rule['id'] for rule in self._get_active_rules(website.id)
                if rule['page_url'] and not rule['homepage_pending'])
            for url in set(rules.website_page_id.mapped('url')):
                page = self._get_served_page(website, url)
                rule = rules.filtered(lambda rule: rule.website_page_id.url == url)._get_strictest()
                state = self._get_page_state(page)
                if not page or state not in ('', 'connected') or rule._is_met_by(state):
                    continue
                # 共用頁＋限定網站：帶 website_id 寫 view，核心會另建該網站專屬的頁面
                limited = rule.website_id and not page.website_id
                page.view_id.with_context(website_id=website.id if limited else False).write({
                    'visibility': rule._get_target_page_state().split(':')[0],
                    'groups_id': [(6, 0, rule.group_id.ids if rule.auth_mode == 'group' else [])],
                })

    # ================================================================
    # 快取機制
    # ================================================================

    @api.model
    @ormcache('website_id')
    def _get_active_rules(self, website_id):
        """取得指定網站的所有啟用規則（依 sequence, id 排序）

        實際套用哪些規則由 ir.http 的 applicable_rules 決定（每條候選路徑
        各取最長前綴，同長度才看這裡的順序；選出的規則全部要通過）。path_prefix 會再正規化一次，
        讓升級前就存在、帶尾端斜線的舊資料也能正確比對。

        使用 ormcache 快取，避免每次 request 都查詢資料庫。
        回傳 dict 列表（而非 recordset），避免 recordset cache 問題。

        :param website_id: 網站 ID，0 代表不限網站
        :return: list of dict，每個 dict 包含規則的關鍵欄位；動態規則有
            path_prefix，靜態規則有 page_url（頁面屬於單一網站時只在該網站生效）
        """
        result = []
        for rule in self.sudo().search([('active', '=', True)], order='sequence, id'):
            page = rule.website_page_id if rule.page_type == 'static' else self.env['website.page']
            rule_website = page.website_id or rule.website_id
            if rule_website and rule_website.id != website_id:
                continue
            groups = rule.group_ids if rule.auth_mode == 'multi_group' else rule.group_id
            result.append({
                'id': rule.id,
                'path_prefix': normalize_prefix(rule.path_prefix) if rule.page_type == 'dynamic' else '',
                'page_url': page.url or '',
                'auth_mode': rule.auth_mode,
                'deny_action': rule.deny_action,
                'redirect_url': rule.redirect_url or '',
                'group_ids': groups.ids,
                'homepage_pending': website_id in rule.homepage_pending_ids.ids,
            })
        return result

    def _clear_rule_cache(self):
        """清除規則快取與 sitemap 快取，於規則異動時呼叫

        使用 registry.clear_cache() 清除 ormcache（Odoo 18 標準做法）。
        """
        self.env.registry.clear_cache()
        self.env['ir.attachment'].sudo().search([
            ('type', '=', 'binary'), ('url', '=like', '/sitemap-%.xml'),
        ]).filtered(lambda attachment: _SITEMAP_URL_RE.match(attachment.url)).unlink()

    def action_open_test(self):
        """從規則表單開「測試網址」，帶入本規則的網址與網站"""
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'woow_website_auth.woow_website_auth_test_action')
        action['context'] = {'default_url': self.display_path}
        website = self._get_rule_websites()[:1]
        if website:
            action['context']['default_website_id'] = website.id
        return action

    def action_dismiss_upgrade_notice(self):
        """管理員看過升級提醒；保留中的首頁也開始套用"""
        self.write({'upgrade_notice': False})
        pending = self.filtered('homepage_pending_ids')
        if pending:
            pending.write({'homepage_pending_ids': [(5,)]})

    # ================================================================
    # Onchange
    # ================================================================

    @api.onchange('page_type')
    def _onchange_page_type(self):
        """切換頁面類型時重設相關欄位

        - 切換到 static：清除 path_prefix，若 auth_mode 為 multi_group 則重設為 signed_in
        - 切換到 dynamic：清除 website_page_id
        """
        if self.page_type == 'static':
            self.path_prefix = False
            if self.auth_mode == 'multi_group':
                self.auth_mode = 'signed_in'
                self.group_ids = [(5, 0, 0)]
        elif self.page_type == 'dynamic':
            self.website_page_id = False

    @api.onchange('auth_mode')
    def _onchange_auth_mode(self):
        """切換驗證模式時清除不相關的 group 欄位"""
        if self.auth_mode == 'signed_in':
            self.group_id = False
            self.group_ids = [(5, 0, 0)]
        elif self.auth_mode == 'group':
            self.group_ids = [(5, 0, 0)]
        elif self.auth_mode == 'multi_group':
            self.group_id = False
