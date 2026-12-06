"""
auth.py ─ 登入驗證

【Python 在這裡的作用】
1. 前端用 Firebase 跳出 Google 登入視窗，拿到 Google 的 ID Token（一串加密憑證）。
2. 前端把 ID Token 送到 Python：POST /api/auth/google
3. Python 向 Google 伺服器查驗這個 Token 是真的，取得 Google UID、Email、名字、大頭貼。
4. Python 自己簽發一張「會員通行證（session token）」給前端，
   之後所有 API 都帶著 Authorization: Bearer <token>。
   手機 APK 和電腦網頁登入同一個 Google 帳號 → 對應到同一個會員 → 資料互通。
"""
import os  # 匯入 os：讀取環境變數
from functools import wraps  # 匯入 wraps：寫裝飾器時保留原函式名稱（Flask 路由需要）

import requests  # 匯入 requests：用來發送 HTTP 請求到 Google 驗證伺服器
from flask import current_app, g, jsonify, request  # 匯入 Flask 工具：目前的 app、請求暫存、JSON 回應、請求內容
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer  # 匯入簽章工具：產生／驗證防偽造的通行證

FIREBASE_API_KEY = os.environ.get("FIREBASE_API_KEY", "AIzaSyBC-ad131YpocBsZkWlRuD_T7HVfQmBlBw")  # Firebase 專案的 API 金鑰（向 Google 驗證時要附上）
TOKEN_MAX_AGE = 60 * 60 * 24 * 30  # 30 天  # 通行證有效期限：60 秒 × 60 分 × 24 小時 × 30 天


def _serializer():  # 定義函式：建立簽章器
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="foodorder-session")  # 用伺服器密鑰 SECRET_KEY 建立簽章器，沒有密鑰的人無法偽造


def issue_token(uid):  # 定義函式：簽發通行證
    return _serializer().dumps({"uid": uid})  # 把會員 id 加上數位簽章與時間，變成一串文字


def read_token(token):  # 定義函式：驗證通行證並取出會員 id
    try:  # 嘗試驗證
        return _serializer().loads(token, max_age=TOKEN_MAX_AGE).get("uid")  # 驗證簽章與期限都正確，回傳會員 id
    except (BadSignature, SignatureExpired):  # 簽章錯誤（被竄改）或已過期
        return None  # 回傳 None 代表無效


ADMIN_COOKIE = "fo_admin"  # 後台通行證的 Cookie 名稱
ADMIN_TOKEN_MAX_AGE = 60 * 60 * 12  # 後台通行證有效 12 小時


def _admin_serializer():  # 定義函式：後台通行證專用的簽章器
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="foodorder-admin")  # 用不同的 salt，一般會員通行證不能拿來當後台通行證


def issue_admin_token(uid):  # 定義函式：簽發後台通行證
    return _admin_serializer().dumps({"uid": uid})  # 把管理員 id 加上簽章與時間


def read_admin_token(token):  # 定義函式：驗證後台通行證，回傳管理員 id
    try:  # 嘗試驗證
        return _admin_serializer().loads(token or "", max_age=ADMIN_TOKEN_MAX_AGE).get("uid")  # 簽章正確且沒過期才回傳
    except (BadSignature, SignatureExpired):  # 被竄改或已過期
        return None  # 無效


def current_uid():  # 定義函式：從這次請求取得目前登入的會員 id
    header = request.headers.get("Authorization", "")  # 讀取 HTTP 標頭 Authorization
    if header.startswith("Bearer "):  # 格式必須是「Bearer 通行證」
        return read_token(header[7:].strip())  # 去掉前 7 個字「Bearer 」後驗證通行證
    return None  # 沒有帶通行證就回傳 None


def login_required(fn):  # 定義裝飾器：加在 API 上表示「必須登入才能用」
    @wraps(fn)  # 保留原函式的名稱與資訊
    def wrapper(*args, **kwargs):  # 包裝後的新函式
        uid = current_uid()  # 取得目前登入的會員 id
        if not uid:  # 沒有登入或通行證無效
            return jsonify(error="請先登入", code="unauthorized"), 401  # 回傳 401 未授權錯誤
        g.uid = uid  # 把會員 id 存到 g，API 函式裡可直接用 g.uid
        return fn(*args, **kwargs)  # 執行原本的 API 函式
    return wrapper  # 回傳包裝後的函式


class GoogleTokenError(Exception):  # 定義自訂錯誤類別：Google 驗證失敗時使用
    pass  # 不需要額外內容，沿用 Exception 的功能


def verify_google_id_token(id_token):  # 定義函式：向 Google 驗證 ID Token 是真的
    """
    用 Google 官方 REST API 驗證 Firebase（Google 登入）ID Token。
    Token 被竄改、過期或不是這個 Firebase 專案發的，Google 都會拒絕。
    """
    if current_app.config.get("TESTING") and id_token.startswith("test:"):  # 只有自動化測試模式才接受假的測試憑證
        _, uid, email = id_token.split(":", 2)  # 拆開「test:帳號:信箱」
        return {"google_uid": uid, "email": email, "name": email.split("@")[0], "picture": ""}  # 回傳假的 Google 資料（正式環境不會進入）

    try:  # 嘗試連線 Google
        resp = requests.post(  # 發送 POST 請求
            "https://identitytoolkit.googleapis.com/v1/accounts:lookup",  # Google 官方的帳號查詢 API 網址
            params={"key": FIREBASE_API_KEY},  # 網址參數附上專案 API 金鑰
            json={"idToken": id_token},  # 內容放入要驗證的 ID Token
            timeout=10,  # 最多等 10 秒
        )  # 請求結束
    except requests.RequestException as e:  # 網路連線失敗
        raise GoogleTokenError(f"無法連線 Google 驗證伺服器：{e}")  # 拋出驗證錯誤
    if resp.status_code != 200:  # Google 沒有回傳成功（代表 Token 無效）
        try:  # 嘗試讀出 Google 給的錯誤原因
            detail = resp.json().get("error", {}).get("message", "")  # 例如 INVALID_ID_TOKEN、API_KEY_HTTP_REFERRER_BLOCKED
        except ValueError:  # 回傳內容不是 JSON
            detail = resp.text[:120]  # 改取前 120 個字
        raise GoogleTokenError(f"Google 登入憑證驗證失敗（{detail or resp.status_code}）")  # 拋出驗證錯誤並附上原因
    users = resp.json().get("users") or []  # 取出 Google 回傳的使用者清單
    if not users:  # 清單是空的
        raise GoogleTokenError("Google 登入憑證無效")  # 拋出驗證錯誤
    info = users[0]  # 取出第一位（也是唯一一位）使用者資料
    google_provider = next((p for p in info.get("providerUserInfo", []) if p.get("providerId") == "google.com"), {})  # 找出 Google 登入方式的詳細資料，沒有就用空字典
    return {  # 回傳整理好的 Google 帳號資料
        "google_uid": info["localId"],  # Google（Firebase）帳號的唯一 id
        "email": (info.get("email") or google_provider.get("email") or "").lower(),  # Email（轉小寫）
        "name": info.get("displayName") or google_provider.get("displayName") or "",  # 顯示名稱
        "picture": info.get("photoUrl") or google_provider.get("photoUrl") or "",  # 大頭貼網址
    }  # 字典結束
