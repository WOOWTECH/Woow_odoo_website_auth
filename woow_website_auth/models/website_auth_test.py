# -*- coding: utf-8 -*-
"""「測試網址」：用和閘門同一套判斷，告訴管理員某個人開某個網址會怎樣（唯讀）"""

from urllib.parse import quote, urlsplit

from odoo import _, api, fields, models
from odoo.http import root
from odoo.tools import escape_psql

from .ir_http import _BYPASS_PREFIXES, _DESIGNER_GROUP, path_under_prefix


class WoowWebsiteAuthTest(models.TransientModel):
    _name = 'woow.website.auth.test'
    _description = 'Test a Website URL'

    url = fields.Char(string='URL', required=True, help='Paste the address from the browser, e.g. /shop or '
                                                        'https://www.example.com/en/shop')
    website_id = fields.Many2one(
        'website', string='Website', required=True,
        default=lambda self: self.env['website'].get_current_website())
    visitor = fields.Selection(
        [('public', 'Visitor (not signed in)'), ('user', 'Specific User')],
        string='Test As', required=True, default='public')
    user_id = fields.Many2one('res.users', string='User', context={'active_test': False})

    result = fields.Selection(
        [
            ('allow', 'Allowed'),
            ('login', 'Redirected to the login page'),
            ('denied', 'Redirected to the access denied page'),
            ('redirect', 'Redirected to another address'),
            ('password', 'Asked for the page password'),
            ('forbidden', '403 page'),
            ('not_found', '404 page'),
        ],
        string='Result', readonly=True)
    redirect_url = fields.Char(string='Redirected To', readonly=True)
    rule_ids = fields.Many2many('woow.website.auth.rule', string='Matching Rules', readonly=True)
    denying_rule_id = fields.Many2one('woow.website.auth.rule', string='Denied By', readonly=True)
    never_checked = fields.Boolean(string='Rules Never Apply', readonly=True)
    reason = fields.Text(string='Explanation', readonly=True)

    @api.onchange('url', 'website_id', 'visitor', 'user_id')
    def _onchange_question(self):
        """改了問題就清掉舊答案，避免看錯"""
        self.result = False

    def action_test(self):
        self.ensure_one()
        self.write(self._evaluate())
        return {
            'type': 'ir.actions.act_window',
            'name': _('Test a URL'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def _evaluate(self):
        """:return: dict，要寫進結果欄位的值"""
        IrHttp = self.env['ir.http']
        Rule = self.env['woow.website.auth.rule']
        website = self.website_id.sudo()
        user = (self.user_id if self.visitor == 'user' else website.user_id).sudo()
        path = '/' + Rule._clean_path_prefix(urlsplit(self.url.strip()).path, website).lstrip('/')

        route = IrHttp._woow_routing_rule_for(website, path)
        rules, denying = IrHttp._woow_check_url(website, user, path)
        never = self._get_never_reason(website, path, route, rules)
        if never:
            rules, denying = [], None
        values = {
            'rule_ids': [(6, 0, [rule['id'] for rule in rules])],
            'denying_rule_id': denying and denying['id'],
            'never_checked': bool(never),
            'redirect_url': False,
            'result': 'allow',
        }
        reasons = []
        needs_login = route is not None and route.endpoint.routing['auth'] == 'user' and user._is_public()
        if needs_login:
            # 路由本身的登入檢查在規則之前
            values.update(denying_rule_id=False, result='login',
                          redirect_url='/web/login?redirect=%s' % quote(path))
            reasons.append(_('This address always requires signing in, with or without rules.'))
        elif denying:
            target = IrHttp._woow_deny_url(website, denying, user, path)
            values['redirect_url'] = target
            values['result'] = (
                'forbidden' if not target
                else 'redirect' if denying['deny_action'] == 'redirect_custom'
                else 'login' if target.startswith('/web/login') else 'denied')
            reasons.append(
                _('Rule "%s" requires signing in.', self._get_rule_name(denying))
                if denying['auth_mode'] == 'signed_in'
                else _('Rule "%s" requires a group this person does not belong to.', self._get_rule_name(denying)))
            if not target and denying['deny_action'] == 'redirect_custom':
                reasons.append(_('The custom URL is restricted for this person too, so a 403 page is '
                                 'shown instead of redirecting in circles.'))
        elif rules:
            reasons.append(_('This person meets all matching rules.'))
        else:
            reasons.append(never or _('No active rule covers this address on this website.'))
        if not denying and not never and not needs_login:
            reasons += self._apply_page(values, website, user, path)
        reasons += self._get_notes(website, path, rules)
        values['reason'] = '\n'.join(reasons)
        return values

    def _apply_page(self, values, website, user, path):
        """規則放行之後，再看頁面本身：可見性（Odoo 原生）、有沒有發布、轉址

        :return: list of str，說明；結果直接改在 values
        """
        Rule = self.env['woow.website.auth.rule']
        if path == '/':
            path = website.homepage_url or '/'
        elif self.env['ir.http']._woow_routing_rule_for(website, path) is not None:
            return []  # 由模組的網頁路由處理，沒有頁面可見性
        designer = user._has_group(_DESIGNER_GROUP)
        page = Rule._get_served_page(website, path)
        if page and (page.is_visible or designer):
            if not page.visibility or designer:
                return []
            label = dict(page._fields['visibility']._description_selection(self.env))[page.visibility]
            if page.visibility == 'password':
                values['result'] = 'password'
            elif user._is_public() if page.visibility == 'connected' \
                    else set(page.groups_id.ids).isdisjoint(user._get_group_ids()):
                values['result'] = 'forbidden'
            else:
                return []
            return [_('The rules let this person through, but the page properties also set the visibility '
                      'to "%s". Both apply.', label)]
        if path == '/' or self.env['ir.http']._woow_routing_rule_for(website, path) is not None:
            return []
        similar = self.env['website.page'].sudo().search(
            [('url', '=ilike', escape_psql(path))] + website.website_domain(), limit=1) if not page else page
        rewrite = self.env['website.rewrite'].sudo().search([
            ('redirect_type', 'in', ('301', '302')), ('url_from', 'in', (path, path + '/')),
        ] + website.website_domain(), limit=1)
        if not page and similar or rewrite:
            values.update(result='redirect', redirect_url=similar.url if similar and not page else rewrite.url_to)
            return [_('The website itself redirects this address. Test the new address too.')]
        values['result'] = 'not_found'
        return [_('There is currently no published page at this address.')]

    def _get_rule_name(self, rule):
        return self.env['woow.website.auth.rule'].sudo().browse(rule['id']).name

    def _get_never_reason(self, website, path, route, rules):
        """這個網址永遠不會經過規則的原因；會經過則回 False

        順序和真正的請求相同：模組檔案、路由、附件，最後才是頁面。
        """
        if root.get_static_file(path):
            return _('Rules never apply to this address: it is a file that belongs to a module.')
        if route is None:
            attachment = self.env['ir.attachment'].sudo()._get_serve_attachment(path)
            if attachment.store_fname or attachment.db_datas:
                return _('Rules never apply to this address: it is an image or an attachment.')
        if path.startswith(_BYPASS_PREFIXES) and not rules:
            return _('Rules never apply to this address: it belongs to the login page, assets, '
                     'sitemap or another address that is always left open.')
        if route is not None and not route.endpoint.routing.get('website'):
            return _('Rules never apply to this address: it is not a website page (backend or API). '
                     'It has its own access control.')
        return False

    def _get_notes(self, website, path, rules):
        """和結果有關、管理員容易忽略的事"""
        notes = []
        Rule = self.env['woow.website.auth.rule']
        matched = {rule['id'] for rule in rules}
        for rule in Rule.sudo()._get_active_rules(website.id):
            prefix = rule['path_prefix'] or rule['page_url']
            if rule['id'] not in matched and prefix and path_under_prefix(path.lower(), prefix.lower()) \
                    and not path_under_prefix(path, prefix):
                notes.append(_('Rule "%(rule)s" is not applied: its address "%(prefix)s" differs in '
                               'upper/lower case.', rule=self._get_rule_name(rule), prefix=prefix))
        home = website.homepage_url
        if path == '/' and home and home != '/':
            notes.append(_('The homepage of this website is set to %s; rules for that address apply too.', home))
        if path == '/':
            notes += [
                _('Rule "%s" is not applied to the homepage yet. Open the rule to confirm it.',
                  self._get_rule_name(rule))
                for rule in Rule.sudo()._get_active_rules(website.id) if rule['homepage_pending']]
        for rule in Rule.sudo().browse(matched):
            if rule.visibility_warning:
                notes.append(rule.visibility_warning)
        return notes

