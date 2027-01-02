# -*- coding: utf-8 -*-
"""英文原文＋繁體中文翻譯：後台標籤、錯誤訊息與前台存取受限頁"""

from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install', 'woow_website_auth')
class TestTranslations(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for lang in ('en_US', 'zh_TW'):
            cls.env['res.lang']._activate_lang(lang)
        cls.env['ir.module.module']._load_module_terms(['woow_website_auth'], ['zh_TW'])

    def test_backend_labels(self):
        for lang, label, option in [('en_US', 'Page Type', 'Dynamic Page'), ('zh_TW', '頁面類型', '動態頁面')]:
            field = self.env['woow.website.auth.rule'].with_context(lang=lang).fields_get(['page_type'])['page_type']
            self.assertEqual(field['string'], label)
            self.assertEqual(dict(field['selection'])['dynamic'], option)

    def test_app_list_texts(self):
        # Odoo 匯出翻譯時不會帶出這三項，重新產生翻譯檔時容易漏掉
        module = self.env.ref('base.module_woow_website_auth')
        for lang, name, summary, description in [
                ('en_US', 'Woow Website Auth', 'Centralized access control', 'Centralized access control'),
                ('zh_TW', 'Woow 網站存取控制', '網站頁面統一存取控制', '會員')]:
            texts = module.with_context(lang=lang)
            self.assertEqual(texts.shortdesc, name)
            self.assertIn(summary, texts.summary)
            self.assertIn(description, texts.description)

    def test_validation_message(self):
        for lang, text in [('en_US', 'URL prefix must start with /.'), ('zh_TW', 'URL 前綴必須以「/」開頭。')]:
            with self.assertRaisesRegex(ValidationError, text):
                self.env['woow.website.auth.rule'].with_context(lang=lang).create({
                    'name': 'x', 'page_type': 'dynamic', 'path_prefix': 'shop'})

    def test_access_denied_page_follows_visitor_language(self):
        website = self.env['website'].search([], limit=1)
        en, zh = self.env.ref('base.lang_en'), self.env.ref('base.lang_zh_TW')
        website.write({'language_ids': [(6, 0, (en | zh).ids)], 'default_lang_id': en.id})
        for prefix, shown, hidden in [('', 'Access Restricted', '存取受限'),
                                      ('/' + zh.url_code, '存取受限', 'Access Restricted')]:
            page = self.url_open(prefix + '/website/access-denied')
            self.assertEqual(page.status_code, 200)
            self.assertIn(shown, page.text)
            self.assertNotIn(hidden, page.text)
