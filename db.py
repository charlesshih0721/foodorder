"""
db.py ─ 資料庫存取層

【Python 在這裡的作用】
* 本機：SQLite（單一檔案 foodorder.db，免安裝）
* Render 雲端：環境變數 DATABASE_URL=postgresql://... 時自動改用 PostgreSQL

所有會員資料與訂單都存在這裡，手機 APK 與電腦網頁連到同一台伺服器、
讀寫同一個資料庫，因此雙端資料自然互通。
"""
import json  # 匯入 json：清單、字典等資料要轉成文字才能存進資料庫欄位
import os  # 匯入 os：讀取環境變數（DATABASE_URL 等）與組合路徑
import sqlite3  # 匯入 sqlite3：Python 內建的 SQLite 資料庫工具
import time  # 匯入 time：產生「現在時間」字串
from flask import g  # 匯入 Flask 的 g：存放「這一次請求」專用的資料庫連線

DATABASE_URL = os.environ.get("DATABASE_URL", "")  # 讀取雲端資料庫連線字串，沒設定就是空字串
IS_PG = DATABASE_URL.startswith(("postgres://", "postgresql://"))  # 判斷是否要用 PostgreSQL（連線字串開頭是 postgres）
SQLITE_PATH = os.environ.get("SQLITE_PATH", os.path.join(os.path.dirname(__file__), "foodorder.db"))  # SQLite 檔案位置，預設在程式旁邊的 foodorder.db

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    uid            TEXT PRIMARY KEY,
    provider       TEXT NOT NULL DEFAULT 'local',   -- local / google / demo
    password_hash  TEXT,
    google_uid     TEXT UNIQUE,
    google_email   TEXT DEFAULT '',
    google_picture TEXT DEFAULT '',
    display_name   TEXT NOT NULL,
    phone          TEXT DEFAULT '',
    birthday       TEXT DEFAULT '',
    address        TEXT DEFAULT '',
    address_note   TEXT DEFAULT '',
    is_vip         INTEGER DEFAULT 0,
    carrier_code   TEXT DEFAULT '',
    favorites      TEXT DEFAULT '[]',
    cart           TEXT DEFAULT '[]',
    saved_cards    TEXT DEFAULT '[]',
    version        INTEGER DEFAULT 1,
    created_at     TEXT,
    updated_at     TEXT
);
CREATE TABLE IF NOT EXISTS orders (
    order_id         TEXT PRIMARY KEY,
    uid              TEXT NOT NULL REFERENCES users(uid),
    created_at       TEXT NOT NULL,
    delivery_mode    TEXT NOT NULL,
    delivery_address TEXT,
    payment_label    TEXT,
    invoice_label    TEXT,
    status_index     INTEGER DEFAULT 0,
    items            TEXT NOT NULL,
    subtotal         INTEGER,
    delivery_fee     INTEGER,
    service_fee      INTEGER,
    discount         INTEGER,
    total            INTEGER,
    promo_code       TEXT DEFAULT '',
    store_review     TEXT,
    service_review   TEXT
);
CREATE INDEX IF NOT EXISTS idx_orders_uid ON orders(uid);
"""  # 資料表結構（SQL）：users 會員表、orders 訂單表，以及加快「查某會員訂單」的索引

JSON_USER_FIELDS = ("favorites", "cart", "saved_cards")  # 會員表中以 JSON 文字儲存的欄位名稱


def now_str(offset_sec=0):  # 定義函式：產生「年-月-日 時:分」格式的時間字串
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(time.time() + offset_sec))  # 現在時間加上偏移秒數後，格式化成文字回傳


# ---------- 連線 ----------
def _connect():  # 定義函式：建立一條新的資料庫連線
    if IS_PG:  # 如果使用 PostgreSQL（雲端）
        import psycopg  # pip install "psycopg[binary]"  # 匯入 PostgreSQL 連線套件（只有雲端才需要，所以放在這裡才匯入）
        from psycopg.rows import dict_row  # 匯入 dict_row：讓查詢結果變成字典（用欄位名稱取值）
        url = DATABASE_URL.replace("postgres://", "postgresql://", 1)  # 把舊式開頭 postgres:// 統一改成 postgresql://
        return psycopg.connect(url, row_factory=dict_row)  # 連線到 PostgreSQL 並回傳連線物件
    conn = sqlite3.connect(SQLITE_PATH)  # 否則連線到本機 SQLite 檔案（檔案不存在會自動建立）
    conn.row_factory = sqlite3.Row  # 讓查詢結果可以用欄位名稱取值
    conn.execute("PRAGMA foreign_keys = ON")  # 開啟外鍵檢查（訂單一定要屬於存在的會員）
    return conn  # 回傳 SQLite 連線


def get_db():  # 定義函式：取得「這次請求」的資料庫連線
    if "db" not in g:  # 這次請求還沒有連線的話
        g.db = _connect()  # 建立連線並存到 g，同一次請求重複使用
    return g.db  # 回傳連線


def close_db(_exc=None):  # 定義函式：請求結束時關閉連線（app.py 會註冊這個函式）
    conn = g.pop("db", None)  # 從 g 取出連線並移除，沒有就是 None
    if conn is not None:  # 如果有連線
        conn.close()  # 關閉連線，釋放資源


def q(sql, params=(), one=False, commit=False):  # 定義共用查詢函式：執行一句 SQL 並回傳結果
    """執行 SQL。SQLite 用 ?，PostgreSQL 用 %s，這裡自動轉換。"""
    if IS_PG:  # 如果是 PostgreSQL
        sql = sql.replace("?", "%s")  # 把參數佔位符號 ? 換成 PostgreSQL 用的 %s
    conn = get_db()  # 取得資料庫連線
    cur = conn.cursor()  # 建立游標（用來執行 SQL）
    cur.execute(sql, params)  # 執行 SQL，參數另外傳入（防止 SQL 注入攻擊）
    rows = cur.fetchall() if cur.description else []  # 如果是查詢語句就取出所有結果，否則為空清單
    if commit:  # 如果是寫入動作
        conn.commit()  # 提交交易，資料才會真正存進資料庫
    rows = [dict(r) for r in rows]  # 每一列轉成一般字典，方便後續處理
    return (rows[0] if rows else None) if one else rows  # one=True 回傳第一筆（沒有就 None），否則回傳全部


def init_db(app):  # 定義函式：程式啟動時建立資料表與示範資料
    with app.app_context():  # 進入 Flask 應用程式環境（才能使用 g 與資料庫連線）
        conn = get_db()  # 取得資料庫連線
        if IS_PG:  # PostgreSQL 的做法
            with conn.cursor() as cur:  # 建立游標，用完自動關閉
                cur.execute(SCHEMA)  # 一次執行所有 CREATE TABLE 指令
            conn.commit()  # 提交
        else:  # SQLite 的做法
            conn.executescript(SCHEMA)  # 執行多句 SQL 腳本
            conn.commit()  # 提交
        seed_demo_users()  # 建立示範帳號 student01、student02（已存在就略過）
        close_db()  # 關閉連線


# ---------- 會員 ----------
def row_to_user(row):  # 定義函式：把資料庫的一列轉成前端要的會員物件
    if not row:  # 沒有資料
        return None  # 回傳 None
    u = dict(row)  # 複製成新的字典
    for k in JSON_USER_FIELDS:  # 處理 JSON 欄位
        u[k] = json.loads(u.get(k) or "[]")  # JSON 文字轉回 Python 清單
    u["is_vip"] = bool(u.get("is_vip"))  # 0/1 轉成 False/True
    u["username"] = u["uid"]  # 補上前端使用的 username 欄位
    u.pop("password_hash", None)  # 刪除密碼雜湊，絕不回傳給前端
    return u  # 回傳會員物件


def get_user(uid):  # 定義函式：用會員 id 查詢會員
    return row_to_user(q("SELECT * FROM users WHERE uid = ?", (uid,), one=True))  # 查詢一筆並轉成會員物件


def get_user_by_google(google_uid):  # 定義函式：用 Google 帳號 id 查詢會員
    return row_to_user(q("SELECT * FROM users WHERE google_uid = ?", (google_uid,), one=True))  # 查詢繫結此 Google 帳號的會員


def user_exists(uid):  # 定義函式：檢查帳號是否已存在
    return q("SELECT 1 AS x FROM users WHERE uid = ?", (uid,), one=True) is not None  # 查得到就回傳 True


def get_password_hash(uid):  # 定義函式：取得某帳號的密碼雜湊（登入比對用）
    row = q("SELECT password_hash FROM users WHERE uid = ?", (uid,), one=True)  # 查詢密碼雜湊欄位
    return row["password_hash"] if row else None  # 有資料就回傳雜湊，否則 None


def create_user(uid, display_name, provider="local", password_hash=None, **fields):  # 定義函式：新增一位會員
    data = {  # 預設欄位值
        "phone": "", "birthday": "", "address": "", "address_note": "", "is_vip": 0,  # 基本資料預設空白、非 VIP
        "carrier_code": "", "favorites": [], "cart": [], "saved_cards": [],  # 載具、收藏、購物車、信用卡預設空的
        "google_uid": None, "google_email": "", "google_picture": "",  # Google 繫結資料預設沒有
    }  # 字典結束
    data.update(fields)  # 用呼叫者傳入的欄位覆蓋預設值
    for k in JSON_USER_FIELDS:  # 處理 JSON 欄位
        data[k] = json.dumps(data[k], ensure_ascii=False)  # Python 清單轉成 JSON 文字（保留中文）
    data["is_vip"] = 1 if data["is_vip"] else 0  # True/False 轉成資料庫用的 1/0
    cols = ["uid", "provider", "password_hash", "display_name", "created_at", "updated_at"] + list(data.keys())  # 組出所有欄位名稱
    vals = [uid, provider, password_hash, display_name, now_str(), now_str()] + list(data.values())  # 組出對應的值
    q(f"INSERT INTO users ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals, commit=True)  # 執行 INSERT 寫入新會員
    return get_user(uid)  # 回傳剛建立的會員資料


UPDATABLE = {"display_name", "phone", "birthday", "address", "address_note", "is_vip",  # 允許被修改的欄位（白名單，第 1 行）
             "carrier_code", "favorites", "cart", "saved_cards",  # 白名單第 2 行
             "google_uid", "google_email", "google_picture"}  # 白名單第 3 行：密碼、uid 等欄位不在名單內，不能被改


def set_password_and_provider(uid, password_hash, provider):  # 定義函式：直接設定密碼雜湊與帳號類型（只給管理員帳號使用）
    q("UPDATE users SET password_hash = ?, provider = ?, updated_at = ? WHERE uid = ?",  # 更新兩個欄位的 SQL
      (password_hash, provider, now_str(), uid), commit=True)  # 傳入參數並提交


def update_user(uid, **fields):  # 定義函式：修改會員資料
    """更新欄位並把 version + 1，其他裝置輪詢時就會發現資料變了。"""
    sets, vals = [], []  # 準備 SQL 的 SET 片段與對應值
    for k, v in fields.items():  # 逐一處理要修改的欄位
        if k not in UPDATABLE:  # 不在白名單的欄位
            continue  # 直接忽略
        if k in JSON_USER_FIELDS:  # JSON 欄位
            v = json.dumps(v, ensure_ascii=False)  # 轉成 JSON 文字
        if k == "is_vip":  # VIP 欄位
            v = 1 if v else 0  # 轉成 1/0
        sets.append(f"{k} = ?")  # 加入「欄位 = ?」
        vals.append(v)  # 加入對應的值
    sets += ["version = version + 1", "updated_at = ?"]  # 版本號 +1（雙端同步的關鍵），並更新修改時間
    vals += [now_str(), uid]  # 加入修改時間與會員 id
    q(f"UPDATE users SET {', '.join(sets)} WHERE uid = ?", vals, commit=True)  # 執行 UPDATE
    return get_user(uid)  # 回傳更新後的會員資料


def bump_version(uid):  # 定義函式：只把版本號 +1（訂單有變動時使用）
    q("UPDATE users SET version = version + 1, updated_at = ? WHERE uid = ?", (now_str(), uid), commit=True)  # 版本號 +1


def get_version(uid):  # 定義函式：查詢會員目前的資料版本號
    row = q("SELECT version FROM users WHERE uid = ?", (uid,), one=True)  # 查詢 version 欄位
    return row["version"] if row else 0  # 回傳版本號，查不到回傳 0


# ---------- 訂單 ----------
def row_to_order(row):  # 定義函式：把資料庫的一列轉成訂單物件
    o = dict(row)  # 複製成字典
    o["items"] = json.loads(o["items"])  # 餐點明細從 JSON 文字轉回清單
    for k in ("store_review", "service_review"):  # 兩種評價欄位
        o[k] = json.loads(o[k]) if o.get(k) else None  # 有評價就轉回字典，沒有就 None
    return o  # 回傳訂單物件


def list_orders(uid):  # 定義函式：取得某會員的所有訂單
    rows = q("SELECT * FROM orders WHERE uid = ? ORDER BY created_at DESC, order_id DESC", (uid,))  # 查詢並依時間由新到舊排序
    return [row_to_order(r) for r in rows]  # 每一列轉成訂單物件


def get_order(uid, order_id):  # 定義函式：取得某會員的某一張訂單
    row = q("SELECT * FROM orders WHERE uid = ? AND order_id = ?", (uid, order_id), one=True)  # 同時比對會員 id，避免看到別人的訂單
    return row_to_order(row) if row else None  # 找到就轉換，否則 None


def insert_order(uid, order):  # 定義函式：新增一張訂單
    o = dict(order)  # 複製訂單資料
    o["items"] = json.dumps(o["items"], ensure_ascii=False)  # 餐點明細轉成 JSON 文字
    cols = ["uid", "order_id", "created_at", "delivery_mode", "delivery_address", "payment_label",  # 要寫入的欄位（第 1 行）
            "invoice_label", "status_index", "items", "subtotal", "delivery_fee", "service_fee",  # 欄位（第 2 行）
            "discount", "total", "promo_code"]  # 欄位（第 3 行）
    vals = [uid] + [o.get(c) for c in cols[1:]]  # 依欄位順序取出對應的值
    q(f"INSERT INTO orders ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals, commit=True)  # 執行 INSERT 寫入訂單


def set_order_status(uid, order_id, status_index):  # 定義函式：修改訂單進度
    q("UPDATE orders SET status_index = ? WHERE uid = ? AND order_id = ?",  # UPDATE 訂單狀態的 SQL
      (status_index, uid, order_id), commit=True)  # 傳入新狀態、會員 id、訂單編號並提交


def set_order_review(uid, order_id, kind, review):  # 定義函式：儲存訂單評價
    col = "store_review" if kind == "store" else "service_review"  # 決定要寫入店家評價或服務評價欄位
    q(f"UPDATE orders SET {col} = ? WHERE uid = ? AND order_id = ?",  # UPDATE 評價欄位的 SQL
      (json.dumps(review, ensure_ascii=False), uid, order_id), commit=True)  # 評價轉成 JSON 文字後寫入並提交


def stats():  # 定義函式：給 /dashboard 後台用的統計資料
    """給 /dashboard 簡報展示用的統計。"""
    users = q("SELECT COUNT(*) AS n FROM users", one=True)["n"]  # 計算會員總數
    orders = q("SELECT COUNT(*) AS n, COALESCE(SUM(total),0) AS revenue FROM orders", one=True)  # 計算訂單數與總營業額（沒有訂單時為 0）
    recent = [row_to_order(r) for r in q("SELECT * FROM orders ORDER BY created_at DESC LIMIT 20")]  # 取出最新 20 筆訂單
    return {"users": users, "orders": orders["n"], "revenue": orders["revenue"], "recent": recent}  # 回傳統計結果


ORDER_SEARCH_FIELDS = {  # 後台訂單篩選：下拉選單可以選的欄位
    "order_id": "訂單編號", "date": "時間日期", "member": "會員", "items": "餐點",  # 文字、日期類欄位
    "mode": "方式", "status": "狀態", "amount": "金額",  # 選項、數字類欄位
}  # 字典結束


def to_int(value):  # 定義函式：把文字轉成整數，空白或格式錯誤就回傳 None
    try:  # 嘗試轉換
        return int(str(value).strip())  # 去空白後轉成整數
    except (TypeError, ValueError):  # 轉換失敗
        return None  # 代表「沒有填」


def search_orders(field="", keyword="", date_from="", date_to="", amount_min="", amount_max="", limit=100):  # 定義函式：依後台選的欄位篩選訂單
    """後台訂單篩選。所有條件都用 ? 參數傳給資料庫，不直接把文字拼進 SQL（防止 SQL 注入攻擊）。"""
    where, params = [], []  # where：SQL 條件；params：對應的參數值
    kw = (keyword or "").strip()  # 去掉前後空白的關鍵字
    if field == "order_id" and kw:  # 依訂單編號
        where.append("LOWER(o.order_id) LIKE LOWER(?)")  # 不分大小寫的部分比對
        params.append(f"%{kw}%")  # 前後加 % 代表「包含」
    elif field == "member" and kw:  # 依會員（名稱或帳號）
        where.append("(LOWER(u.display_name) LIKE LOWER(?) OR LOWER(o.uid) LIKE LOWER(?))")  # 比對名稱或帳號
        params += [f"%{kw}%", f"%{kw}%"]  # 兩個 ? 各給一個值
    elif field == "items" and kw:  # 依餐點名稱
        where.append("LOWER(o.items) LIKE LOWER(?)")  # 餐點明細存成 JSON 文字，直接比對文字
        params.append(f"%{kw}%")  # 包含關鍵字
    elif field == "mode" and kw in ("delivery", "pickup"):  # 依方式（外送 / 自取）
        where.append("o.delivery_mode = ?")  # 完全相等
        params.append(kw)  # delivery 或 pickup
    elif field == "status" and to_int(kw) in (0, 1, 2, 3):  # 依狀態（0～3）
        where.append("o.status_index = ?")  # 完全相等
        params.append(to_int(kw))  # 狀態編號
    elif field == "date":  # 依時間日期（區間）
        if date_from:  # 有填開始日期
            where.append("SUBSTR(o.created_at, 1, 10) >= ?")  # 取「YYYY-MM-DD」部分比較
            params.append(date_from)  # 開始日期
        if date_to:  # 有填結束日期
            where.append("SUBSTR(o.created_at, 1, 10) <= ?")  # 不晚於結束日期
            params.append(date_to)  # 結束日期
    elif field == "amount":  # 依金額（區間）
        lo, hi = to_int(amount_min), to_int(amount_max)  # 最低、最高金額
        if lo is not None and hi is not None and lo > hi:  # 填反了
            lo, hi = hi, lo  # 自動對調
        if lo is not None:  # 有填最低金額
            where.append("o.total >= ?")  # 大於等於
            params.append(lo)  # 最低金額
        if hi is not None:  # 有填最高金額
            where.append("o.total <= ?")  # 小於等於
            params.append(hi)  # 最高金額
    sql = ("SELECT o.*, u.display_name AS member_name FROM orders o "  # 查訂單，並帶出會員名稱
           "LEFT JOIN users u ON u.uid = o.uid")  # 用 LEFT JOIN 接上會員表
    if where:  # 有任何篩選條件
        sql += " WHERE " + " AND ".join(where)  # 所有條件都要符合
    sql += f" ORDER BY o.created_at DESC, o.order_id DESC LIMIT {int(limit)}"  # 新的在前，最多 limit 筆
    return [row_to_order(r) for r in q(sql, params)]  # 執行查詢並轉成訂單物件


def mask_email(email):  # 定義函式：把 Email 部分遮蔽，後台只顯示前兩個字（保護會員隱私）
    if not email or "@" not in email:  # 沒有 Email
        return ""  # 回傳空字串
    name, domain = email.split("@", 1)  # 拆成帳號與網域兩部分
    return name[:2] + "***@" + domain  # 例如 charles@gmail.com → ch***@gmail.com


def list_members():  # 定義函式：給後台「會員清單」用，列出所有會員與各自的訂單數、消費金額
    rows = q("""
        SELECT u.uid, u.display_name, u.provider, u.google_email, u.is_vip, u.created_at,
               COUNT(o.order_id) AS order_count, COALESCE(SUM(o.total), 0) AS spent
        FROM users u LEFT JOIN orders o ON o.uid = u.uid
        GROUP BY u.uid, u.display_name, u.provider, u.google_email, u.is_vip, u.created_at
        ORDER BY u.created_at DESC
    """)  # 用 LEFT JOIN 把會員表和訂單表接起來，沒有訂單的會員也會列出
    provider_names = {"google": "Google 登入", "local": "帳號密碼", "demo": "示範帳號"}  # 登入方式的中文名稱
    return [{  # 整理每一位會員要顯示的欄位
        "name": r["display_name"],  # 顯示名稱
        "account": mask_email(r["google_email"]) if r["provider"] == "google" else "@" + r["uid"],  # Google 會員顯示遮蔽後的 Email，其他顯示帳號
        "provider": provider_names.get(r["provider"], r["provider"]),  # 登入方式
        "is_vip": bool(r["is_vip"]),  # 是否為 VIP
        "google_bound": bool(r["google_email"]),  # 是否已繫結 Google
        "orders": r["order_count"],  # 訂單數
        "spent": r["spent"],  # 累計消費
        "created_at": r["created_at"] or "",  # 註冊時間
    } for r in rows]  # 每一列資料都轉換一次


# ---------- 示範帳號 ----------
DEFAULT_CARDS = [  # 示範用的信用卡（只有卡別與末四碼）
    {"id": "c1", "brand": "VISA", "last4": "4242", "expiry": "08/28"},  # 第 1 張示範卡
    {"id": "c2", "brand": "Mastercard", "last4": "8819", "expiry": "11/27"},  # 第 2 張示範卡
    {"id": "c3", "brand": "JCB", "last4": "3528", "expiry": "04/29"},  # 第 3 張示範卡
]  # 清單結束


def seed_demo_users():  # 定義函式：建立兩個示範帳號與歷史訂單
    if not user_exists("student01"):  # student01 還不存在才建立
        create_user(  # 建立會員
            "student01", "王小明", provider="demo",  # 帳號、名稱、帳號來源
            phone="0912345678", birthday="2003-05-18",  # 電話、生日
            address="台中市霧峰區吉峰東路168號（朝陽科技大學）", address_note="放警衛室，抵達請致電",  # 地址、備註
            carrier_code="/AB12345", saved_cards=DEFAULT_CARDS, favorites=["r7", "r2"],  # 載具、信用卡、口袋名單
        )  # create_user 結束
        insert_order("student01", {  # 為 student01 建立一筆歷史訂單
            "order_id": "ORD-DEMO-001", "created_at": now_str(-86400), "delivery_mode": "delivery",  # 訂單編號、一天前、外送
            "delivery_address": "台中市霧峰區吉峰東路168號（朝陽科技大學）",  # 外送地址
            "payment_label": "貨到付款（現金）", "invoice_label": "手機條碼載具 /AB12345", "status_index": 3,  # 付款、發票、已送達
            "items": [{  # 餐點明細
                "restaurant_id": "r2", "restaurant_name": "茶語軒手搖專門店（霧峰樹仁店）",  # 餐廳
                "restaurant_category": "手搖飲", "item_id": "m201", "name": "黑糖珍珠鮮奶茶",  # 分類與餐點
                "category": "飲料", "base_price": 70, "unit_price": 80, "qty": 2,  # 價格與數量
                "ice": "微冰", "sugar": "微糖", "addons": ["加黑糖珍珠"], "note": "",  # 客製化內容
                "selection": {"addons": ["加黑糖珍珠"]},  # 結構化選項（再次點購時伺服器重新計價用）
            }],  # 餐點明細結束
            "subtotal": 160, "delivery_fee": 39, "service_fee": 15, "discount": 0, "total": 214, "promo_code": "",  # 金額明細
        })  # insert_order 結束
    if not user_exists("student02"):  # student02 還不存在才建立
        create_user(  # 建立會員
            "student02", "林佳穎", provider="demo", is_vip=True,  # 帳號、名稱、來源、VIP 會員
            phone="0988765432", birthday="2002-11-08",  # 電話、生日
            address="台中市霧峰區柳豐路500號（亞洲大學）", address_note="管理學院一樓大廳",  # 地址、備註
            carrier_code="/VIP2026", saved_cards=DEFAULT_CARDS, favorites=["r7", "r11", "r4"],  # 載具、信用卡、口袋名單
        )  # create_user 結束
        insert_order("student02", {  # 為 student02 建立一筆歷史訂單
            "order_id": "ORD-DEMO-002", "created_at": now_str(-172800), "delivery_mode": "delivery",  # 訂單編號、兩天前、外送
            "delivery_address": "台中市霧峰區柳豐路500號（亞洲大學）",  # 外送地址
            "payment_label": "LINE Pay", "invoice_label": "手機條碼載具 /VIP2026", "status_index": 3,  # 付款、發票、已送達
            "items": [{  # 餐點明細
                "restaurant_id": "r7", "restaurant_name": "麥當勞 McDonald's（霧峰中正店）",  # 餐廳
                "restaurant_category": "速食", "item_id": "m701", "name": "大麥克®",  # 分類與餐點
                "category": "超值全餐", "base_price": 78, "unit_price": 143, "qty": 2,  # 價格與數量
                "ice": "熱飲／不適用", "sugar": "無糖／不適用",  # 非飲品
                "addons": ["A 經典配餐（可口可樂（中））"], "note": "",  # 配餐文字
                "selection": {"combo_id": "classic", "drink": "可口可樂（中）", "addons": []},  # 結構化選項
            }],  # 餐點明細結束
            "subtotal": 286, "delivery_fee": 0, "service_fee": 0, "discount": 43, "total": 243,  # VIP 免運、PRO85 折 43 元
            "promo_code": "PRO85",  # 使用的折扣碼
        })  # insert_order 結束
