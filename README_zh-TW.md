<p align="center">
  <img src="woow_website_auth/static/description/icon.png" alt="Woow Website Auth" width="120"/>
</p>

<h1 align="center">Woow 網站存取控制</h1>

<p align="center">
  <strong>會員制網站統一頁面存取控制方案 — Odoo 18</strong><br/>
  為動態與靜態頁面提供集中式存取控制規則管理
</p>

<p align="center">
  <a href="#概述">概述</a> &bull;
  <a href="#功能特色">功能特色</a> &bull;
  <a href="#系統架構">系統架構</a> &bull;
  <a href="#模組結構">模組結構</a> &bull;
  <a href="#功能截圖">功能截圖</a> &bull;
  <a href="#安裝說明">安裝說明</a> &bull;
  <a href="#設定指南">設定指南</a> &bull;
  <a href="#安全機制">安全機制</a> &bull;
  <a href="#測試報告">測試報告</a> &bull;
  <a href="README.md">English</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Odoo-18.0-purple?logo=odoo" alt="Odoo 18"/>
  <img src="https://img.shields.io/badge/Python-3.10+-blue?logo=python" alt="Python 3.10+"/>
  <img src="https://img.shields.io/badge/License-LGPL--3-green" alt="License"/>
  <img src="https://img.shields.io/badge/測試-25%2F25%20通過-brightgreen" alt="Tests"/>
  <img src="https://img.shields.io/badge/版本-18.0.1.4.1-blue" alt="Version"/>
</p>

---

## 概述

**Woow Website Auth** 是一個 Odoo 18 社區版單模組附加套件，為會員制網站提供集中式頁面存取控制管理系統。管理員可在後台建立存取控制規則，統一保護動態頁面（URL 前綴比對）和靜態頁面（`website.page`），無需逐頁手動設定。

<p align="center">
  <img src="docs/screenshots/01_auth_rules_list.png" alt="存取控制規則列表" width="720"/>
</p>

### 為什麼選擇此模組？

| 挑戰 | 解決方案 |
|------|----------|
| 動態頁面無原生存取控制 | URL 前綴比對攔截引擎，保護 `/appointment`、`/blog` 等路徑 |
| 靜態頁面權限需逐頁設定 | 靜態規則直接保護頁面網址，並同步 `website.page` 的 visibility 設定 |
| 會員等級管理分散 | 內建 Silver / Gold 會員群組，鏈式繼承 Portal 權限 |
| 未授權存取缺乏彈性處理 | 三種拒絕行為：導向登入頁、自訂 URL、403 頁面 |
| 多網站環境規則管理困難 | 規則可指定特定網站或適用所有網站 |
| 每次請求查詢效能瓶頸 | ormcache 快取機制，CRUD 時自動清除 |

---

## 功能特色

### 動態頁面保護

- **URL 前綴比對** — 有邊界的前綴比對（`/app` 匹配 `/app`、`/app/...`，不匹配 `/application`），並涵蓋同一個 controller 的所有路由別名（如 `/event` 規則也擋 `/events`、`/events/page/2`）
- **前台攔截引擎** — 繼承 `ir.http._frontend_pre_dispatch()`，在 controller 處理前攔截
- **最長前綴優先** — 多條規則同時命中時取最長的前綴；前綴長度相同才依 `sequence` 排序（支援拖曳排序）
- **多網站支援** — 規則可指定特定網站，留空代表**全部網站**（列表會顯示「全部網站」，有多個網站時表單會提醒）

### 靜態頁面保護

- **依頁面網址保護** — 比對「頁面網址＋網站」，拒絕行為和動態規則相同；同一網址若有網站專屬的版本，也會一起保護
- **規則同步** — 儲存規則時同步至 `website.page` 的 `visibility` 與 `groups_id`，當第二道檢查
- **停用還原** — 規則停用、刪除、改綁其他頁面或改類型時，原本的頁面自動還原為公開
- **保留手動設定** — 有人在頁面屬性手動設定過的保護，規則不會覆寫也不會解開，訪客兩邊都要通過（先規則、後頁面）；頁面被手動改成公開時，仍以規則為準。列表與表單會顯示衝突警告
- **共用頁** — 規則限定某個網站、頁面卻是各網站共用時，不改頁面的 visibility，由規則保護該網站
- **單向同步** — 規則 → `website.page`（不反向讀取）

### 三種驗證模式

- **`signed_in`** — 任何已登入用戶即可存取
- **`group`** — 僅限指定群組成員（以群組 id 比對，後台手動建立的群組也能用）
- **`multi_group`** — 多群組任一即可通過（僅動態頁面支援）

### 三種拒絕行為

- **`redirect_login`** — 導向登入頁，登入後回到原本完整的網址（含 `?` 後面的內容）；已登入但沒有權限的人導向存取受限頁
- **`redirect_custom`** — 導向自訂 URL（如 `/membership/upgrade`）
- **`render_403`** — 顯示 403 禁止存取頁面

### 測試網址

在規則列表或表單按「測試網址」，輸入網址、身分（訪客或指定使用者）與網站，就會顯示放行、導向哪裡或 403（頁面本身的可見性也算進去）、命中哪條規則與原因，以及這個網址是不是永遠不經過規則。只計算結果，不會開啟頁面或改動資料；只有能管理規則的人可以用。

### 搜尋與 sitemap

網站搜尋、自動完成、`/pages` 與 `/sitemap.xml` 不會列出目前訪客沒有權限的頁面。

### 會員等級群組

- **Silver Member** — 銀級會員，繼承 Portal 權限（`implied_ids → base.group_portal`）
- **Gold Member** — 金級會員，繼承 Silver 權限（自動包含 Portal）
- **升降級 API** — `action_upgrade_to_silver`、`action_upgrade_to_gold`、`action_downgrade_to_portal`

### 快取機制

- **ormcache** — 規則按 `website_id` 快取，避免每次請求查詢資料庫
- **自動清除** — 規則新增、修改、刪除時呼叫 `registry.clear_cache()`
- **dict 回傳** — 快取回傳 dict 列表，避免 recordset cache 問題

---

## 系統架構

### 系統總覽

```
┌─────────────────────────────────────────────────────────────────┐
│                   Woow Website Auth 模組                         │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  前台請求攔截層                                                  │
│  ┌───────────────────────────────────────────────────────────┐   │
│  │  ir.http._frontend_pre_dispatch()                         │   │
│  │                                                           │   │
│  │  1. 取得 website_id                                       │   │
│  │  2. 從 ormcache 載入規則                                  │   │
│  │  3. 請求路徑＋endpoint 路由別名，邊界前綴比對             │   │
│  │  4. 每條路徑取最長前綴 → 全部通過才放行，否則拒絕          │   │
│  └────────────────────────────┬──────────────────────────────┘   │
│                               │                                  │
│  核心規則模型                 │                                  │
│  ┌────────────────────────────┼──────────────────────────────┐   │
│  │  woow.website.auth.rule                                   │   │
│  │                                                           │   │
│  │  • CRUD 覆寫（sync + cache clear）                        │   │
│  │  • _sync_website_pages()  → 同步靜態頁面                  │   │
│  │  • _get_active_rules()    → ormcache 快取                 │   │
│  └────────────────────────────┬──────────────────────────────┘   │
│                               │                                  │
│  ┌──────────────┐  ┌──────────┼─────┐  ┌─────────────────────┐  │
│  │ res.partner  │  │ website.page   │  │ res.groups          │  │
│  │              │  │                │  │                     │  │
│  │ • upgrade_   │  │ • visibility   │  │ • Silver Member     │  │
│  │   to_silver  │  │ • groups_id    │  │ • Gold Member       │  │
│  │ • upgrade_   │  │   (同步目標)   │  │ • implied_ids 鏈    │  │
│  │   to_gold    │  │                │  │                     │  │
│  │ • downgrade_ │  │                │  │                     │  │
│  │   to_portal  │  │                │  │                     │  │
│  └──────────────┘  └────────────────┘  └─────────────────────┘  │
│                                                                  │
├──────────────────────────────────────────────────────────────────┤
│                    Odoo 18 框架                                   │
│  website │ ir.http │ ORM │ ormcache │ res.groups │ res.users     │
├──────────────────────────────────────────────────────────────────┤
│                    PostgreSQL 資料庫                               │
│              規則設定 │ 頁面狀態 │ 群組成員                       │
└─────────────────────────────────────────────────────────────────┘
```

### 請求攔截流程

```mermaid
flowchart TD
    A[Browser Request] --> B[ir.http._frontend_pre_dispatch]
    B --> C[Get website_id]
    C --> D[Load rules from ormcache]
    D --> E{path.startswith\nprefix?}
    E -- No match --> F[Next rule]
    F --> E
    E -- Match --> G{Check auth_mode}
    G -- signed_in --> H{user._is_public?}
    H -- No --> I[Access Granted]
    H -- Yes --> J[Deny Access]
    G -- group --> K{user in group?}
    K -- Yes --> I
    K -- No --> J
    G -- multi_group --> L{any group\nmatch?}
    L -- Yes --> I
    L -- No --> J
    J --> M{deny_action}
    M -- redirect_login --> N[303 → /web/login?redirect=path]
    M -- redirect_custom --> O[303 → custom URL]
    M -- render_403 --> P[403 Forbidden]
    E -- No rules match --> Q[Normal dispatch]

    style A fill:#6C5CE7,color:#fff
    style I fill:#00b894,color:#fff
    style J fill:#d63031,color:#fff
    style N fill:#fdcb6e,color:#333
    style O fill:#fdcb6e,color:#333
    style P fill:#d63031,color:#fff
```

### 類別關聯圖

```mermaid
classDiagram
    class WoowWebsiteAuthRule {
        +Integer sequence
        +Char name
        +Boolean active
        +Many2one website_id
        +Selection page_type
        +Char path_prefix
        +Many2one website_page_id
        +Selection auth_mode
        +Many2one group_id
        +Many2many group_ids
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
        +_get_membership_groups()
    }

    class WebsitePage {
        +Selection visibility
        +Many2many groups_id
    }

    class ResGroups {
        +Char name
        +Many2many implied_ids
    }

    IrHttp --> WoowWebsiteAuthRule : reads cached rules
    WoowWebsiteAuthRule --> WebsitePage : syncs visibility
    WoowWebsiteAuthRule --> ResGroups : references groups
    ResPartner --> ResGroups : manages membership
```

### 會員群組階層

```mermaid
graph BT
    Portal[base.group_portal<br/>Portal User]
    Silver[group_member_silver<br/>Silver Member]
    Gold[group_member_gold<br/>Gold Member]

    Silver -->|implied_ids| Portal
    Gold -->|implied_ids| Silver

    style Portal fill:#74b9ff,color:#333
    style Silver fill:#b2bec3,color:#333
    style Gold fill:#fdcb6e,color:#333
```

---

## 模組結構

```
woow_website_auth/
├── __init__.py
├── __manifest__.py
├── models/
│   ├── __init__.py
│   ├── ir_http.py               # 前台攔截引擎 (_frontend_pre_dispatch、_serve_page)
│   ├── website.py               # 搜尋結果與 sitemap 依規則過濾
│   ├── website_page.py          # 頁面搜尋過濾、頁面選單顯示網站
│   ├── website_auth_test.py     # 「測試網址」
│   ├── res_partner.py           # 會員升降級 API
│   └── website_auth_rule.py     # 核心規則模型（CRUD、同步、快取）
├── security/
│   ├── ir.model.access.csv      # 存取控制清單
│   └── security.xml             # 會員群組定義（Silver、Gold）
├── static/
│   └── description/
│       └── icon.png
└── views/
    ├── menu.xml                  # Website > Configuration > Auth Rules
    └── website_auth_rule_views.xml  # 列表與表單視圖
```

---

## 功能截圖

### 存取控制規則列表

後台規則列表視圖，顯示規則名稱、頁面類型、路徑、驗證模式與啟用狀態。支援拖曳排序。

<p align="center">
  <img src="docs/screenshots/01_auth_rules_list.png" alt="存取控制規則列表視圖" width="720"/>
</p>

### 動態規則表單

動態頁面規則的表單視圖，設定 URL 前綴、驗證模式和拒絕行為。

<p align="center">
  <img src="docs/screenshots/02_auth_rule_form_dynamic.png" alt="動態規則表單視圖" width="720"/>
</p>

### 新增規則表單

新增規則時的空白表單，包含基本設定、頁面設定、存取控制和拒絕行為四個區塊。

<p align="center">
  <img src="docs/screenshots/03_auth_rule_form_new.png" alt="新增規則表單" width="720"/>
</p>

### Website 應用程式

Odoo Website 應用程式選單，Auth Rules（中文介面為「存取控制規則」）位於 Configuration 下方。

<p align="center">
  <img src="docs/screenshots/04_website_app.png" alt="Website 應用程式" width="720"/>
</p>

### 登入頁面重導向

未登入用戶存取受保護頁面時，自動導向登入頁並帶有 `redirect` 參數。

<p align="center">
  <img src="docs/screenshots/05_login_redirect.png" alt="登入頁面重導向" width="720"/>
</p>

### 未授權存取重導向

未登入用戶嘗試存取受保護的動態頁面時，被攔截並重導向至登入頁。

<p align="center">
  <img src="docs/screenshots/06_unauthenticated_redirect.png" alt="未登入用戶重導向至登入頁" width="720"/>
</p>

---

## 安裝說明

### 系統需求

- **Odoo 18.0**（社區版或企業版）
- **Python 3.10+**
- **PostgreSQL 13+**
- **Docker / Podman**（建議使用容器化部署）

### 步驟一：複製儲存庫

```bash
git clone https://github.com/WOOWTECH/Woow_odoo_website_auth.git
```

### 步驟二：複製模組到 Odoo addons 目錄

```bash
cp -r Woow_odoo_website_auth/woow_website_auth /path/to/odoo/addons/
```

### 步驟三：Docker / Podman 部署

```bash
# 使用內附的 Docker Compose 設定
cd Woow_odoo_website_auth/podman_docker_app/odoo-websiteauth
docker compose up -d
```

### 步驟四：在 Odoo 中安裝模組

1. 前往 **應用程式** 選單
2. 點擊 **更新應用程式列表**
3. 搜尋「Woow Website Auth」
4. 點擊 **安裝**

### 安裝驗證

安裝後前往 **Website > Configuration > Auth Rules**（中文介面為「存取控制規則」），若看到規則列表（空白），代表安裝成功。

---

## 設定指南

### 1. 建立動態頁面規則

前往 **Website > Configuration > Auth Rules > 新增**

| 欄位 | 說明 | 範例 |
|------|------|------|
| **規則名稱** | 規則的識別名稱 | 「保護預約頁面」 |
| **排序** | 動態規則前綴長度相同時的優先級（數字越小越優先）；最長前綴永遠優先 | 10 |
| **頁面類型** | 選擇「動態頁面」 | `dynamic` |
| **URL 前綴** | 要保護的路徑前綴 | `/appointment` |
| **驗證模式** | 存取條件 | `signed_in` / `group` / `multi_group` |
| **拒絕行為** | 未通過時的處理 | `redirect_login` |
| **網站** | 適用的網站（留空＝**全部網站**） | — |

### 2. 建立靜態頁面規則

| 欄位 | 說明 | 範例 |
|------|------|------|
| **頁面類型** | 選擇「靜態頁面」 | `static` |
| **靜態頁面** | 選擇 `website.page` 記錄 | 「VIP 專區」 |
| **驗證模式** | `signed_in` 或 `group`（不支援 `multi_group`） | `group` |

> **注意：** 頁面屬於某個網站時，規則的網站只能選同一個或留空；選到別的網站會無法存檔。

> **注意：** 靜態頁面不支援 `multi_group` 驗證模式。切換到靜態頁面時，若 `auth_mode` 為 `multi_group` 會自動重設為 `signed_in`。

### 3. 設定拒絕行為

| 拒絕行為 | 說明 | 設定 |
|----------|------|------|
| **導向登入頁** | 未登入用戶導向 `/web/login?redirect=原網址` | 預設選項 |
| **導向自訂 URL** | 導向指定的升級頁面 | 填寫 `redirect_url`，如 `/membership/upgrade` |
| **顯示 403 頁面** | 直接顯示 403 禁止存取頁面 | 無需額外設定 |

### 4. 管理會員等級

透過 JSON-RPC 或後台操作 `res.partner` 上的方法。**呼叫者必須屬於「會員等級管理員」群組**
（`woow_website_auth.group_membership_manager`，18.0.1.3.1 起）：

- `base.group_erp_manager`（Access Rights，含 Settings／系統管理員）自動隱含此群組，`base.user_admin` 也會被直接加入。
- 只有 `base.group_user` 的一般員工呼叫會得到 `AccessError`。
- **API／AI bot 帳號（例如與其他系統整合用的帳號）必須另外加入此群組**：設定 → 使用者 → 該帳號 → 「Membership Administration」選「Membership Manager」（中文介面為「會員等級管理」選「會員等級管理員」）。
- 此群組隱含 `base.group_user`，不能給 portal 使用者。

```python
# 升級為 Silver 會員
partner.action_upgrade_to_silver()

# 升級為 Gold 會員（自動包含 Silver 權限）
partner.action_upgrade_to_gold()

# 降級為純 Portal
partner.action_downgrade_to_portal()
```

### 5. 規則比對與優先順序（18.0.1.3.1 起）

1. **候選路徑**：請求路徑本身，加上命中的 controller（endpoint）所有註冊路由的靜態部分（第一個 `<` 之前）。
   例如 website_event 的列表頁同時註冊 `/event`、`/event/page/<int:page>`、`/events`、`/events/page/<int:page>`，
   所以 `/event` 規則也會擋 `/events`、`/events/page/2`、`/events?search=x`。
   **注意**：若某個 endpoint 的任一別名落在規則前綴內，該 endpoint 的所有網址都會套用此規則。
2. **邊界比對、區分大小寫**：`/app` 匹配 `/app`、`/app/...`，不匹配 `/application`。
3. **每條路徑各自最長前綴優先**：請求路徑與每個別名分開比對，各自取涵蓋它的最長前綴規則；長度相同才依 `sequence`、id。較窄的規則只能放寬它真正涵蓋的路徑，不能透過別名放寬別的路徑。
4. **選出的規則全部都要通過**：任一條拒絕就依該規則的 `deny_action` 處理（請求路徑本身的規則優先）。例：`/event`（Silver）＋`/event/page`（已登入）時，`/event` 與 `/events` 都要 Silver；`/event`（Silver）＋`/events`（已登入）時，因為是同一個 endpoint，兩個網址也都要 Silver。
5. **未知的 auth_mode／deny_action 一律拒絕**。

舊資料的 `/` 前綴（存檔時已不接受）會匹配首頁，以及路由以轉換器開頭（靜態部分為 `/`）的 endpoint，不會變成全站規則。

```
sequence=10  /appointment      → signed_in
sequence=20  /appointment/vip  → group: Gold Member
```

> `/appointment/vip/123` 命中 `/appointment/vip`（要求 Gold），即使 `/appointment` 的 sequence 比較小。

**靜態規則**比對完整的頁面網址，逐網站判斷。同一網址有多條規則時（不論靜態或動態），全部都要通過；`sequence` 只決定先用哪一條的拒絕行為。網站設計師要編輯頁面，所以一定看得到靜態頁面。首頁依網站設定的首頁網址套用規則。

`path_prefix` 存檔時會去掉網域、語言前綴、`%XX` 編碼、頭尾空白與尾端 `/`，所以可以直接貼網址列的網址（`https://example.com/en/event/` → `/event`）。和現有頁面只差大小寫、或底下目前沒有任何頁面時，表單會提示但不擋。不可為 `/`、不可含 `?`、`#`、空白或 `//`，
也不可落在永不攔截的路徑下（`/web/`、`/sitemap`、`/website/translations`、`/website/action/`、`/website/access-denied` 等）。

---

## 安全機制

### 權限模型

```
┌─────────────────────────────────────────────┐
│        woow.website.auth.rule               │
│                                             │
│  ┌─────────────────────────────────────┐    │
│  │     存取控制清單 (ACL)              │    │
│  │                                     │    │
│  │  base.group_system          → CRUD  │    │
│  │  website.group_website_     → CRUD  │    │
│  │    designer                         │    │
│  │  其他使用者                 → 無    │    │
│  └─────────────────────────────────────┘    │
│                                             │
│  ┌─────────────────────────────────────┐    │
│  │     攔截引擎安全措施                │    │
│  │                                     │    │
│  │  • sudo() 讀取規則                  │    │
│  │  • _is_public() 判斷登入狀態        │    │
│  │  • 以群組 id 驗證群組               │    │
│  │  • 以 HTTP 例外中止請求             │    │
│  └─────────────────────────────────────┘    │
└─────────────────────────────────────────────┘
```

### 安全特性

- **最小權限原則** — 僅系統管理員和網站設計師可管理規則
- **sudo() 規則讀取** — 攔截引擎以 `sudo()` 讀取規則，避免 public user 權限問題
- **ormcache 保護** — 快取 dict 而非 recordset，防止跨請求 cache 汙染
- **SQL 注入防護** — 全程使用 Odoo ORM 參數化查詢
- **XSS 防護** — 框架層級的輸出跳脫
- **redirect 參數安全** — 返回網址一律是站內路徑並經過編碼
- **local redirect** — `request.redirect(url, local=True)` 防止開放重導向攻擊
- **fail closed** — 未知的 `auth_mode`／`deny_action` 一律拒絕
- **防重導向迴圈** — `redirect_custom` 的目標若會再被（同一條或另一條）規則擋下，直接回 403
- **會員 action 權限** — 升降級 action 以 `sudo()` 寫 `groups_id`，因此先要求呼叫者屬於 `group_membership_manager`

### 已知限制

- **共用頁的專屬版本改名**：某個網站的專屬版本同時改了名稱和網址時，共用頁的規則不再涵蓋它，也不會出現提示，請為那一頁另建規則。
- **手動設定的頁面可見性**：規則只會變更有紀錄是規則寫入的可見性。手動改過可見性的頁面不再由規則自動變更，就算改回和規則相同也一樣。寫入規則原本就設好的同一個值（例如透過 API）不算手動修改，頁面仍由規則管理，因此產生的網站專屬版本也一樣。想在沒有規則時仍保護頁面，請選和規則不同的值。共用頁的專屬版本如果沒有紀錄（例如升級前就受限制的），一律當作手動設定：放寬、停用、改選頁面或刪除規則時都維持限制，規則上會顯示提示。要交回給規則，請先設成公開再儲存規則；專屬頁設成公開後，改由規則在網址上保護，不會再寫回頁面屬性。
- **專屬頁改了網址**：某個網站的專屬版本改網址後，共用頁的規則不再更新它，會維持當時的可見性，規則放寬或停用也一樣；要解開請到頁面屬性手動修改。
- **自訂導向網址**：只能填同一個網站的網址，填其他網站會在存檔時擋下。
- **只保護網站頁面**：圖片、附件、後台與其他非網頁的網址（例如 `/web/image/...`、`/web/content/...`、上傳的檔案、行事曆下載）**不受規則保護**，即使放在受保護的頁面裡也一樣，拿到網址的人就能開啟。
- **不是資料層保護**：放在公開頁面上的動態區塊，仍可能顯示受保護內容的名稱或封面。需要保護資料本身時，請搭配 record rule 或 `website_published`。
- **永不攔截的路徑**：`/web/`、`/web/static/`、`/web/assets/`、`/web/content/`、`/web/image/`、`/website/translations`、`/website/action/`、`/website/access-denied`、`/sitemap`、`/_service_worker`。
- **網站設計師可管理規則**：`website.group_website_designer` 對 `woow.website.auth.rule` 有完整 CRUD（可停用或修改閘門）。設計師本來就能修改頁面與 view，屬內部信任使用者；若要求只有系統管理員能改，請移除 `access_woow_website_auth_rule_designer`。

---

## 測試報告

### 測試工具

- **UI 測試：** playwright-cli（Odoo 前端互動）
- **API 測試：** curl + JSON-RPC（後端邏輯驗證）
- **環境：** Odoo 18.0 Community on Podman, port 9102

### 測試結果摘要

| # | 測試項目 | 結果 | 備註 |
|---|---------|------|------|
| T0 | 登入 Odoo admin | **PASS** | |
| T1 | Auth Rules 選單存在 | **PASS** | 選單位於 Website > Configuration > Auth Rules |
| T2 | 動態頁面規則表單欄位切換 | **PASS** | `page_type` / `auth_mode` / `deny_action` 切換正確控制欄位顯隱 |
| T3 | 靜態頁面規則表單欄位切換 | **PASS** | 切換到 `static` 隱藏 URL 前綴，顯示靜態頁面選擇 |
| T4 | `deny_action` 切換 | **PASS** | `redirect_custom` 顯示 `redirect_url`，其他隱藏 |
| T5 | 拖曳排序 | **PASS** | sequence handle 正確渲染，排序邏輯正確 |
| T6 | 靜態頁面同步 `signed_in` | **PASS** | 發現並修復 Bug：`visibility` 應為 `connected` 而非 `signed_in` |
| T7 | 靜態頁面同步 `group` | **PASS** | `visibility=restricted_group`，`groups_id` 正確同步 |
| T8 | 停用規則還原頁面 | **PASS** | 停用後 `visibility` 還原為空（公開），`groups_id` 清除 |
| T9 | 未登入攔截 → 登入頁 | **PASS** | HTTP 303 → `/web/login?redirect=/blog` |
| T10 | Portal 攔截 → 自訂 URL | **PASS** | HTTP 303 → `/membership/upgrade` |
| T11 | Silver 會員通過 | **PASS** | 返回 404（未被攔截，路徑無實際控制器） |
| T12 | 會員升降級 API | **PASS** | Gold ↑ Silver（implied）↑ → Portal ↓ 全循環正確 |
| T13 | 邊緣條件 | **PASS** | 空 prefix 不攔截、`render_403` 返回 403、無 `website_id` 通用 |
| T14 | Gold + 子路徑前綴 | **PASS** | Gold 會員通過 `/appointment/vip` |
| T15 | 巢狀前綴優先順序 | **PASS** | 18.0.1.3.1 起改為最長前綴優先 |
| T16 | 停用動態規則解除保護 | **PASS** | 停用規則後不再攔截 |
| T17 | 刪除靜態規則還原頁面 | **PASS** | 刪除規則後 `visibility` 還原為公開 |
| T18 | `display_path` 計算欄位 | **PASS** | 動態顯示 `path_prefix`，靜態顯示頁面 URL |
| T19 | ormcache 清除機制 | **PASS** | create / write / unlink 均觸發快取清除 |
| T20 | `website_id` 過濾 | **PASS** | 指定網站的規則不影響其他網站 |
| T21 | `multi_group` 攔截 | **PASS** | 多群組模式正確攔截與放行 |
| T22 | 安全性：Portal 用戶 AccessError | **PASS** | Portal 用戶無法存取規則模型 |
| T23 | `render_403` 已登入用戶 | **PASS** | 已登入但無權限用戶看到 403 頁面 |
| T24 | 無用戶的合作夥伴 | **PASS** | 升降級 API 跳過無用戶的 partner |

### 測試結果統計

| 測試領域 | 通過 | 失敗 | 總計 | 通過率 |
|----------|------|------|------|--------|
| UI 視圖與欄位切換（T1-T5） | 5 | 0 | 5 | **100%** |
| 靜態頁面同步（T6-T8） | 3 | 0 | 3 | **100%** |
| 動態頁面攔截（T9-T11） | 3 | 0 | 3 | **100%** |
| 會員 API 與邊緣案例（T12-T13） | 2 | 0 | 2 | **100%** |
| 補充測試（T14-T24） | 11 | 0 | 11 | **100%** |
| **合計**（含 T0 登入） | **25** | **0** | **25** | **100%** |

### 測試中修復的 Bug

**`_sync_website_pages()` visibility 值錯誤**（`website_auth_rule.py:198`）
- **問題：** 使用 `'signed_in'` 但 Odoo 18 的 `website.page.visibility` 欄位使用 `'connected'`
- **修復：** 將 `'signed_in'` 改為 `'connected'`
- **影響：** 靜態頁面同步在 `signed_in` 模式下會報 `ValueError`

---

## 更新日誌

### v18.0.1.4.1 (2027-01-02)

- 補回應用程式清單的繁體中文名稱、摘要與說明

### v18.0.1.4.0 (2027-01-02) — 規則套用範圍與易用性

- 修正規則套用範圍；靜態規則支援全部三種拒絕行為
- 同一頁有多條靜態規則時，全部都要通過
- 登入後回到原本完整的網址
- 存檔時自動整理從網址列貼上的網址
- 規則可以使用後台手動建立的群組
- 搜尋、`/pages`、自動完成與 sitemap 依規則過濾
- 新增「測試網址」；列表與表單清楚標示規則適用全部網站
- **升級時請確認：** 部分規則涵蓋的頁面可能比以前多。請到「存取控制規則」用篩選「升級後待確認」逐條查看，升級紀錄裡也有清單。以前沒有作用、升級後會限制首頁、或會取代另一條要求不同的規則的，會先封存，確認後再啟用。規則保護的頁面同時是首頁時，頁面網址繼續受保護，首頁維持升級前的樣子，在規則上按確認後才一起套用。規則指定的是共用頁時，網站專屬的版本在升級前就受限制的，之後規則放寬、停用或刪除都不會自動打開，要解開請到頁面屬性修改。靜態規則直接指定的頁面，可見性剛好和規則相同的，升級後一律算由規則管理，就算當初是手動設定的也一樣：停用或刪除規則後，頁面會改回公開，和 1.3.2 相同。想繼續保護，請先在頁面屬性改成別的可見性，或保留規則
- **移除模組時：** 靜態規則保護的頁面會保留頁面本身的可見性設定；只靠動態規則保護的網址會變成公開。限定 Silver／Gold 的頁面對訪客維持關閉，因為這兩個群組會隨模組移除。頁面只能保留一個群組：規則要求多個互不包含的群組，或另有動態規則時，移除後只剩其中一項要求，能開啟的人會變多

### v18.0.1.3.2 (2026-12-27) — 原文改英文，補繁體中文翻譯

- 欄位、說明、後台畫面、存取受限頁與群組說明的原文改為英文；原本的中文一字不改移到 `i18n/zh_TW.po`，繁體中文網站看到的字樣與先前相同
- 驗證錯誤訊息、選單與群組名稱補上繁體中文
- **升級前請確認：** 沒有啟用繁體中文（zh_TW）的站台，以前會直接看到中文原文，升級後改看到英文；要維持中文，請啟用 zh_TW 並設為網站／使用者語言

### v18.0.1.3.1 (2026-11-07) — 安全修補（security sweep 20261107-well101）

| Finding | 指紋 | 修補 |
|---|---|---|
| 77785ac194d4 | `review:ir_http-prefix-match-misses-alias-routes` | 規則比對涵蓋命中 endpoint 的所有路由別名，`/event` 規則現在也擋 `/events`、`/events/page/N`。每條候選路徑各自取最長前綴的規則、選出的規則全部要通過，只涵蓋別名的較窄規則不能放寬主路徑 |
| 82541b3223e0 | `review:res_partner-membership-actions-any-internal-user-sudo-group-write` | 新增 `group_membership_manager`（由 `base.group_erp_manager` 隱含、`base.user_admin` 直接加入），會員 action 要求此群組 |

強化項目：最長前綴優先（88c50ec527f8）、未知 `auth_mode` fail closed（d14c065e4ec8）、`path_prefix` 正規化與驗證＋升級時正規化既有資料（525b1ac28c0c）、拒絕落在永不攔截路徑下的前綴並在本文件列出限制（0e8469bca5ed）、`redirect_custom` 防迴圈改為檢查導向目標（含其 endpoint 的別名）是否會被規則擋下（82c57dcf0814）、記錄網站設計師的規則 CRUD 權限（faeafae89a9a）。

**行為改變（升級前請確認）**

- 原本公開的別名頁（如 `/events`）會依 `/event` 規則導向登入／拒絕頁；其他規則的 endpoint 若有別名，生效範圍也會一起擴大。
- 規則改為（每條路徑各自）最長前綴優先，不再單純依 sequence 第一條命中；同一個 endpoint 的網址被多條規則涵蓋時，使用者必須全部通過。
- 帶尾端 `/` 的既有前綴（以前永不命中）升級後開始生效；`/`、含 `?`／`#`／空白的前綴只記 warning，不改值。
- 只有 `base.group_user` 的帳號（含 API／AI bot）呼叫會員 action 會得到 `AccessError`，須加入 `group_membership_manager`。

### v18.0.1.0.0 (2026-05)

- 初始版本
- 動態頁面保護：URL 前綴比對攔截引擎
- 靜態頁面保護：規則同步至 `website.page`
- 三種驗證模式：`signed_in`、`group`、`multi_group`
- 三種拒絕行為：`redirect_login`、`redirect_custom`、`render_403`
- 排序優先機制：sequence 排序，第一條命中即停止（18.0.1.3.1 起改為最長前綴優先）
- ormcache 快取：按 `website_id` 快取，CRUD 自動清除
- 會員等級群組：Silver Member → Gold Member（鏈式繼承）
- 合作夥伴升降級 API：upgrade / downgrade 方法
- 多網站支援：規則可指定特定網站
- 安全控管：僅管理員和網站設計師可管理規則
- 25 項測試全部通過（100% 通過率），包含 14 項基礎測試 + 11 項補充測試

---

## 支援

- **模組作者：** [WoowTech](https://www.woowtech.com)
- **問題回報：** [GitHub Issues](https://github.com/WOOWTECH/Woow_odoo_website_auth/issues)
- **相依模組：** `website`（Odoo 原生，無第三方依賴）

---

## 授權

本模組採用 [LGPL-3](https://www.gnu.org/licenses/lgpl-3.0.html) 授權條款。

詳見 [LICENSE](https://www.gnu.org/licenses/lgpl-3.0.html)。

---

<p align="center">
  <sub>由 <a href="https://github.com/WOOWTECH">WOOWTECH</a> 開發與維護 &bull; 基於 Odoo 18</sub>
</p>
