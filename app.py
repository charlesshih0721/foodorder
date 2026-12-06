"""
app.py ─ 美味快點 FoodOrder（Python Flask 主程式）

執行（本機）：
    pip install -r requirements.txt
    python app.py
    → 打開 http://127.0.0.1:5000

【Python 在這裡的作用】這支程式就是整個網站的「伺服器」：
    瀏覽器網頁 ─┐
                ├─ HTTPS / JSON API ─→ Flask (這支程式) ─→ SQLite / PostgreSQL
    Android APK ┘                        │
                                         └─→ Google 驗證伺服器（檢查 Google 登入）
"""
import inspect  # 匯入 inspect：讓 Python 讀出自己的原始程式碼（後台「顯示程式碼」功能）
import os  # 匯入 os：讀取環境變數（PORT、SECRET_KEY…）
import random  # 匯入 random：產生訂單編號的隨機字元
import re  # 匯入 re：用正規表示式檢查帳號、電話、載具格式
import string  # 匯入 string：取得英文字母與數字字元表
import time  # 匯入 time：取得目前時間（訂單編號、信用卡 id）
from collections import deque  # 匯入 deque：固定長度的清單，用來保存最近的請求紀錄

from flask import Flask, g, jsonify, make_response, render_template, request, send_from_directory  # 匯入 Flask 各種工具
from werkzeug.security import check_password_hash, generate_password_hash  # 匯入密碼雜湊工具：密碼不以明碼儲存

import db  # 匯入自己寫的資料庫模組 db.py
from auth import (ADMIN_COOKIE, ADMIN_TOKEN_MAX_AGE, GoogleTokenError, current_uid,  # 匯入自己寫的登入模組 auth.py（第 1 行）
                  issue_admin_token, issue_token, login_required, read_admin_token,  # 匯入 auth.py（第 2 行）
                  verify_google_id_token)  # 匯入 auth.py（第 3 行）
from pricing import CATALOG, RESTAURANTS, calculate_totals, reprice_cart  # 匯入自己寫的計價模組 pricing.py

BASE_DIR = os.path.dirname(os.path.abspath(__file__))  # 這支程式所在的資料夾路徑

# static_url_path="" → /manifest.json、/sw.js、/icons/... 直接從 static/ 提供（PWA 需要放在網站根目錄）
app = Flask(__name__, static_folder="static", static_url_path="", template_folder="templates")  # 建立 Flask 網站物件：靜態檔在 static/，網頁樣板在 templates/
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-only-change-me")  # 設定簽發通行證的密鑰（雲端用環境變數，本機用預設值）
app.config["JSON_AS_ASCII"] = False  # 舊版 Flask 設定：JSON 輸出保留中文
app.json.ensure_ascii = False  # 新版 Flask 設定：JSON 輸出保留中文，不轉成 \uXXXX
app.teardown_appcontext(db.close_db)  # 註冊：每次請求結束時自動關閉資料庫連線

FIREBASE_CONFIG = {  # 前端 Google 登入要用的 Firebase 設定（會注入網頁）
    "apiKey": os.environ.get("FIREBASE_API_KEY", "AIzaSyBC-ad131YpocBsZkWlRuD_T7HVfQmBlBw"),  # API 金鑰
    "authDomain": os.environ.get("FIREBASE_AUTH_DOMAIN", "foodorder-961f8.firebaseapp.com"),  # 登入網域
    "projectId": os.environ.get("FIREBASE_PROJECT_ID", "foodorder-961f8"),  # 專案 id
    "appId": os.environ.get("FIREBASE_APP_ID", "1:951630686433:web:00a932303f555f1c5bafa0"),  # 應用程式 id
}  # 字典結束

ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "teacher").strip().lower()  # 管理員帳號名稱（預設 teacher）
ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()}  # 也可以指定某些 Google 帳號為管理員（逗號分隔）

USERNAME_RE = re.compile(r"^[a-z0-9_]{3,20}$")  # 帳號格式：3～20 碼小寫英文、數字、底線
PHONE_RE = re.compile(r"^09\d{8}$")  # 手機格式：09 開頭共 10 碼
CARRIER_RE = re.compile(r"^/[0-9A-Z.+\-]{7}$")  # 手機條碼載具格式：/ 開頭加 7 碼


# ======================================================
# 請求紀錄：記下 Python 最近處理了哪些請求（後台「顯示程式碼」面板會顯示）
# ======================================================
REQUEST_LOG = deque(maxlen=40)  # 只保留最新 40 筆，舊的自動丟掉

ROUTE_HELPERS = {  # 每個 API 除了 app.py 之外，還呼叫了哪些模組的函式（給後台顯示用）
    "index": "pricing.py 菜單資料 → templates/index.html",  # 首頁
    "dashboard": "db.py stats() → templates/dashboard.html",  # 後台
    "register": "db.py create_user()、werkzeug 密碼雜湊",  # 註冊
    "login": "db.py get_password_hash()、auth.py issue_token()",  # 帳號密碼登入
    "demo_login": "auth.py issue_token()",  # 示範帳號登入
    "google_login": "auth.py verify_google_id_token() → Google 伺服器",  # Google 登入
    "me": "db.py get_user()、list_orders()",  # 讀取會員資料
    "sync": "db.py get_version()",  # 雙端同步
    "update_me": "pricing.py reprice_cart()、db.py update_user()",  # 修改會員資料
    "create_order": "pricing.py calculate_totals()、db.py insert_order()",  # 結帳
    "advance_order": "db.py set_order_status()",  # 推進訂單
    "advance_all": "db.py set_order_status()",  # 全部推進
    "review_order": "db.py set_order_review()",  # 評價
    "health": "—",  # 健康檢查
}  # 字典結束


@app.before_request  # 每個請求開始前都會先執行這個函式
def start_timer():  # 定義函式：記錄請求開始時間
    g.t0 = time.perf_counter()  # 存下高精度的開始時間


@app.after_request  # 每個請求處理完、回傳前都會執行這個函式
def record_request(resp):  # 定義函式：把這次請求寫進紀錄
    endpoint = request.endpoint  # 這次請求是由哪個路由函式處理（例如 create_order）
    if endpoint and endpoint not in ("static", "service_worker"):  # 圖片、CSS 等靜態檔不記錄
        fn = app.view_functions.get(endpoint)  # 取得處理這個網址的 Python 函式
        fn = inspect.unwrap(fn) if fn else fn  # 拆掉 @login_required 包裝，找到真正寫在 app.py 裡的函式
        REQUEST_LOG.appendleft({  # 新紀錄放在最前面
            "time": time.strftime("%H:%M:%S"),  # 時間
            "method": request.method,  # HTTP 方法（GET / POST / PATCH）
            "path": request.path,  # 網址路徑
            "func": f"{fn.__name__}()" if fn else endpoint,  # 處理的函式名稱
            "file": os.path.basename(inspect.getsourcefile(fn)) if fn else "",  # 函式所在的檔案
            "helpers": ROUTE_HELPERS.get(endpoint, ""),  # 還用到哪些模組
            "status": resp.status_code,  # 回應狀態碼（200 成功、401 未登入…）
            "ms": round((time.perf_counter() - g.get("t0", time.perf_counter())) * 1000, 1),  # 花了幾毫秒
        })  # 紀錄結束
    return resp  # 回傳原本的回應，不做任何修改


def code_lines(fn):  # 定義函式：讀出某個 Python 函式的原始碼，拆成「程式碼 + 註解」
    lines, start = inspect.getsourcelines(fn)  # 取得原始碼每一行，以及在檔案中的起始行號
    result = []  # 準備結果清單
    for i, line in enumerate(lines):  # 逐行處理
        code, _, comment = line.rstrip("\n").partition("  # ")  # 以「兩個空白 + #」切開程式碼與中文註解
        result.append({"no": start + i, "code": code, "comment": comment})  # 存下行號、程式碼、註解
    return result  # 回傳整理好的程式碼


def err(msg, status=400, code="bad_request"):  # 定義函式：統一產生錯誤回應
    return jsonify(error=msg, code=code), status  # 回傳 JSON 錯誤訊息與 HTTP 狀態碼


def full_user(uid):  # 定義函式：取得完整會員資料（含歷史訂單）
    """會員資料 + 歷史訂單，格式與前端原本的 USERS[...] 物件相同。"""
    u = db.get_user(uid)  # 從資料庫讀取會員
    if not u:  # 會員不存在
        return None  # 回傳 None
    u["orders"] = db.list_orders(uid)  # 加上這位會員的所有訂單
    u["is_admin"] = is_admin(u)  # 告訴前端是不是管理員（決定要不要顯示「後台管理」按鈕）
    return u  # 回傳完整會員資料


def is_admin(user):  # 定義函式：判斷某位會員是不是管理員
    if not user:  # 沒有會員資料
        return False  # 不是
    if user.get("provider") == "admin":  # 由系統建立的管理員帳號（帳號類型 admin，一般註冊無法取得）
        return True  # 是管理員
    return bool(user.get("google_email")) and user["google_email"].lower() in ADMIN_EMAILS  # 或是被指定為管理員的 Google 帳號


def session_response(uid, status=200):  # 定義函式：登入成功時的回應
    return jsonify(token=issue_token(uid), user=full_user(uid), version=db.get_version(uid),  # 回傳通行證、會員資料、資料版本號
                   new_user=(status == 201)), status  # new_user：是否為剛建立的新會員（前端會請他補填資料）


# ======================================================
# 頁面與 PWA 檔案
# ======================================================
@app.route("/")  # 設定網址「/」（首頁）由下面的函式處理
def index():  # 首頁函式
    return render_template("index.html", catalog=CATALOG, firebase_config=FIREBASE_CONFIG)  # 用 Jinja2 產生網頁，把菜單資料與 Firebase 設定填進 HTML


@app.route("/sw.js")  # 設定網址 /sw.js（Service Worker，PWA 必要檔案）
def service_worker():  # Service Worker 函式
    resp = send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript")  # 從 static 資料夾送出 sw.js
    resp.headers["Cache-Control"] = "no-cache"  # 要求瀏覽器每次檢查新版，更新才會即時生效
    return resp  # 回傳檔案


@app.route("/.well-known/assetlinks.json")  # 設定網址 /.well-known/assetlinks.json（Android APK 驗證檔）
def assetlinks():  # APK 驗證檔函式
    """
    Android APK（TWA）用來證明「這個 App 跟這個網站是同一個開發者」，
    驗證通過後 APK 會以全螢幕顯示、沒有網址列。
    在雲端設定 ANDROID_PACKAGE 與 ANDROID_SHA256（PWABuilder 會給你）。
    """
    package = os.environ.get("ANDROID_PACKAGE", "")  # 讀取 APK 套件名稱（例如 com.foodorder.app）
    fingerprints = [s.strip() for s in os.environ.get("ANDROID_SHA256", "").split(",") if s.strip()]  # 讀取 APK 簽章指紋，多個用逗號分開
    if not package or not fingerprints:  # 還沒設定的話
        return jsonify([])  # 回傳空清單
    return jsonify([{  # 回傳 Android 規定的驗證格式
        "relation": ["delegate_permission/common.handle_all_urls"],  # 授權 App 開啟本網站所有網址
        "target": {"namespace": "android_app", "package_name": package,  # 目標：這個 Android App
                   "sha256_cert_fingerprints": fingerprints},  # App 的簽章指紋
    }])  # JSON 結束


# ======================================================
# 公開 API
# ======================================================
@app.get("/api/health")  # GET /api/health：檢查伺服器是否正常
def health():  # 健康檢查函式
    return jsonify(ok=True, backend="Python Flask", database="PostgreSQL" if db.IS_PG else "SQLite")  # 回傳伺服器狀態與目前使用的資料庫


@app.get("/api/catalog")  # GET /api/catalog：取得完整菜單
def catalog():  # 菜單函式
    return jsonify(CATALOG)  # 回傳菜單 JSON


# ======================================================
# 登入 / 註冊
# ======================================================
@app.post("/api/auth/register")  # POST /api/auth/register：註冊新帳號
def register():  # 註冊函式
    data = request.get_json(silent=True) or {}  # 讀取前端送來的 JSON，格式錯誤就當作空字典
    username = (data.get("username") or "").strip().lower()  # 取得帳號，去空白並轉小寫
    password = data.get("password") or ""  # 取得密碼
    name = (data.get("display_name") or "").strip()  # 取得顯示名稱
    phone = (data.get("phone") or "").strip()  # 取得手機號碼
    birthday = (data.get("birthday") or "").strip()  # 取得生日

    if not USERNAME_RE.match(username):  # 帳號格式不符
        return err("帳號須為 3–20 碼英數或底線")  # 回傳錯誤
    if username.startswith("g_"):  # g_ 開頭保留給 Google 帳號
        return err("帳號不可以 g_ 開頭")  # 回傳錯誤
    if username == ADMIN_USERNAME:  # 管理員帳號名稱保留，不能被一般人註冊
        return err("此帳號名稱保留給系統使用，請換一個", 409, "exists")  # 回傳錯誤
    if len(password) < 6:  # 密碼太短
        return err("密碼至少 6 碼")  # 回傳錯誤
    if not name:  # 沒填名稱
        return err("請輸入姓名／顯示名稱")  # 回傳錯誤
    if not PHONE_RE.match(phone):  # 手機格式不符
        return err("手機號碼格式須為 09 開頭共 10 碼")  # 回傳錯誤
    if db.user_exists(username):  # 帳號已被使用
        return err("此帳號已被註冊，請換一個帳號", 409, "exists")  # 回傳 409 衝突錯誤

    cards = list(db.DEFAULT_CARDS)  # 複製預設示範信用卡清單
    card = sanitize_card(data.get("card"))  # 檢查註冊時新增的信用卡，只保留安全欄位
    if card:  # 有填信用卡
        cards.insert(0, card)  # 放在清單最前面
    db.create_user(  # 寫入資料庫，建立會員
        username, name, provider="local", password_hash=generate_password_hash(password),  # 密碼經過雜湊後才儲存
        phone=phone, birthday=birthday, address=(data.get("address") or "").strip(),  # 電話、生日、地址
        saved_cards=cards, favorites=["r7"],  # 信用卡與預設口袋名單
    )  # create_user 結束
    return session_response(username, 201)  # 註冊完成即登入，回傳 201（已建立）


@app.post("/api/auth/login")  # POST /api/auth/login：帳號密碼登入
def login():  # 登入函式
    data = request.get_json(silent=True) or {}  # 讀取前端送來的 JSON
    username = (data.get("username") or "").strip().lower()  # 取得帳號
    password = data.get("password") or ""  # 取得密碼
    pw_hash = db.get_password_hash(username)  # 從資料庫取出這個帳號的密碼雜湊
    if not pw_hash or not check_password_hash(pw_hash, password):  # 帳號不存在或密碼比對不符
        return err("帳號或密碼錯誤", 401, "invalid_credentials")  # 回傳 401（不透露是帳號還是密碼錯）
    return session_response(username)  # 登入成功，回傳通行證與會員資料


@app.post("/api/auth/demo")  # POST /api/auth/demo：示範帳號一鍵登入
def demo_login():  # 示範登入函式
    account = (request.get_json(silent=True) or {}).get("account", "student01")  # 取得要登入的示範帳號，預設 student01
    if account not in ("student01", "student02"):  # 只允許兩個示範帳號
        return err("沒有這個示範帳號")  # 回傳錯誤
    return session_response(account)  # 登入成功


@app.post("/api/auth/google")  # POST /api/auth/google：Google 登入或繫結
def google_login():  # Google 登入函式
    data = request.get_json(silent=True) or {}  # 讀取前端送來的 JSON
    id_token = data.get("id_token") or ""  # 取得 Google ID Token
    if not id_token:  # 沒有 Token
        return err("缺少 Google ID Token")  # 回傳錯誤
    try:  # 嘗試驗證
        info = verify_google_id_token(id_token)  # 向 Google 驗證 Token 並取得帳號資料
    except GoogleTokenError as e:  # 驗證失敗
        return err(str(e), 401, "google_invalid")  # 回傳 401 錯誤

    google_fields = dict(google_uid=info["google_uid"], google_email=info["email"],  # 整理要存的 Google 欄位（第 1 行）
                         google_picture=info["picture"])  # 整理要存的 Google 欄位（第 2 行）
    existing = db.get_user_by_google(info["google_uid"])  # 查詢這個 Google 帳號是否已有對應會員

    # 「繫結」：把 Google 帳號接到目前已登入的帳號上
    if data.get("bind"):  # 前端要求「繫結」而不是登入
        uid = current_uid()  # 取得目前登入中的會員
        if not uid or not db.user_exists(uid):  # 沒有登入
            return err("請先登入要繫結的帳號", 401, "unauthorized")  # 回傳錯誤
        if existing and existing["uid"] != uid:  # 這個 Google 帳號已經屬於別的會員
            return err("這個 Google 帳號已經繫結到其他會員", 409, "google_taken")  # 回傳衝突錯誤
        db.update_user(uid, **google_fields)  # 把 Google 資料寫入目前會員
        return session_response(uid)  # 回傳更新後的資料

    if existing:  # 已經有對應會員（不是第一次用這個 Google 登入）
        db.update_user(existing["uid"], google_email=info["email"], google_picture=info["picture"])  # 更新 Email 與大頭貼
        return session_response(existing["uid"])  # 登入成功

    uid = "g_" + info["google_uid"]  # 第一次登入：會員 id 為「g_」加上 Google id
    db.create_user(uid, info["name"] or info["email"].split("@")[0] or "Google 會員",  # 建立新會員，名稱優先用 Google 名稱
                   provider="google", saved_cards=list(db.DEFAULT_CARDS), favorites=["r7"],  # 帳號來源、預設信用卡、口袋名單
                   address="台中市霧峰區吉峰東路168號（朝陽科技大學）", **google_fields)  # 預設地址與 Google 資料
    return session_response(uid, 201)  # 回傳 201（新建立）


# ======================================================
# 會員資料與雙端同步
# ======================================================
@app.get("/api/me")  # GET /api/me：取得自己的會員資料
@login_required  # 必須登入
def me():  # 會員資料函式
    user = full_user(g.uid)  # 讀取完整會員資料
    if not user:  # 會員不存在（例如已被刪除）
        return err("帳號不存在", 404, "not_found")  # 回傳 404
    return jsonify(user=user, version=db.get_version(g.uid))  # 回傳會員資料與版本號


@app.get("/api/sync")  # GET /api/sync：雙端同步用，只回傳版本號
@login_required  # 必須登入
def sync():  # 同步函式
    """
    雙端同步：每台裝置每幾秒問一次「版本號」。
    任何一端改了資料，伺服器的 version 就 +1，另一端發現版本不同就重新下載。
    """
    return jsonify(version=db.get_version(g.uid))  # 只回傳一個數字，流量很小


def sanitize_card(card):  # 定義函式：檢查並清理信用卡資料
    """只保存卡別、末四碼、到期日，絕不儲存完整卡號與 CVV。"""
    if not isinstance(card, dict):  # 不是字典格式
        return None  # 視為無效
    last4 = re.sub(r"\D", "", str(card.get("last4", "")))[-4:]  # 只留下數字並取最後 4 碼
    expiry = str(card.get("expiry", ""))  # 取得到期日
    if len(last4) != 4 or not re.match(r"^\d{2}/\d{2}$", expiry):  # 末四碼不足或到期日格式不是 MM/YY
        return None  # 視為無效
    brand = card.get("brand") if card.get("brand") in ("VISA", "Mastercard", "JCB") else "VISA"  # 卡別只接受三種，其他一律當 VISA
    return {"id": str(card.get("id") or f"card_{int(time.time() * 1000)}")[:40],  # 卡片 id（沒有就用時間產生，最長 40 字）
            "brand": brand, "last4": last4, "expiry": expiry}  # 只回傳安全欄位（其他如 number、cvv 全部丟掉）


@app.patch("/api/me")  # PATCH /api/me：修改自己的會員資料
@login_required  # 必須登入
def update_me():  # 修改會員資料函式
    data = request.get_json(silent=True) or {}  # 讀取前端送來的 JSON
    fields = {}  # 準備存放「檢查通過」的欄位
    if "display_name" in data:  # 要改名稱
        name = str(data["display_name"]).strip()[:40]  # 去空白並限制 40 字
        if not name:  # 名稱是空的
            return err("姓名不可為空")  # 回傳錯誤
        fields["display_name"] = name  # 通過檢查
    if "phone" in data:  # 要改電話
        phone = str(data["phone"]).strip()  # 去空白
        if phone and not PHONE_RE.match(phone):  # 有填但格式錯誤
            return err("手機號碼格式須為 09 開頭共 10 碼")  # 回傳錯誤
        fields["phone"] = phone  # 通過檢查
    if "carrier_code" in data:  # 要改載具
        code = str(data["carrier_code"]).strip().upper()  # 去空白並轉大寫
        if code and not CARRIER_RE.match(code):  # 有填但格式錯誤
            return err("載具格式錯誤，須為 / 開頭共 8 碼")  # 回傳錯誤
        fields["carrier_code"] = code  # 通過檢查
    for k in ("birthday", "address", "address_note"):  # 生日、地址、地址備註
        if k in data:  # 有要改的話
            fields[k] = str(data[k]).strip()[:200]  # 去空白並限制 200 字
    if "is_vip" in data:  # 要改 VIP 狀態（期末展示用的免費試用）
        fields["is_vip"] = bool(data["is_vip"])  # 轉成 True/False
    if "favorites" in data:  # 要改口袋名單
        fields["favorites"] = [r for r in dict.fromkeys(data["favorites"] or []) if r in RESTAURANTS]  # 去除重複，並只保留真實存在的餐廳
    if "cart" in data:  # 要改購物車
        fields["cart"] = reprice_cart(data["cart"])[:50]  # 伺服器重新計價，最多 50 項
    if "saved_cards" in data:  # 要改信用卡清單
        fields["saved_cards"] = [c for c in map(sanitize_card, data["saved_cards"] or []) if c][:10]  # 每張卡都清理，最多 10 張

    db.update_user(g.uid, **fields)  # 寫入資料庫（版本號會 +1）
    return jsonify(user=full_user(g.uid), version=db.get_version(g.uid))  # 回傳更新後的資料與新版本號


@app.post("/api/me/unbind_google")  # POST /api/me/unbind_google：解除 Google 繫結
@login_required  # 必須登入
def unbind_google():  # 解除繫結函式
    user = db.get_user(g.uid)  # 讀取目前會員
    if user["provider"] == "google":  # 這個帳號本身就是用 Google 建立的
        return err("此帳號是用 Google 建立的，無法解除繫結")  # 解除後會無法登入，所以拒絕
    db.update_user(g.uid, google_uid=None, google_email="", google_picture="")  # 清空 Google 欄位
    return jsonify(user=full_user(g.uid), version=db.get_version(g.uid))  # 回傳更新後的資料


# ======================================================
# 管理員：從一般網站進入後台
# ======================================================
def secure_request():  # 定義函式：判斷這次連線是不是 HTTPS（Render 會在前面幫忙處理 HTTPS）
    return request.is_secure or request.headers.get("X-Forwarded-Proto", "") == "https"  # 直接 HTTPS，或經過 Render 轉送的 HTTPS


@app.post("/api/admin/session")  # POST /api/admin/session：管理員按「後台管理」時呼叫
@login_required  # 必須先登入
def admin_session():  # 開啟後台函式
    if not is_admin(db.get_user(g.uid)):  # 不是管理員
        return err("只有管理員帳號可以進入後台", 403, "forbidden")  # 回傳 403 禁止
    resp = jsonify(ok=True, url="/dashboard")  # 回傳成功與後台網址
    resp.set_cookie(  # 在瀏覽器存一個「後台通行證」Cookie，打開 /dashboard 時瀏覽器會自動帶上
        ADMIN_COOKIE, issue_admin_token(g.uid), max_age=ADMIN_TOKEN_MAX_AGE,  # Cookie 名稱、簽章過的內容、12 小時有效
        httponly=True, samesite="Lax", secure=secure_request(), path="/",  # httponly：網頁的 JavaScript 讀不到，比較安全
    )  # set_cookie 結束
    return resp  # 回傳回應


@app.post("/api/admin/logout")  # POST /api/admin/logout：登出時清掉後台通行證
def admin_logout():  # 清除後台通行證函式
    resp = jsonify(ok=True)  # 回傳成功
    resp.delete_cookie(ADMIN_COOKIE, path="/")  # 刪除 Cookie
    return resp  # 回傳回應


# ======================================================
# 訂單
# ======================================================
def new_order_id():  # 定義函式：產生不重複的訂單編號
    t = int(time.time() * 1000)  # 取得目前時間（毫秒）
    digits = string.digits + string.ascii_uppercase  # 36 進位用的字元：0-9 加 A-Z
    s = ""  # 準備存放轉換結果
    while t:  # 把時間轉成 36 進位（讓編號變短）
        t, r = divmod(t, 36)  # 除以 36，取商與餘數
        s = digits[r] + s  # 餘數對應的字元放在最前面
    return "ORD-" + s + "".join(random.choices(string.ascii_uppercase + string.digits, k=2))  # 組合成「ORD-時間碼+2 個隨機字元」


@app.post("/api/orders")  # POST /api/orders：結帳建立訂單
@login_required  # 必須登入
def create_order():  # 建立訂單函式
    data = request.get_json(silent=True) or {}  # 讀取前端送來的 JSON
    user = db.get_user(g.uid)  # 讀取會員資料（判斷 VIP、地址）
    cart = reprice_cart(data.get("cart") if data.get("cart") is not None else user["cart"])  # 取得購物車並由伺服器重新計價（不相信前端價格）
    if not cart:  # 購物車是空的
        return err("購物車內尚無餐點")  # 回傳錯誤

    mode = "pickup" if data.get("delivery_mode") == "pickup" else "delivery"  # 取餐方式只允許自取或外送
    totals = calculate_totals(cart, user["is_vip"], mode, data.get("promo_code"))  # 伺服器計算金額明細（外送費、折扣、總額）

    if mode == "pickup":  # 來店自取
        first = RESTAURANTS[cart[0]["restaurant_id"]]  # 取得第一個品項的餐廳
        address = f"{first['name']}（{first['address']}）"  # 取餐地址 = 餐廳名稱與地址
    else:  # 外送
        if not user["address"]:  # 沒有設定地址
            return err("請先設定外送地址")  # 回傳錯誤
        note = f"（{user['address_note']}）" if user["address_note"] else ""  # 有備註就加上括號
        address = user["address"] + note  # 外送地址 = 地址 + 備註

    order = {  # 組合訂單資料
        "order_id": new_order_id(),  # 訂單編號
        "created_at": db.now_str(),  # 建立時間
        "delivery_mode": mode,  # 取餐方式
        "delivery_address": address,  # 配送／取餐地址
        "payment_label": str(data.get("payment_label") or "貨到付款（現金）")[:60],  # 付款方式文字（限 60 字）
        "invoice_label": str(data.get("invoice_label") or "雲端電子發票")[:60],  # 發票方式文字（限 60 字）
        "status_index": 0,  # 訂單狀態從 0（已接單）開始
        "items": cart,  # 重新計價後的餐點明細
        **totals,  # 展開金額明細（小計、外送費、服務費、折扣、總額、折扣碼）
    }  # 字典結束
    db.insert_order(g.uid, order)  # 寫入資料庫
    db.update_user(g.uid, cart=[])  # 結帳後清空購物車（version 也會 +1）
    return jsonify(order=order, user=full_user(g.uid), version=db.get_version(g.uid)), 201  # 回傳訂單與最新會員資料


@app.post("/api/orders/<order_id>/advance")  # POST /api/orders/訂單編號/advance：推進訂單進度
@login_required  # 必須登入
def advance_order(order_id):  # 推進進度函式（order_id 從網址取得）
    order = db.get_order(g.uid, order_id)  # 讀取這位會員的這張訂單
    if not order:  # 找不到（或不是自己的訂單）
        return err("找不到訂單", 404, "not_found")  # 回傳 404
    if order["status_index"] < 3:  # 還沒到最後階段
        db.set_order_status(g.uid, order_id, order["status_index"] + 1)  # 進度 +1
        db.bump_version(g.uid)  # 版本號 +1，讓另一台裝置同步
    return jsonify(user=full_user(g.uid), version=db.get_version(g.uid))  # 回傳最新資料


@app.post("/api/orders/advance_all")  # POST /api/orders/advance_all：所有未完成訂單一起推進（自動推進功能）
@login_required  # 必須登入
def advance_all():  # 全部推進函式
    changed = False  # 記錄是否有任何訂單被改變
    for o in db.list_orders(g.uid):  # 逐一檢查每張訂單
        if o["status_index"] < 3:  # 未完成的訂單
            db.set_order_status(g.uid, o["order_id"], o["status_index"] + 1)  # 進度 +1
            changed = True  # 標記有改變
    if changed:  # 有改變才更新版本號
        db.bump_version(g.uid)  # 版本號 +1
    return jsonify(changed=changed, user=full_user(g.uid), version=db.get_version(g.uid))  # 回傳結果


@app.post("/api/orders/<order_id>/review")  # POST /api/orders/訂單編號/review：評價訂單
@login_required  # 必須登入
def review_order(order_id):  # 評價函式
    data = request.get_json(silent=True) or {}  # 讀取前端送來的 JSON
    order = db.get_order(g.uid, order_id)  # 讀取訂單
    if not order:  # 找不到
        return err("找不到訂單", 404, "not_found")  # 回傳 404
    if order["status_index"] < 3:  # 訂單還沒完成
        return err("訂單完成後才能評價")  # 不允許評價
    kind = "service" if data.get("type") == "service" else "store"  # 評價類型：服務或店家
    try:  # 嘗試轉換星數
        rating = max(1, min(5, int(data.get("rating", 5))))  # 星數限制在 1～5
    except (TypeError, ValueError):  # 不是數字
        rating = 5  # 預設 5 星
    review = {"rating": rating, "comment": str(data.get("comment") or "").strip()[:120],  # 組合評價：星數、留言（限 120 字）
              "reviewed_at": db.now_str()}  # 評價時間
    db.set_order_review(g.uid, order_id, kind, review)  # 寫入資料庫
    db.bump_version(g.uid)  # 版本號 +1
    return jsonify(user=full_user(g.uid), version=db.get_version(g.uid))  # 回傳最新資料


# ======================================================
# 後台統計頁（Python + Jinja 樣板產生，期末展示用）
# ======================================================
@app.get("/dashboard")  # GET /dashboard：後台統計頁
def dashboard():  # 後台函式
    admin_uid = read_admin_token(request.cookies.get(ADMIN_COOKIE))  # 從 Cookie 讀出後台通行證，驗證後取得管理員 id
    admin = db.get_user(admin_uid) if admin_uid else None  # 讀取這位管理員的資料
    if not is_admin(admin):  # 沒有通行證、通行證無效，或已經不是管理員
        return render_template("admin_denied.html"), 403  # 顯示「請用管理員帳號登入」頁面
    f = {k: request.args.get(k, "").strip() for k in ("field", "q", "from", "to", "min", "max")}  # 讀取網址上的篩選條件
    filtering = f["field"] in db.ORDER_SEARCH_FIELDS  # 是否有選擇篩選欄位
    orders = db.search_orders(f["field"], f["q"], f["from"], f["to"], f["min"], f["max"]) if filtering else None  # 有篩選才查詢
    code_blocks = [  # 要在後台顯示的 Python 程式碼（Python 直接讀取自己的原始碼）
        {"title": "app.py → dashboard()：處理 /dashboard 網址、產生這個頁面", "lines": code_lines(dashboard)},  # 本函式
        {"title": "db.py → stats()：用 SQL 從資料庫算出統計數字", "lines": code_lines(db.stats)},  # 統計函式
        {"title": "db.py → list_members()：用 SQL 列出會員清單", "lines": code_lines(db.list_members)},  # 會員清單函式
        {"title": "db.py → search_orders()：依下拉選單的欄位篩選訂單", "lines": code_lines(db.search_orders)},  # 訂單篩選函式
        {"title": "app.py → record_request()：每個請求完成後寫入下方的執行紀錄", "lines": code_lines(record_request)},  # 紀錄函式
    ]  # 清單結束
    return render_template("dashboard.html", s=db.stats(), restaurants=RESTAURANTS,  # 用 Jinja2 樣板產生後台網頁，填入統計資料
                           database="PostgreSQL" if db.IS_PG else "SQLite",  # 顯示目前使用的資料庫種類
                           code_blocks=code_blocks, request_log=list(REQUEST_LOG),  # 傳入程式碼與最近的請求紀錄
                           members=db.list_members(),  # 傳入會員清單（點「會員人數」卡片時顯示）
                           orders=orders if filtering else db.search_orders(limit=20),  # 訂單表：有篩選顯示結果，沒有就顯示最新 20 筆
                           filtering=filtering, f=f, search_fields=db.ORDER_SEARCH_FIELDS,  # 篩選狀態、目前條件、下拉選單選項
                           admin_name=admin["display_name"])  # 目前登入的管理員名稱（顯示在後台右上角）


IMAGE_DIR = os.path.join(BASE_DIR, "static", "images")  # 自備圖片資料夾：static/images
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")  # 支援的圖片副檔名


def use_local_images():  # 定義函式：有本機圖片就優先使用，取代外部網址（ImgBB 等）
    """把圖片命名為「餐點代號.jpg」（例如 m702.jpg）或「餐廳代號.jpg」（例如 r7.jpg，當餐廳封面）放進 static/images，
    啟動時 Python 會自動改用本機圖片，載入更快、也不會因外部圖床刪圖而消失。"""
    if not os.path.isdir(IMAGE_DIR):  # 資料夾不存在
        return 0  # 不處理
    files = {os.path.splitext(f)[0]: f for f in os.listdir(IMAGE_DIR) if f.lower().endswith(IMAGE_EXTS)}  # 建立「代號 → 檔名」對照表
    count = 0  # 計算替換了幾張
    for r in CATALOG["RESTAURANTS"]:  # 逐一處理每家餐廳
        if r["id"] in files:  # 有餐廳封面圖（例如 r7.jpg）
            r["cover"] = "/images/" + files[r["id"]]  # 改用本機封面
            count += 1  # 計數 +1
        for m in r.get("menu", []):  # 逐一處理每道餐點
            if m["id"] in files:  # 有這道餐點的圖（例如 m702.jpg）
                m["img"] = "/images/" + files[m["id"]]  # 改用本機圖片
                count += 1  # 計數 +1
    return count  # 回傳替換數量


print(f"[FoodOrder] 使用本機圖片 {use_local_images()} 張")  # 啟動時套用本機圖片，並在紀錄（Logs）中顯示數量
db.init_db(app)  # 程式啟動時：建立資料表與示範帳號


def seed_admin_account():  # 定義函式：建立（或更新）管理員帳號
    """預設帳號 teacher、密碼 teacher；想換密碼時，在 Render 設定環境變數 ADMIN_PASSWORD 即可，不用改程式。"""
    password = os.environ.get("ADMIN_PASSWORD", "").strip() or "teacher"  # 讀取管理員密碼，沒設定就用 teacher
    with app.app_context():  # 進入 Flask 環境才能使用資料庫
        pw_hash = generate_password_hash(password)  # 密碼加密成雜湊
        if db.user_exists(ADMIN_USERNAME):  # 帳號已存在
            db.set_password_and_provider(ADMIN_USERNAME, pw_hash, "admin")  # 更新密碼（改了環境變數就會換密碼）並確保是管理員
        else:  # 帳號不存在
            db.create_user(ADMIN_USERNAME, "系統管理員", provider="admin", password_hash=pw_hash)  # 建立管理員帳號
        db.close_db()  # 關閉資料庫連線
    print(f"[FoodOrder] 管理員帳號已就緒：{ADMIN_USERNAME}")  # 顯示在 Logs


seed_admin_account()  # 程式啟動時建立管理員帳號

if __name__ == "__main__":  # 只有直接執行 python app.py 時才進入（雲端用 gunicorn 啟動不會進來）
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)  # 啟動開發用伺服器，預設 port 5000，debug 模式會自動重新載入
