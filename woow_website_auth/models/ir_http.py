# -*- coding: utf-8 -*-
"""前台頁面攔截引擎

繼承 ir.http，依照 woow.website.auth.rule 規則判斷，對未通過驗證的用戶執行
相應的拒絕行為：

- 動態規則：_frontend_pre_dispatch 階段，比對 URL prefix。
- 靜態規則（18.0.1.4.0 起）：_serve_page 階段，比對「頁面網址＋網站」，
  同網址的通用頁與網站專屬頁都算；同網址有多條規則時全部都要通過。
  website.page 的 visibility 仍同步，當第二道。

比對規則（18.0.1.3.1 起）：

1. 候選路徑 = 本次請求路徑，加上「命中 endpoint 的所有註冊路由」的靜態部分
   （第一個 ``<`` 之前）。同一個 controller 方法以多個路由註冊時
   （例如 website_event 的 ``/event``、``/events``、``/events/page/<int:page>``），
   只要任一別名落在規則前綴內，整個 endpoint 都套用該規則。
2. 前綴比對有邊界：``/app`` 只匹配 ``/app`` 與 ``/app/...``，不匹配 ``/application``。
3. **每一條候選路徑各自**取最長前綴的規則（前綴長度相同時才依 sequence、id 決定）。
   最長前綴只在「同一條路徑」的規則之間比較：較窄的規則可以放寬它真正涵蓋的
   路徑，但不能透過別名放寬別的路徑。
4. 各候選路徑選出的規則**全部都要通過**才放行（fail closed）；任一條拒絕就依
   那條規則的 deny_action 處理，請求路徑本身選出的規則優先。
   例：``/event``（Silver）＋``/event/page``（已登入）時，``/event`` 與 ``/events``
   都要 Silver。
5. 未知的 auth_mode／deny_action 一律拒絕（fail closed）。

閘門、導向迴圈檢查、搜尋／sitemap 過濾共用 _woow_find_rules 與 _woow_rule_allows。
"""

import logging
import re
from urllib.parse import quote, unquote, urlsplit

import werkzeug
import werkzeug.exceptions
import werkzeug.routing
from werkzeug.urls import url_parse

from odoo import models
from odoo.addons.base.models.ir_http import IrHttp as BaseIrHttp
from odoo.http import request

_logger = logging.getLogger(__name__)

# 不應被攔截的路徑前綴（後台、靜態資源、SEO、登入頁等）
# 注意：落在這些前綴下的規則永遠不會生效，規則存檔時會被拒絕
# （見 woow.website.auth.rule._check_path_prefix）。
_BYPASS_PREFIXES = (
    '/web/',
    '/website/translations',
    '/website/action/',
    '/web/static/',
    '/web/assets/',
    '/web/content/',
    '/web/image/',
    '/website/access-denied',
    '/sitemap',
    '/_service_worker',
)

# request 上暫存本次命中的 werkzeug Rule（由 _pre_dispatch 設定）
_ROUTING_RULE_ATTR = '_woow_website_auth_routing_rule'

# request 上的旗標：閘門已決定回 403，核心正在產生錯誤頁
_DENIED_ATTR = '_woow_website_auth_denied'

_DESIGNER_GROUP = 'website.group_website_designer'

_MULTI_SLASH_RE = re.compile(r'/{2,}')


def normalize_prefix(prefix):
    """將規則前綴正規化：去頭尾空白、去尾端斜線；只剩斜線時視為 ``/``

    :param prefix: str 或 False
    :return: str（可能為空字串，代表沒有前綴）
    """
    if not prefix:
        return ''
    prefix = prefix.strip()
    if not prefix:
        return ''
    return prefix.rstrip('/') or '/'


def normalize_path(path):
    """將請求路徑正規化：合併連續斜線，非根路徑去掉尾端斜線"""
    if not path:
        return '/'
    path = _MULTI_SLASH_RE.sub('/', path)
    return path.rstrip('/') or '/'


def local_redirect_url(url):
    """自訂導向網址實際會送出的樣子，和 ``request.redirect(local=True)`` 相同

    只留站內路徑：相對網址補 ``/``，網域去掉。
    """
    return '/' + url_parse(url or '/').replace(scheme='', netloc='').to_url().lstrip('/\\')


def path_under_prefix(path, prefix):
    """邊界感知比對：path 等於 prefix，或位於 prefix + '/' 之下"""
    if not prefix:
        return False
    return path == prefix or path.startswith(prefix + '/')


def route_static_prefix(route):
    """取得路由字串在第一個 ``<`` 之前的靜態部分（已正規化）

    ``/event/page/<int:page>`` → ``/event/page``；``/events`` → ``/events``；
    ``/<path:page>`` → ``/``。
    """
    static = (route or '').split('<', 1)[0]
    return normalize_path(static)


def candidate_paths(path, routing_rule=None):
    """組出用來比對規則的候選路徑

    :param path: 本次請求路徑
    :param routing_rule: 命中的 werkzeug Rule（可為 None，例如 fallback 的
        website.page 或 404）；會讀取 ``rule.endpoint.routing['routes']``
    :return: list of str（去重、保持順序）
    """
    paths = [normalize_path(path)]
    endpoint = getattr(routing_rule, 'endpoint', None)
    routing = getattr(endpoint, 'routing', None) or {}
    routes = routing.get('routes') or []
    if isinstance(routes, str):
        routes = [routes]
    # werkzeug Rule 本身的路由字串（保險：routes 沒列到時也納入）
    rule_str = getattr(routing_rule, 'rule', None)
    if isinstance(rule_str, str):
        routes = list(routes) + [rule_str]
    for route in routes:
        static = route_static_prefix(route)
        if static not in paths:
            paths.append(static)
    return paths


def match_rule(rules, path):
    """找出涵蓋「單一路徑」的規則：最長前綴優先

    長度相同時取 rules 中較前面的（rules 已依 sequence, id 排序）。

    :param rules: list of dict（來自 _get_active_rules）
    :param path: str，已正規化的路徑
    :return: dict 或 None
    """
    best = None
    best_len = -1
    for rule in rules:
        prefix = normalize_prefix(rule.get('path_prefix'))
        if not prefix or len(prefix) <= best_len:
            continue
        if path_under_prefix(path, prefix):
            best = rule
            best_len = len(prefix)
    return best


def applicable_rules(rules, paths):
    """每條候選路徑各自選出最長前綴的規則，去重後依候選順序回傳

    第一條候選路徑是請求路徑本身，所以它選出的規則排在最前面。
    呼叫端必須要求使用者**全部通過**（見模組說明第 4 點）。

    :param rules: list of dict（來自 _get_active_rules）
    :param paths: 候選路徑 list（candidate_paths 的結果）
    :return: list of dict
    """
    result = []
    seen = set()
    for path in paths:
        rule = match_rule(rules, path)
        if rule is None:
            continue
        key = rule.get('id') or id(rule)
        if key in seen:
            continue
        seen.add(key)
        result.append(rule)
    return result


def page_rules(rules, url):
    """找出涵蓋 website.page 網址的所有靜態規則；呼叫端必須要求使用者**全部通過**

    :param rules: list of dict（來自 _get_active_rules，已限定網站）
    :param url: str，website.page.url（和核心一樣做完全相等比對）
    :return: list of dict（依 sequence, id 排序）
    """
    return [rule for rule in rules if url and rule.get('page_url') == url]


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @classmethod
    def _pre_dispatch(cls, rule, args):
        """記下本次命中的路由，讓 _frontend_pre_dispatch 能比對 endpoint 的所有別名"""
        setattr(request, _ROUTING_RULE_ATTR, rule)
        super()._pre_dispatch(rule, args)

    @classmethod
    def _frontend_pre_dispatch(cls):
        """在前台請求分派前，攔截受保護的動態頁面

        以請求路徑＋命中 endpoint 的所有路由別名比對，每條各取最長前綴的規則；
        所有選出的規則都要通過，任一條不通過則依該規則的 deny_action 處理。
        """
        super()._frontend_pre_dispatch()
        if getattr(request, _DENIED_ATTR, False):
            # 閘門已經回 403，這次是核心為了產生錯誤頁再呼叫一次（內容由 _serve_page 擋住）
            return
        path = request.httprequest.path
        cls._woow_gate(path, candidate_paths(path, getattr(request, _ROUTING_RULE_ATTR, None)))

    @classmethod
    def _serve_page(cls):
        """算繪 website.page 之前先過規則

        首頁設定（homepage_url）會在這之前把路徑換成實際的頁面網址，所以動態規則
        也用換過的路徑再比一次。
        """
        if getattr(request, _DENIED_ATTR, False):
            raise werkzeug.exceptions.Forbidden()
        path = request.httprequest.path
        routing_rule = getattr(request, _ROUTING_RULE_ATTR, None)
        cls._woow_gate(path, candidate_paths(path), page_url=path,
                       as_homepage=getattr(routing_rule, 'rule', None) == '/')
        return super()._serve_page()

    @classmethod
    def _woow_gate(cls, path, paths, page_url=None, as_homepage=False):
        """套用規則：任一條不通過就依該規則的 deny_action 中止請求"""
        for rule in cls._woow_find_rules(request.website, paths, page_url, as_homepage):
            if not cls._check_auth(rule):
                cls._deny_access(rule, path)

    @classmethod
    def _woow_find_rules(cls, website, paths, page_url=None, as_homepage=False):
        """找出 website 要套用的規則（list of dict，請求路徑的規則在前）

        :param paths: 候選路徑；第一條是請求路徑，落在不攔截路徑下時不比對動態規則
        :param page_url: 會以這個網址查 website.page 時才給，用來比對靜態規則
        :param as_homepage: 頁面是從網站首頁（/）進來的；管理員還沒確認要套用到
            首頁的規則（homepage_pending）不算
        """
        rules = website.env['woow.website.auth.rule']._get_active_rules(website.id)
        found = [] if paths[0].startswith(_BYPASS_PREFIXES) else applicable_rules(rules, paths)
        found = found + page_rules(rules, page_url)
        if as_homepage:
            found = [rule for rule in found if not rule.get('homepage_pending')]
        return found

    @classmethod
    def _woow_check_url(cls, website, user, path, as_homepage=False):
        """唯讀：user 在 website 開 path 時會套用哪些規則、被哪一條擋下

        和真正的請求走同樣的順序：先查路由，沒有路由才是 website.page；
        首頁會換成網站設定的 homepage_url。

        :return: (rules, 第一條會拒絕的規則或 None)
        """
        path = normalize_path(path)
        home = path == '/' and normalize_path(website._get_cached('homepage_url') or '/')
        routing_rule = cls._woow_routing_rule_for(website, path)
        if routing_rule is not None and not routing_rule.endpoint.routing.get('website'):
            return [], None  # 非網頁路由（後台、API）不經過閘門
        is_page = routing_rule is None or home == '/'
        rules = cls._woow_find_rules(
            website, candidate_paths(path, routing_rule), path if is_page else None,
            as_homepage=is_page and (as_homepage or home == '/'))
        if home and home != '/':
            ids = {rule.get('id') for rule in rules}
            rules = rules + [rule for rule in cls._woow_check_url(website, user, home, as_homepage=True)[0]
                             if rule.get('id') not in ids]
        denying = next((rule for rule in rules if not cls._woow_rule_allows(rule, user)), None)
        return rules, denying

    @classmethod
    def _woow_routing_map(cls, website):
        """website 的路由表（含該網站的 308／404 改寫）

        核心用參數 key 存快取，內容卻依 request.website_routing 產生；查別的網站時
        要先換成那個網站，不然會把不對的路由表存進它的快取。沒有 request 時核心
        不套用改寫，所以只放在目前的交易裡，不寫進共用快取。
        """
        IrHttp = website.env['ir.http']
        if not request:
            cache = website.env.cr.cache
            if _ROUTING_RULE_ATTR not in cache:
                cache[_ROUTING_RULE_ATTR] = BaseIrHttp.routing_map.__cache__.method(IrHttp)
            return cache[_ROUTING_RULE_ATTR]
        missing = object()
        current = getattr(request, 'website_routing', missing)
        request.website_routing = website.id
        try:
            return IrHttp.routing_map(key=website.id)
        finally:
            if current is missing:
                del request.website_routing
            else:
                request.website_routing = current

    @classmethod
    def _woow_routing_rule_for(cls, website, path, follow=True):
        """查出 path 會命中的 werkzeug Rule（只讀路由表，無副作用；查不到回 None）"""
        try:
            adapter = cls._woow_routing_map(website).bind('')
            rule, _args = adapter.match(path_info=path, method='GET', return_rule=True)
            return rule
        except werkzeug.routing.RequestRedirect as redirect:
            # 網站的 308 改寫：看改寫後的路由
            return cls._woow_routing_rule_for(
                website, unquote(urlsplit(redirect.new_url).path), follow=False) if follow else None
        except werkzeug.exceptions.HTTPException:
            # NotFound／MethodNotAllowed：退回只看字面路徑
            return None
        except Exception:  # noqa: BLE001 — 路由轉換器出錯時不影響導向判斷
            _logger.debug('woow_website_auth: cannot match %s', path, exc_info=True)
            return None

    @classmethod
    def _check_auth(cls, rule):
        """檢查當前用戶是否通過規則的驗證

        :param rule: dict，規則資料（來自 _get_active_rules cache）
        :return: True 表示通過，False 表示不通過
        """
        return cls._woow_rule_allows(rule, request.env.user)

    @classmethod
    def _woow_rule_allows(cls, rule, user):
        """判斷 user 是否通過 rule；未知 auth_mode 一律拒絕（fail closed）"""
        auth_mode = rule.get('auth_mode')

        if rule.get('page_url') and user._has_group(_DESIGNER_GROUP):
            # 網站設計者要能編輯靜態頁（和核心 _handle_visibility 一致）
            return True

        if auth_mode == 'signed_in':
            # 任何已登入用戶即可通過
            return not user._is_public()

        if auth_mode in ('group', 'multi_group'):
            # 未登入直接拒絕；任一 group 命中即通過。用 id 比對，後台手動建立、
            # 沒有 external id 的群組也能用
            return not user._is_public() and not set(
                rule.get('group_ids') or []).isdisjoint(user._get_group_ids())

        # 未知的 auth_mode：安全起見拒絕
        _logger.warning(
            'woow_website_auth: unknown auth_mode %r for rule %s, denying access',
            auth_mode, rule.get('id'),
        )
        return False

    @classmethod
    def _deny_access(cls, rule, path):
        """依據規則的 deny_action 執行拒絕行為

        :param rule: dict，規則資料
        :param path: str，當前請求路徑
        :raises werkzeug.exceptions.Forbidden: 作為未知 deny_action 的安全 fallback
        """
        url = cls._woow_deny_url(
            request.website, rule, request.env.user, cls._woow_return_url(path))
        if url:
            raise werkzeug.exceptions.HTTPException(response=request.redirect(url, local=True))
        setattr(request, _DENIED_ATTR, True)
        raise werkzeug.exceptions.Forbidden()

    @classmethod
    def _get_exception_code_values(cls, exception):
        """規則回的 403 不是程式錯誤，debug 模式也不顯示 traceback"""
        code, values = super()._get_exception_code_values(exception)
        if getattr(request, _DENIED_ATTR, False) and isinstance(exception, werkzeug.exceptions.Forbidden):
            values['traceback'] = ''
        return code, values

    @classmethod
    def _woow_return_url(cls, path):
        """登入後要回到的站內網址：一定以單一 / 開頭；GET 才帶查詢字串"""
        url = '/' + quote(path.lstrip('/\\'))
        query = request.httprequest.query_string
        if query and request.httprequest.method in ('GET', 'HEAD'):
            url += '?' + query.decode('utf-8', 'replace')
        return url

    @classmethod
    def _woow_deny_url(cls, website, rule, user, return_url):
        """唯讀：被 rule 拒絕的 user 會導向哪裡；None 代表顯示 403"""
        deny_action = rule.get('deny_action')

        if deny_action == 'redirect_login':
            if not user._is_public():
                # 用戶已登入但無權限 → 導向存取拒絕頁面，避免重定向循環
                return '/website/access-denied'
            # 未登入 → 導向登入頁，帶 redirect 參數以便登入後返回原網址
            return '/web/login?redirect=%s' % quote(return_url)

        if deny_action == 'redirect_custom':
            redirect_url = local_redirect_url(rule.get('redirect_url'))
            if cls._woow_redirect_loops(website, redirect_url, user):
                # 防止迴圈：導向目標本身也會被（同一條或另一條）規則拒絕 → 直接 403
                _logger.warning(
                    'woow_website_auth: redirect loop detected for rule %s '
                    '(path=%s, redirect=%s), returning 403',
                    rule.get('id'), return_url.split('?')[0], redirect_url,
                )
                return None
            return redirect_url

        if deny_action != 'render_403':
            # 未知的 deny_action：安全 fallback，阻止存取
            _logger.warning(
                'woow_website_auth: unknown deny_action %r for rule %s, denying access',
                deny_action, rule.get('id'),
            )
        return None

    @classmethod
    def _woow_redirect_loops(cls, website, redirect_url, user):
        """導向目標是否會再被規則拒絕（同一條規則或另一條規則）

        只看導向目標的路徑部分（去掉 scheme／host／query／fragment／語言前綴），
        並和一般請求一樣納入目標 endpoint 的所有路由別名。
        """
        target = urlsplit(local_redirect_url(redirect_url)).path
        target = website.env['woow.website.auth.rule']._strip_lang(unquote(target), website)
        return cls._woow_check_url(website, user, target)[1] is not None
