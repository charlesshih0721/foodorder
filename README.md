# 美味快點 FoodOrder — Python Flask 線上點餐系統

程式設計與 AI 協作 期末專題。類似 Uber Eats / foodpanda 的點餐平台：

| 需求 | 做法 |
|---|---|
| 用 Python 製作 | Flask 後端：登入驗證、會員資料、伺服器端計價、結帳、訂單狀態、後台統計 |
| 要有 HTML | `templates/index.html`（Tailwind 介面，由 Flask + Jinja2 產生） |
| 要上雲 | Render（附 `render.yaml`）或 PythonAnywhere |
| Android APK | 網站是 PWA，用 PWABuilder 打包成 APK（TWA），Flask 提供 `/.well-known/assetlinks.json` |
| 登入 Google | Firebase 跳出 Google 登入 → **Python 向 Google 驗證 ID Token** → 簽發會員通行證 |
| 手機／電腦雙端互通 | 兩端連同一個 Flask + 同一個資料庫；每 4 秒比對版本號，自動同步 |

## 系統架構

```
 電腦瀏覽器 ──┐                         ┌─→ Google 驗證伺服器（檢查 Google 登入是否為真）
              ├─ HTTPS / JSON API ─→ Flask (app.py) 
 Android APK ─┘   Bearer 通行證          └─→ SQLite（本機）／PostgreSQL（雲端）
                                              users 會員表、orders 訂單表
```

## 檔案說明

| 檔案 | 內容 |
|---|---|
| `app.py` | Flask 主程式與所有 API 路由 |
| `auth.py` | Google ID Token 驗證、會員通行證簽發（itsdangerous） |
| `db.py` | 資料庫存取層（SQLite / PostgreSQL 自動切換）、資料表結構、示範帳號 |
| `pricing.py` | 伺服器端計價：配餐、飲料加價、食材加量、加購、VIP 折扣碼 |
| `data/catalog.json` | 12 家餐廳菜單與價格規則 |
| `templates/index.html` | 前台網頁（手機與電腦共用） |
| `templates/dashboard.html` | 後台統計頁（Jinja2 樣板） |
| `static/` | PWA：`manifest.json`、`sw.js`、App 圖示 |
| `tests/test_api.py` | 7 個自動化測試 |

## API 一覽

| 方法 | 路徑 | 用途 |
|---|---|---|
| POST | `/api/auth/google` | Google 登入／繫結 |
| POST | `/api/auth/register`、`/api/auth/login` | 帳號密碼註冊、登入（密碼以雜湊保存） |
| POST | `/api/auth/demo` | 示範帳號 student01 / student02 |
| GET | `/api/me` | 取得會員資料＋歷史訂單 |
| PATCH | `/api/me` | 修改個資、購物車、收藏、載具…（伺服器驗證格式） |
| GET | `/api/sync` | 取得資料版本號（雙端同步用） |
| POST | `/api/orders` | 結帳（伺服器重新計價，不信任前端金額） |
| POST | `/api/orders/<id>/advance`、`/review` | 推進訂單狀態、評價 |
| GET | `/dashboard` | 後台統計（只有管理員帳號能進入） |
| POST | `/api/admin/session` | 管理員按「後台管理」時取得後台通行證 |

---

## 1. 本機執行

```bash
pip install -r requirements.txt
python app.py
```
打開 http://127.0.0.1:5000 ，用「一鍵使用示範帳號登入」即可測試。
後台：用 `teacher` / `teacher` 登入網站後，點右上角「後台管理」
測試：`python -m unittest discover tests -v`

> 本機也能測 Google 登入：Firebase 預設已允許 `localhost`。

## 2. 上傳 GitHub

```bash
git init && git add . && git commit -m "FoodOrder Flask"
git branch -M main
git remote add origin https://github.com/<你的帳號>/foodorder.git
git push -u origin main
```

## 3. 部署上雲（擇一）

### 方案 A：Render（推薦，git push 自動部署）
1. 登入 https://render.com → **New → Blueprint** → 選你的 GitHub repo。
2. Render 會讀 `render.yaml`，自動建立「Python 網站 + PostgreSQL 資料庫」，按 Apply。
3. 完成後網址類似 `https://foodorder-xxxx.onrender.com`。

注意：免費方案閒置一段時間會休眠，第一次打開要等約一分鐘，**報告前先打開一次喚醒**；
免費資料庫有使用期限，詳細以 Render 官網為準。

### 方案 B：PythonAnywhere（資料存在 SQLite 檔案，不會休眠）
1. 註冊 https://www.pythonanywhere.com 免費帳號 → Consoles → Bash：
   ```bash
   git clone https://github.com/<你的帳號>/foodorder.git
   cd foodorder && pip install --user flask requests
   ```
2. Web → Add a new web app → Manual configuration → Python 3.x。
3. 編輯 WSGI 設定檔，內容改成：
   ```python
   import os, sys
   path = "/home/<你的帳號>/foodorder"
   sys.path.insert(0, path)
   os.environ["SECRET_KEY"] = "換成一串隨機文字"
   os.environ["ADMIN_PASSWORD"] = "teacher"
   from app import app as application
   ```
4. 按 Reload，網址為 `https://<你的帳號>.pythonanywhere.com`。

## 4. 開啟雲端網址的 Google 登入（必做）
Firebase Console → 專案 `foodorder-961f8` → **Authentication → Settings → Authorized domains → Add domain**，
加入你的雲端網域（例如 `foodorder-xxxx.onrender.com`）。沒加的話 Google 登入會出現 `auth/unauthorized-domain`。

## 5. 打包 Android APK
1. 打開 https://www.pwabuilder.com ，貼上雲端網址 → Start。
2. 選 **Android → Generate Package**，Package ID 例如 `com.foodorder.app`，下載 zip。
3. zip 裡有：`*.apk`（直接安裝到手機測試）、`*.aab`（上架用）、`signing.keystore`（**要保存好**）、
   `assetlinks.json`。
4. 打開 `assetlinks.json`，把 `package_name` 與 `sha256_cert_fingerprints` 設定到雲端環境變數：
   - `ANDROID_PACKAGE` = `com.foodorder.app`
   - `ANDROID_SHA256` = `AB:CD:...`（多個用逗號分隔）

   重新部署後，Flask 會在 `https://你的網址/.well-known/assetlinks.json` 提供驗證檔，
   APK 就會全螢幕顯示，不會出現網址列。
5. 手機下載 apk → 允許安裝未知來源 → 安裝「美味快點」。

APK 內部使用 Chrome 核心（Trusted Web Activity），所以 Google 登入可以正常使用。

## 6. 展示雙端互通
1. 電腦網頁與手機 APK 用**同一個 Google 帳號**（或同一個示範帳號）登入。
2. 電腦加一份大麥克到購物車 → 約 4 秒內手機購物車也出現。
3. 手機結帳 → 電腦「歷史訂單與追蹤」出現同一張訂單；在電腦按「推進下一階段」→ 手機進度同步更新。
4. 用管理員帳號登入，點「後台管理」看所有訂單即時統計。

## 安全設計重點（可放簡報）
- **伺服器端計價**：前端送來的價格一律不採用，由 `pricing.py` 依菜單重算（測試 `test_server_side_pricing_ignores_tampered_price`）。
- **Google Token 由後端驗證**：前端無法偽造 Google 身分。
- **密碼雜湊**：使用 Werkzeug `generate_password_hash`，資料庫不存明碼。
- **信用卡只存末四碼**：完整卡號與 CVV 不會送到伺服器。
- 正式上線請務必設定 `SECRET_KEY` 與 `ADMIN_PASSWORD` 環境變數。

## 環境變數

| 名稱 | 說明 |
|---|---|
| `SECRET_KEY` | 簽發會員通行證用的密鑰（必設） |
| `DATABASE_URL` | PostgreSQL 連線字串；沒設就用 SQLite |
| `ADMIN_USERNAME` | 管理員帳號名稱，預設 `teacher` |
| `ADMIN_PASSWORD` | （選填）管理員密碼，沒設定就是 `teacher` |
| `ADMIN_EMAILS` | （選填）也當管理員的 Google 信箱，逗號分隔 |
| `ANDROID_PACKAGE`、`ANDROID_SHA256` | APK 驗證（PWABuilder 產生） |
| `FIREBASE_API_KEY` 等 | 預設為原本的 `foodorder-961f8` 專案 |
