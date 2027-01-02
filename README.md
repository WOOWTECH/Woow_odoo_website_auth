<p align="center">
  <img src="woow_website_auth/static/description/icon.png" alt="Woow Website Auth" width="120"/>
</p>

<h1 align="center">Woow Website Auth</h1>

<p align="center">
  <strong>Unified Website Page Access Control for Odoo 18 Community</strong><br/>
  Centralized auth rules for dynamic and static page protection with membership group hierarchy
</p>

<p align="center">
  <a href="#overview">Overview</a> &bull;
  <a href="#features">Features</a> &bull;
  <a href="#architecture">Architecture</a> &bull;
  <a href="#module-structure">Module Structure</a> &bull;
  <a href="#screenshots">Screenshots</a> &bull;
  <a href="#installation">Installation</a> &bull;
  <a href="#configuration">Configuration</a> &bull;
  <a href="#security">Security</a> &bull;
  <a href="#testing">Testing</a> &bull;
  <a href="README_zh-TW.md">中文文件</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Odoo-18.0-714B67?style=for-the-badge&logo=odoo&logoColor=white" alt="Odoo 18.0"/>
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.10+"/>
  <img src="https://img.shields.io/badge/License-LGPL--3-blue?style=for-the-badge" alt="LGPL-3"/>
  <img src="https://img.shields.io/badge/PostgreSQL-13+-336791?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL 13+"/>
  <img src="https://img.shields.io/badge/Tests-25%20passing-success?style=for-the-badge" alt="25 Tests Passing"/>
</p>

---

## Overview

**woow_website_auth** is an Odoo 18 module that provides centralized management of website page access control. Administrators can create auth rules to protect both dynamic (URL prefix-based) and static (`website.page`) pages from unauthorized access. Rules are evaluated on every frontend request via `ir.http._frontend_pre_dispatch()`. Since 18.0.1.3.1 the matched controller's route aliases are checked too, each path picks its longest matching prefix (sequence only breaks ties) and all picked rules must pass — see [Rule Matching](#rule-matching).

The module also introduces a membership group hierarchy (Silver Member, Gold Member) with chained inheritance, and provides a partner-level API for upgrading and downgrading user membership tiers programmatically. All active rules are cached per `website_id` using Odoo's `ormcache` for high-performance request interception with zero database overhead on every page load.

### Why This Module?

| Challenge | Solution |
|-----------|----------|
| No centralized page access control in Odoo Community | Unified auth rule management under Website > Configuration > Auth Rules |
| Dynamic pages (URLs) cannot be protected without custom code | URL prefix matching intercepts any dynamic route (e.g., `/appointment`, `/blog`), including the other routes registered for the same controller (e.g., `/event` also covers `/events`) |
| Static pages require manual visibility editing per page | Static rules protect the page address directly and also sync the visibility setting of the `website.page` record |
| Only simple login-required checks are available | Three auth modes: `signed_in`, `group`, and `multi_group` |
| No flexible deny behavior | Three deny actions: redirect to login, redirect to custom URL, or render 403 |
| Membership tiers require complex group management | Chained group hierarchy (Gold implies Silver implies Portal) with one-click upgrade/downgrade |
| Rule evaluation hits database on every request | `ormcache` per `website_id` with automatic cache invalidation on CRUD operations |

---

## Features

### Core Capabilities

- **Dynamic Page Protection** -- Match frontend URLs by prefix (e.g., `/appointment`, `/blog`, `/shop/premium`) and intercept unauthorized access before the page is rendered.
- **Static Page Protection** -- Protect a page by its address and website, with the same deny actions as dynamic rules. The `website.page` visibility setting is kept in sync as a second check.
- **Three Auth Modes** -- `signed_in` (any logged-in user), `group` (specific user group), `multi_group` (any of multiple groups).
- **Three Deny Actions** -- `redirect_login` (303 to `/web/login`; after signing in the visitor returns to the full original address), `redirect_custom` (303 to a custom URL), `render_403` (403 Forbidden page).
- **Longest Prefix Wins** -- The most specific prefix decides; drag-and-drop order only breaks ties. See [Rule Matching](#rule-matching).
- **Test a URL** -- Enter an address, a person (visitor or a specific user) and a website to see whether it is allowed (including the page's own visibility), where it redirects, and which rule decides. Read-only; for rule managers only.
- **Filtered Listings** -- Website search, autocomplete, `/pages` and `/sitemap.xml` leave out pages the current visitor may not open.
- **Multi-Website Support** -- Rules can be scoped to a specific website or applied globally across all websites.

### Performance & Caching

- **ormcache** -- Active rules are cached per `website_id`, eliminating database queries on every frontend request.
- **Automatic Cache Invalidation** -- Cache is cleared on `create()`, `write()`, and `unlink()` operations.
- **Dict-Based Cache Values** -- Rules are stored as plain dictionaries (not recordsets) to avoid ORM cache issues.

### Membership System

- **Group Hierarchy** -- Gold Member implies Silver Member implies Portal User.
- **Partner Upgrade/Downgrade API** -- `action_upgrade_to_silver()`, `action_upgrade_to_gold()`, `action_downgrade_to_portal()` methods on `res.partner`.
- **Graceful Skip** -- Partners without linked user accounts are silently skipped during upgrade/downgrade operations.

### Static Page Sync

- **Lifecycle** -- Creating or updating a rule syncs visibility to `website.page`. Deactivating or deleting the rule, choosing another page or changing the page type restores the previous page to public.
- **Manual Settings Are Kept** -- If somebody set a visibility on the page by hand, the rule neither overwrites nor removes it; the visitor must then pass both (rule first). If the page is set to Public by hand, the rule still decides. The list and form warn about such conflicts.
- **Shared Pages** -- A rule limited to one website does not change the visibility of a page shared by several websites; the rule itself protects that website.
- **Visibility Mapping** -- `signed_in` maps to `connected`, `group` maps to `restricted_group` with the specified `groups_id`.

---

## Architecture

### High-Level Flow

```
┌─────────────┐     ┌──────────────────┐     ┌──────────────────────┐
│   Visitor    │────>│   Odoo Website   │────>│  woow_website_auth   │
│  (Browser)   │<────│  (ir.http)       │<────│  (Auth Rules Engine) │
└─────────────┘     └──────────────────┘     └──────────────────────┘
     Request       _frontend_pre_dispatch()    _get_active_rules()
     Response       Match URL prefix           _check_auth()
                    Deny or Pass               _deny_access()
```

### Request Interception Flow

```mermaid
flowchart TD
    A[Frontend Request] --> B{_frontend_pre_dispatch}
    B --> C[Get cached rules for website_id]
    C --> D{Match URL prefix?}
    D -->|No match| E[Pass through]
    D -->|Match found| F{Check auth mode}
    F -->|signed_in| G{User logged in?}
    F -->|group| H{User in group?}
    F -->|multi_group| I{User in any group?}
    G -->|Yes| E
    G -->|No| J[Deny action]
    H -->|Yes| E
    H -->|No| J
    I -->|Yes| E
    I -->|No| J
    J -->|redirect_login| K[303 → /web/login]
    J -->|redirect_custom| L[303 → custom URL]
    J -->|render_403| M[403 Forbidden]
```

### Class Diagram

```mermaid
classDiagram
    class WoowWebsiteAuthRule {
        +String name
        +Integer sequence
        +Boolean active
        +Many2one website_id
        +Selection page_type
        +Char path_prefix
        +Many2one website_page_id
        +Selection auth_mode
        +Many2one group_id
        +Many2many group_ids
        +Char display_path
        +Selection deny_action
        +Char redirect_url
        +create()
        +write()
        +unlink()
        +_sync_website_pages()
        +_get_active_rules()
        +_clear_rule_cache()
    }
    class IrHttp {
        +_frontend_pre_dispatch()
        +_serve_page()
        +_check_auth()
        +_deny_access()
    }
    class ResPartner {
        +action_upgrade_to_silver()
        +action_upgrade_to_gold()
        +action_downgrade_to_portal()
    }
    WoowWebsiteAuthRule --> IrHttp : cached rules
    ResPartner --> WoowWebsiteAuthRule : membership groups
```

### Membership Group Hierarchy

```mermaid
graph TD
    A[Gold Member] -->|implies| B[Silver Member]
    B -->|implies| C[Portal User]
```

---

## Module Structure

```
woow_website_auth/
├── __init__.py                          # Module root init
├── __manifest__.py                      # Module manifest
├── models/
│   ├── __init__.py                      # Models init
│   ├── ir_http.py                       # Frontend interception engine
│   │                                    #   _frontend_pre_dispatch() override,
│   │                                    #   _serve_page(), _check_auth(), _deny_access()
│   ├── website.py                       # Filters search results and the sitemap
│   ├── website_page.py                  # Filters page search; page menu shows the website
│   ├── website_auth_test.py             # "Test a URL" dialog
│   ├── res_partner.py                   # Membership upgrade/downgrade API
│   │                                    #   action_upgrade_to_silver(),
│   │                                    #   action_upgrade_to_gold(),
│   │                                    #   action_downgrade_to_portal()
│   └── website_auth_rule.py             # Core rule model with CRUD overrides,
│                                        #   static page sync, ormcache,
│                                        #   onchange handlers
├── security/
│   ├── ir.model.access.csv              # ACL: System Admin + Website Designer
│   └── security.xml                     # Membership groups (Silver, Gold)
│                                        #   with chained implied_ids
├── static/
│   └── description/
│       └── icon.png                     # Module icon
└── views/
    ├── menu.xml                         # Website > Configuration > Auth Rules
    └── website_auth_rule_views.xml      # List view (with sequence handle)
                                         #   + Form view (dynamic field visibility)
```

---

## Screenshots

### Auth Rules List View

<p align="center">
  <img src="docs/screenshots/01_auth_rules_list.png" alt="Auth Rules List" width="800"/>
</p>
<p align="center"><em>Auth Rules list view with sequence handles for drag-and-drop reordering</em></p>

### Dynamic Rule Form View

<p align="center">
  <img src="docs/screenshots/02_auth_rule_form_dynamic.png" alt="Dynamic Rule Form" width="800"/>
</p>
<p align="center"><em>Dynamic page rule configuration with URL prefix, auth mode, and deny action settings</em></p>

### New Auth Rule Form

<p align="center">
  <img src="docs/screenshots/03_auth_rule_form_new.png" alt="New Auth Rule Form" width="800"/>
</p>
<p align="center"><em>Creating a new auth rule with page type selection and auth mode configuration</em></p>

### Website Application

<p align="center">
  <img src="docs/screenshots/04_website_app.png" alt="Website App" width="800"/>
</p>
<p align="center"><em>Odoo Website application with Auth Rules accessible from the Configuration menu</em></p>

### Login Redirect

<p align="center">
  <img src="docs/screenshots/05_login_redirect.png" alt="Login Redirect" width="800"/>
</p>
<p align="center"><em>Unauthenticated users are redirected to the login page with a redirect parameter</em></p>

### Unauthenticated Redirect

<p align="center">
  <img src="docs/screenshots/06_unauthenticated_redirect.png" alt="Unauthenticated Redirect" width="800"/>
</p>
<p align="center"><em>Redirect behavior for unauthenticated visitors attempting to access protected pages</em></p>

---

## Installation

### Prerequisites

- **Odoo 18.0** (Community or Enterprise)
- **PostgreSQL 13+**
- **Python 3.10+**
- **Docker / Podman** (recommended for containerized deployment)

### Standard Odoo Installation

1. **Clone the repository** into your Odoo addons directory:

   ```bash
   cd /path/to/odoo/addons
   git clone https://github.com/WOOWTECH/Woow_odoo_website_auth.git
   ```

2. **Add to addons path** in your Odoo configuration file (`odoo.conf`):

   ```ini
   addons_path = /path/to/odoo/addons,/path/to/odoo/addons/Woow_odoo_website_auth
   ```

3. **Update the module list** in Odoo:

   - Navigate to **Apps** and click **Update Apps List**
   - Search for **"Woow Website Auth"**
   - Click **Install**

4. **Ensure dependencies** are installed:

   - The `website` module must be installed (Odoo's built-in Website module)

### Docker / Podman Deployment

A ready-to-use container setup is provided in the `podman_docker_app/odoo-websiteauth/` directory.

1. **Start the containers:**

   ```bash
   cd podman_docker_app/odoo-websiteauth/
   docker compose up -d
   # or
   podman-compose up -d
   ```

   This starts two containers:
   - `odoo-websiteauth-web` -- Odoo 18 (mapped to internal 8069)
   - `odoo-websiteauth-db` -- PostgreSQL

2. **Access Odoo** at the configured port (see `docker-compose.yml`).

3. **Module auto-mount:** The `woow_website_auth` module is automatically mounted at `/mnt/extra-addons` inside the container.

4. **Install the module** through the Odoo Apps interface as described above.

### Quick Install Script

```bash
# Use the included install script
chmod +x install.sh
./install.sh
```

---

## Configuration

After installation, configure auth rules for your website pages:

### Step 1: Access Auth Rules

Navigate to **Website > Configuration > Auth Rules**.

### Step 2: Create a New Rule

| Field | Description | Example |
|---|---|---|
| **Rule Name** (`name`) | Descriptive name for the rule. | `Protect Appointments` |
| **Sequence** (`sequence`) | Tie-breaker (lower = higher priority) when matching dynamic rules have the same prefix length; the longest prefix always wins. | `10` |
| **Active** (`active`) | Enable or disable the rule. | `True` |
| **Website** (`website_id`) | Scope to a specific website, or leave empty for **all websites** (the list shows "All websites", and the form warns when there are several). A static rule must use the website its page belongs to. | *(empty)* |

### Step 3: Choose Page Type

| Page Type | Description |
|---|---|
| **Dynamic** (`dynamic`) | Matches URLs by prefix. Use for routes like `/appointment`, `/blog`, `/shop/premium`. |
| **Static** (`static`) | Protects the address of a `website.page` record. If a website has its own copy of a shared page at the same address, the copy is covered too. |

### Step 4: Set Auth Mode

| Auth Mode | Description |
|---|---|
| **Signed In** (`signed_in`) | Any logged-in user can access the page. |
| **Group** (`group`) | Only users belonging to a specific group can access. |
| **Multi Group** (`multi_group`) | Users belonging to ANY of the selected groups can access. Dynamic pages only. |

### Step 5: Configure Deny Action

| Deny Action | Description | Additional Field |
|---|---|---|
| **Redirect to Login** (`redirect_login`) | 303 redirect to `/web/login` with a `redirect` parameter for post-login return. Signed-in users without permission go to `/website/access-denied`. | -- |
| **Redirect to Custom URL** (`redirect_custom`) | 303 redirect to a custom URL. | `redirect_url` (e.g., `/membership/upgrade`) |
| **Render 403** (`render_403`) | Show 403 Forbidden page to the user. | -- |

### Step 6: Membership Groups

The module creates two membership groups with chained inheritance:

| Group | XML ID | Implies |
|---|---|---|
| **Silver Member** | `woow_website_auth.group_member_silver` | `base.group_portal` |
| **Gold Member** | `woow_website_auth.group_member_gold` | `woow_website_auth.group_member_silver` |

Use the partner API to manage membership tiers. **The caller must be in `woow_website_auth.group_membership_manager`** (since 18.0.1.3.1). `base.group_erp_manager` (Access Rights, therefore also Settings / system administrators) implies it and `base.user_admin` is added directly. Plain `base.group_user` employees get an `AccessError`. **API / AI bot accounts (e.g. accounts used by system integrations) must be added to this group** (Settings → Users → account → "Membership Administration" → "Membership Manager"). The group implies `base.group_user`, so it cannot be given to portal users.

```python
# Upgrade a partner to Silver Member
partner.action_upgrade_to_silver()

# Upgrade a partner to Gold Member
partner.action_upgrade_to_gold()

# Downgrade a partner back to Portal
partner.action_downgrade_to_portal()
```

### Rule Matching

Since 18.0.1.3.1:

1. **Candidate paths** — the request path plus the static part (before the first `<`) of every route registered for the matched endpoint. website_event registers `/event`, `/event/page/<int:page>`, `/events` and `/events/page/<int:page>` for one handler, so a `/event` rule also gates `/events`, `/events/page/2` and `/events?search=x`. If any alias of an endpoint falls under a rule prefix, every URL of that endpoint gets the rule.
2. **Boundary-aware, case-sensitive** — `/app` matches `/app` and `/app/...`, not `/application`.
3. **Longest prefix wins, per path** — for each candidate path separately, the rule with the longest prefix covering that path is chosen; `sequence` (then id) only breaks ties. A narrower rule can loosen the paths it really covers, but it cannot loosen another path through an alias.
4. **All chosen rules must pass** — the rules chosen for the request path and for each alias are all checked; if any denies, its `deny_action` is applied (the request path's rule first). Example: with `/event` (Silver) and `/event/page` (signed in), both `/event` and `/events` require Silver; with `/event` (Silver) and `/events` (signed in), both URLs also require Silver, because they are the same endpoint.
5. **Fail closed** — an unknown `auth_mode` or `deny_action` denies access.

A legacy `/` prefix (no longer accepted on save) matches the homepage and endpoints whose routes start with a converter (their static part is `/`); it never becomes a site-wide rule.

`path_prefix` is normalised on save: the domain, the language prefix, `%XX` encoding, surrounding whitespace and a trailing `/` are removed, so an address copied from the browser works (`https://example.com/en/event/` → `/event`). If it differs from an existing page only in upper/lower case, or nothing exists under it, the form shows a hint but still saves. `/`, `?`, `#`, whitespace, `//` and prefixes under never-intercepted paths are rejected.

**Static rules** compare the page address exactly, per website. When several rules cover the same address, static or dynamic, people must meet all of them; `sequence` only decides which rule's deny action is used first. Website designers can always open static pages, because they have to edit them. The homepage follows the rules of the page or address configured as the website's homepage.

---

## Security

### Access Control

Auth rule management is restricted to two groups:

| Group | XML ID | Permissions |
|---|---|---|
| **System Admin** | `base.group_system` | Full CRUD on `woow.website.auth.rule` |
| **Website Designer** | `website.group_website_designer` | Full CRUD on `woow.website.auth.rule` |

Portal users and public users have no access to auth rule records. Attempting to read or write rules from a portal user context will raise an `AccessError`.

Website designers can disable or rewrite the gate. That is intentional (designers can already edit pages and views and are trusted internal users); if only system administrators should manage rules, remove `access_woow_website_auth_rule_designer`.

Membership actions (`action_upgrade_to_silver`, `action_upgrade_to_gold`, `action_downgrade_to_portal`) write `groups_id` with `sudo()`, so they first require `woow_website_auth.group_membership_manager`.

### Known Limitations

- **Only website pages are protected** — images, attachments, the backend and other non-page addresses (for example `/web/image/...`, `/web/content/...`, uploaded files and calendar downloads) are **not** protected by these rules, even when they are used on a protected page. Anyone who has the address can open them.
- **Not data-layer protection** — dynamic snippets placed on a public page can still show names or cover images of records whose own page is protected. Use record rules / publication flags to protect the data itself.
- **Never-intercepted paths** — `/web/`, `/web/static/`, `/web/assets/`, `/web/content/`, `/web/image/`, `/website/translations`, `/website/action/`, `/website/access-denied`, `/sitemap`, `/_service_worker`.
- **Redirect loops** — a `redirect_custom` target that would itself be denied (by the same or another rule) returns 403 instead of redirecting.
- **Renamed copies of a shared page** — when the version of one website gets a new name and a new address at the same time, rules on the shared page no longer cover it and no hint is shown. Create a rule for that page.
- **Page visibility set by hand** — rules only change a visibility that is recorded as written by a rule. A page whose visibility was changed by hand is no longer updated by rules, even if it is set back to the same value. Writing the value the rule already set (for example through the API) is not a change by hand: the page stays managed by the rule, and so does a website's own version created that way. To keep a page protected without the rule, choose a value that differs from that of the rule. A website's own version of a shared page without a record (for example one that was already restricted before the upgrade) counts as set by hand: it stays restricted when the rule is relaxed, archived, moved to another page or deleted, and the rule shows a hint. To hand it back, set it to Public and save the rule; a website's own version stays Public in its page properties and is protected by the rule at its address instead.
- **Own version at a new address** — when the address of a website's own version changes, rules on the shared page no longer update it: it keeps its current visibility, also after the rule is relaxed or archived. Change it in the page properties.
- **Custom URL** — must be an address on the same website; other websites are refused on save.

### Static Page Sync

Static rules are checked when the page is served; the synced visibility is a second check. When syncing auth rules to `website.page` records, all writes are performed via `sudo()` to ensure the sync succeeds regardless of the current user's permissions. This is safe because the CRUD methods on `woow.website.auth.rule` are already protected by the ACL rules above.

### Frontend Interception

The `_frontend_pre_dispatch()` method runs on every frontend request and `_serve_page()` whenever a `website.page` is served. They read rules from the `ormcache` and check `user._is_public()` and the user's groups by database id, so groups created by hand work too.

### Input Validation

- **Required fields** -- `name`, `page_type`, `auth_mode`, and `deny_action` are all required.
- **Onchange handlers** -- Switching page type or auth mode automatically clears irrelevant fields to prevent stale data.
- **Empty prefix handling** -- Rules with empty `path_prefix` values are skipped during URL matching.

---

## Testing

### Test Results Summary

The initial release was verified by hand with **25 test cases** covering all features, edge cases, and security boundaries:

| # | Test | Result |
|---|------|--------|
| T0 | Login Odoo admin | **PASS** |
| T1 | Auth Rules menu exists | **PASS** |
| T2 | Dynamic page rule form switching | **PASS** |
| T3 | Static page rule form switching | **PASS** |
| T4 | deny_action switching | **PASS** |
| T5 | Sequence/sorting | **PASS** |
| T6 | Static page sync signed_in | **PASS** (bug fixed) |
| T7 | Static page sync group | **PASS** |
| T8 | Deactivate rule restores page | **PASS** |
| T9 | Unauthenticated redirect to login | **PASS** |
| T10 | Portal user redirect custom URL | **PASS** |
| T11 | Silver member passes through | **PASS** |
| T12 | Member upgrade/downgrade cycle | **PASS** |
| T13 | Edge cases (empty prefix, 403, no website) | **PASS** |
| T14 | Gold + sub-path prefix | **PASS** |
| T15 | Nested prefix priority (longest prefix wins since 18.0.1.3.1) | **PASS** |
| T16 | Deactivate dynamic rule stops protection | **PASS** |
| T17 | Delete static rule restores page | **PASS** |
| T18 | display_path computed correctly | **PASS** |
| T19 | ormcache clears on CRUD | **PASS** |
| T20 | website_id filtering | **PASS** |
| T21 | multi_group interception | **PASS** |
| T22 | Security: portal user gets AccessError | **PASS** |
| T23 | render_403 for logged-in users | **PASS** |
| T24 | Partner without user -- graceful skip | **PASS** |

**Result: 25/25 PASS (100%)**

### Bug Found and Fixed

During testing, 1 bug was discovered and fixed:

- **T6 -- Static page sync signed_in**: The original code wrote `visibility: 'signed_in'` to `website.page`, but Odoo 18 expects `visibility: 'connected'`. Fixed in `_sync_website_pages()`.

### Running the Tests

```bash
# Run all woow_website_auth tests
./odoo-bin -d your_database --test-enable --stop-after-init -i woow_website_auth

# Run with Docker
docker exec -it odoo-websiteauth-web \
  odoo --test-enable --stop-after-init -d odoo -i woow_website_auth
```

Test plans and results are documented in the `docs/plans/` directory.

---

## Changelog

### v18.0.1.4.1 (2027-01-02)

- Restored the Traditional Chinese name, summary and description in the app list

### v18.0.1.4.0 (2027-01-02) — rule coverage and usability

- Corrected which pages a rule applies to; static rules now support all deny actions
- When a page has several static rules, people must meet all of them
- After signing in, visitors return to the full address they asked for
- Addresses copied from the browser are cleaned up when a rule is saved
- Groups created by hand can be used in rules
- Search, `/pages`, autocomplete and the sitemap follow the rules
- New **Test a URL** dialog; the list and form show clearly when a rule applies to all websites
- **When upgrading:** some rules may cover more pages than before. Open *Auth Rules → Filters → Needs Review After Upgrade* and check them; they are also listed in the upgrade log. A rule that had no effect before and would now restrict a homepage is archived until you activate it, and so is one that would now replace another rule with different requirements. If a rule protects a page that is also the homepage, it keeps protecting the address of that page, while the homepage itself stays as it was until you confirm on the rule. When a rule points to the shared page, a website's own version that was already restricted before the upgrade stays restricted when the rule is relaxed, archived or deleted; change it in the page properties. A page that a static rule points to directly, and whose visibility is the same as that of the rule, counts as managed by the rule after the upgrade, even if the visibility was once set by hand: archiving or deleting the rule makes the page public, as in 1.3.2. To keep it protected, first set another visibility in the page properties, or keep the rule
- **When uninstalling:** pages protected by static rules keep their own visibility setting; addresses protected only by dynamic rules become public. Pages restricted to Silver / Gold stay closed to visitors, because those groups are removed with the module. A page can keep only one group: when its rules require several independent groups, or are combined with a dynamic rule, only one requirement remains after uninstalling, so more people can open it

### v18.0.1.3.2 (2026-12-27) — English source, Traditional Chinese translation

- Labels, help texts, views, the access-denied page and group descriptions are now English in the source; the former Chinese texts moved unchanged to `i18n/zh_TW.po`, so a zh_TW website shows the same words as before
- Validation messages, the menu and the group names are now available in Traditional Chinese
- **Before upgrading:** a site that never activated Traditional Chinese (zh_TW) showed the Chinese source text; it now shows English. Activate zh_TW and set it as the website / user language to keep Chinese

### v18.0.1.3.1 (2026-11-07) — security fixes (sweep 20261107-well101)

| Finding | Fingerprint | Fix |
|---|---|---|
| 77785ac194d4 | `review:ir_http-prefix-match-misses-alias-routes` | Rules match every route alias of the matched endpoint; a `/event` rule now gates `/events` and `/events/page/N`. Each candidate path picks its own longest-prefix rule and all picked rules must pass, so a narrower rule that only covers an alias cannot loosen the canonical path |
| 82541b3223e0 | `review:res_partner-membership-actions-any-internal-user-sudo-group-write` | New `group_membership_manager` (implied by `base.group_erp_manager`, given to `base.user_admin`) required by the membership actions |

Hardening: longest prefix wins (88c50ec527f8), unknown `auth_mode` fails closed (d14c065e4ec8), `path_prefix` normalisation/validation plus a post-migrate that normalises existing rows (525b1ac28c0c), prefixes under never-intercepted paths rejected and limitations documented (0e8469bca5ed), `redirect_custom` loop check now tests whether the target (including its endpoint's aliases) would be denied (82c57dcf0814), designer CRUD documented (faeafae89a9a).

**Behaviour changes** — formerly public aliases such as `/events` now follow the `/event` rule; longest prefix (per path) replaces first-match-by-sequence; when an endpoint's URLs are covered by several rules the user must pass all of them; existing prefixes with a trailing `/` (previously never matching) start to apply after upgrade; accounts with only `base.group_user` (including API/AI bots) must be added to `group_membership_manager`.

### v18.0.1.0.0 (Initial Release)

- Centralized auth rule model (`woow.website.auth.rule`) with CRUD overrides
- Dynamic page protection via URL prefix matching in `_frontend_pre_dispatch()`
- Static page protection with automatic `website.page` visibility sync
- Three auth modes: `signed_in`, `group`, `multi_group`
- Three deny actions: `redirect_login`, `redirect_custom`, `render_403`
- Sequence-based priority with first-match-stops evaluation
- `ormcache` per `website_id` with automatic invalidation on CRUD
- Membership group hierarchy: Gold implies Silver implies Portal
- Partner upgrade/downgrade API on `res.partner`
- Multi-website support (website-specific or global rules)
- ACL restricted to System Admin and Website Designer
- Onchange handlers for clean form field transitions
- Computed `display_path` field for list view
- Docker / Podman deployment configuration
- 25 comprehensive test cases (25/25 PASS)
- Bug fix: `visibility: 'signed_in'` corrected to `'connected'` for Odoo 18

---

## Support

- **Author:** [WoowTech](https://www.woowtech.com)
- **Issues:** [GitHub Issues](https://github.com/WOOWTECH/Woow_odoo_website_auth/issues)

---

## License

This module is licensed under the **GNU Lesser General Public License v3.0 (LGPL-3)**.

See [LICENSE](https://www.gnu.org/licenses/lgpl-3.0.html) for details.

---

<p align="center"><sub>Built by <a href="https://github.com/WOOWTECH">WOOWTECH</a> &bull; Powered by Odoo 18</sub></p>
