# -*- coding: utf-8 -*-
{
    'name': 'Woow Website Auth',
    'version': '18.0.1.4.1',
    'category': 'Website',
    'summary': 'Centralized access control for website pages',
    'description': """
        Centralized access control for the dynamic and static pages of membership websites.
        Administrators manage the access rules of all pages from the backend.
    """,
    'author': 'WoowTech',
    'website': 'https://www.woowtech.com',
    'license': 'LGPL-3',
    'depends': ['website'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'views/website_auth_test_views.xml',
        'views/website_auth_rule_views.xml',
        'views/access_denied.xml',
        'views/menu.xml',
    ],
    'uninstall_hook': 'uninstall_hook',
    'installable': True,
    'application': False,
    'auto_install': False,
}
