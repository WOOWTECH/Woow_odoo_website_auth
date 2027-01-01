# -*- coding: utf-8 -*-
"""網站頁面與規則的共用建立函式"""

from urllib.parse import parse_qs, urlsplit

from odoo.tests import HttpCase, new_test_user


class PageRuleCase(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Rule = cls.env['woow.website.auth.rule']
        cls.Rule.search([]).write({'active': False})
        cls.website = cls.env['website'].search([], limit=1)
        cls.silver = cls.env.ref('woow_website_auth.group_member_silver')
        cls.portal = new_test_user(cls.env, 'wauth_pg_portal', groups='base.group_portal')
        cls.silver_user = new_test_user(
            cls.env, 'wauth_pg_silver', groups='base.group_portal,woow_website_auth.group_member_silver')
        cls.designer = new_test_user(
            cls.env, 'wauth_pg_designer', groups='base.group_user,website.group_website_designer')
        cls.generic = cls._page('/wa-page', 'WAGENERIC')

    @classmethod
    def _page(cls, url, marker, website=None, key=None, **kw):
        key = key or 'website.wa_%s' % marker.lower()
        view = cls.env['ir.ui.view'].create({
            'name': marker, 'type': 'qweb', 'key': key, 'website_id': website and website.id,
            'arch': '<t t-name="%s"><t t-call="website.layout"><div id="wrap">%s</div></t></t>' % (key, marker),
        })
        return cls.env['website.page'].create(dict({
            'url': url, 'view_id': view.id, 'is_published': True, 'website_id': website and website.id}, **kw))

    def _dyn(self, prefix, **kw):
        return self.Rule.create(dict({'name': prefix, 'page_type': 'dynamic', 'path_prefix': prefix}, **kw))

    def _static(self, page, **kw):
        return self.Rule.create(dict({
            'name': page.url, 'page_type': 'static', 'website_page_id': page.id}, **kw))

    def _get(self, url, **kw):
        return self.url_open(url, allow_redirects=False, **kw)

    def assertLogin(self, res, target):
        self.assertEqual(res.status_code, 303)
        loc = urlsplit(res.headers['Location'])
        self.assertEqual(loc.path, '/web/login')
        self.assertEqual(parse_qs(loc.query)['redirect'], [target])

    def assertRedirect(self, res, path):
        self.assertEqual(
            (res.status_code, urlsplit(res.headers.get('Location', '')).path), (303, path))
