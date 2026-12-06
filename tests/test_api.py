"""
自動化測試：python -m unittest discover tests -v

【Python 在這裡的作用】
用程式自動驗證登入、雙端同步、伺服器端計價、結帳、評價等核心功能都正確，
每次修改程式後跑一次，就能確定沒有改壞。
"""
import os  # 匯入 os：設定環境變數、處理路徑
import sys  # 匯入 sys：修改模組搜尋路徑
import tempfile  # 匯入 tempfile：建立暫存檔，測試用的資料庫不會弄髒正式資料
import unittest  # 匯入 unittest：Python 內建的測試框架

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 把專案根目錄加入搜尋路徑，才能 import app
_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)  # 建立一個暫存的 .db 檔
os.environ["SQLITE_PATH"] = _tmp.name  # 讓程式使用這個暫存資料庫
os.environ.pop("DATABASE_URL", None)  # 移除雲端資料庫設定，確保測試用 SQLite

import app as app_module  # noqa: E402  # 匯入主程式（必須在設定環境變數之後）

app_module.app.config["TESTING"] = True  # 開啟測試模式（允許使用假的 Google 憑證）


class FoodOrderApiTest(unittest.TestCase):  # 定義測試類別，每個 test_ 開頭的方法就是一項測試
    def setUp(self):  # 每項測試開始前都會執行
        self.c = app_module.app.test_client()  # 建立測試用的假瀏覽器，可以直接呼叫 API

    def auth(self, token):  # 輔助函式：產生帶通行證的 HTTP 標頭
        return {"Authorization": f"Bearer {token}"}  # 回傳標頭字典

    def login_demo(self, account="student01"):  # 輔助函式：用示範帳號登入
        r = self.c.post("/api/auth/demo", json={"account": account})  # 呼叫示範登入 API
        self.assertEqual(r.status_code, 200)  # 確認回應成功
        return r.get_json()["token"]  # 回傳通行證

    def test_requires_login(self):  # 測試：沒登入不能看會員資料
        self.assertEqual(self.c.get("/api/me").status_code, 401)  # 不帶通行證 → 401
        self.assertEqual(self.c.get("/api/me", headers=self.auth("forged")).status_code, 401)  # 偽造通行證 → 401

    def test_demo_user_has_seed_order(self):  # 測試：示範帳號有預設資料
        tok = self.login_demo("student02")  # 登入 student02
        user = self.c.get("/api/me", headers=self.auth(tok)).get_json()["user"]  # 取得會員資料
        self.assertTrue(user["is_vip"])  # 確認是 VIP
        self.assertEqual(user["orders"][0]["order_id"], "ORD-DEMO-002")  # 確認有示範訂單

    def test_register_and_password_login(self):  # 測試：註冊與密碼登入
        body = {"username": "amy2026", "password": "secret1", "display_name": "陳小美",  # 註冊資料（第 1 行）
                "phone": "0911222333", "birthday": "2004-01-01",  # 註冊資料（第 2 行）
                "card": {"brand": "VISA", "last4": "1111", "expiry": "12/29", "number": "4111111111111111"}}  # 故意附上完整卡號
        r = self.c.post("/api/auth/register", json=body)  # 呼叫註冊 API
        self.assertEqual(r.status_code, 201, r.get_json())  # 確認註冊成功
        cards = r.get_json()["user"]["saved_cards"]  # 取出儲存的信用卡
        self.assertNotIn("number", cards[0])  # 完整卡號不會被保存
        self.assertEqual(self.c.post("/api/auth/register", json=body).status_code, 409)  # 重複註冊 → 409
        self.assertEqual(self.c.post("/api/auth/login", json={"username": "amy2026", "password": "wrong"}).status_code, 401)  # 密碼錯誤 → 401
        self.assertEqual(self.c.post("/api/auth/login", json={"username": "amy2026", "password": "secret1"}).status_code, 200)  # 密碼正確 → 200

    def test_google_login_same_account_on_two_devices(self):  # 測試：雙端互通
        """電腦與手機各自用同一個 Google 帳號登入 → 同一個會員 → 資料互通"""
        pc = self.c.post("/api/auth/google", json={"id_token": "test:GUID123:me@gmail.com"}).get_json()  # 模擬電腦用 Google 登入
        phone = self.c.post("/api/auth/google", json={"id_token": "test:GUID123:me@gmail.com"}).get_json()  # 模擬手機用同一個 Google 登入
        self.assertEqual(pc["user"]["uid"], phone["user"]["uid"])  # 確認是同一個會員
        self.assertTrue(pc["new_user"])  # 第一次 Google 登入 = 用 Google 註冊新會員
        self.assertFalse(phone["new_user"])  # 第二次登入是舊會員

        v0 = self.c.get("/api/sync", headers=self.auth(phone["token"])).get_json()["version"]  # 手機記下目前版本號
        self.c.patch("/api/me", headers=self.auth(pc["token"]), json={"favorites": ["r11", "zzz"]})  # 電腦修改口袋名單（含一個不存在的餐廳）
        v1 = self.c.get("/api/sync", headers=self.auth(phone["token"])).get_json()["version"]  # 手機再查一次版本號
        self.assertGreater(v1, v0)  # 手機發現版本變了
        fav = self.c.get("/api/me", headers=self.auth(phone["token"])).get_json()["user"]["favorites"]  # 手機重新下載資料
        self.assertEqual(fav, ["r11"])  # 不存在的餐廳被伺服器過濾掉

    def test_server_side_pricing_ignores_tampered_price(self):  # 測試：竄改價格無效
        tok = self.login_demo("student01")  # 登入一般會員
        cart = [{  # 準備一個被竄改價格的購物車
            "item_id": "m701", "qty": 1, "unit_price": 1,  # 竄改成 $1
            "addons": [], "selection": {"combo_id": "classic", "drink": "熱美式咖啡（+$10）",  # 選了配餐與加價飲料
                                        "upsize_fries": True, "ingredients": {"切達吉事片": 2},  # 升級大薯、起司加量
                                        "addons": ["加購蘋果派"]},  # 加購蘋果派
        }]  # 購物車結束
        r = self.c.post("/api/orders", headers=self.auth(tok),  # 呼叫結帳 API
                        json={"cart": cart, "delivery_mode": "delivery", "promo_code": "PRO85"})  # 一般會員也試著用 VIP 折扣碼
        self.assertEqual(r.status_code, 201, r.get_json())  # 確認訂單建立成功
        order = r.get_json()["order"]  # 取出訂單
        # 78 大麥克 + 40 蘋果派 + 65 配餐 + 10 熱美式 + 16 大薯 + 15 起司加量 = 224
        self.assertEqual(order["items"][0]["unit_price"], 224)  # 確認伺服器算出正確單價
        self.assertEqual(order["discount"], 0)  # 非 VIP 不能用 PRO85
        self.assertEqual(order["total"], 224 + 39 + 15)  # 總額 = 餐點 + 外送費 + 服務費
        self.assertEqual(r.get_json()["user"]["cart"], [])  # 結帳後購物車被清空

    def test_vip_promo_and_order_flow(self):  # 測試：VIP 折扣與訂單流程
        tok = self.login_demo("student02")  # 登入 VIP 會員
        cart = [{"item_id": "m201", "qty": 2, "selection": {"addons": ["加黑糖珍珠"]}}]  # 兩杯珍奶加珍珠
        order = self.c.post("/api/orders", headers=self.auth(tok),  # 呼叫結帳 API
                            json={"cart": cart, "delivery_mode": "pickup", "promo_code": "pro85"}).get_json()["order"]  # 自取 + 小寫折扣碼
        self.assertEqual(order["subtotal"], 160)  # (70+10)×2 = 160
        self.assertEqual(order["discount"], 24)  # 160 × 15% = 24
        self.assertEqual(order["total"], 136)  # 160 − 24 = 136（VIP 免外送費與服務費）
        oid = order["order_id"]  # 記下訂單編號
        self.assertEqual(self.c.post(f"/api/orders/{oid}/review", headers=self.auth(tok),  # 訂單未完成就評價
                                     json={"type": "store", "rating": 5}).status_code, 400)  # → 400 不允許
        for _ in range(3):  # 推進 3 次
            self.c.post(f"/api/orders/{oid}/advance", headers=self.auth(tok))  # 呼叫推進進度 API
        r = self.c.post(f"/api/orders/{oid}/review", headers=self.auth(tok),  # 訂單完成後評價
                        json={"type": "store", "rating": 4, "comment": "好吃"})  # 4 星、留言「好吃」
        saved = next(o for o in r.get_json()["user"]["orders"] if o["order_id"] == oid)  # 找出這張訂單
        self.assertEqual(saved["status_index"], 3)  # 確認已完成
        self.assertEqual(saved["store_review"]["rating"], 4)  # 確認評價已儲存

    def test_admin_only_dashboard(self):  # 測試：只有管理員帳號能進後台
        self.assertEqual(self.c.get("/dashboard").status_code, 403)  # 沒登入 → 403
        self.assertEqual(self.c.get("/dashboard?key=demo").status_code, 403)  # 舊的網址密碼已經無效
        tok = self.login_demo()  # 一般會員登入
        self.assertFalse(self.c.get("/api/me", headers=self.auth(tok)).get_json()["user"]["is_admin"])  # 一般會員不是管理員
        self.assertEqual(self.c.post("/api/admin/session", headers=self.auth(tok)).status_code, 403)  # 一般會員申請後台 → 403
        self.assertEqual(self.c.post("/api/auth/register", json={"username": "teacher", "password": "x123456",  # 一般人想註冊 teacher 這個名稱
                                                            "display_name": "冒充", "phone": "0911111111"}).status_code, 409)  # → 409 不允許
        r = self.c.post("/api/auth/login", json={"username": "teacher", "password": "teacher"})  # 管理員登入（帳號 teacher、密碼 teacher）
        self.assertEqual(r.status_code, 200)  # 登入成功
        admin_tok = r.get_json()["token"]  # 取得通行證
        self.assertTrue(r.get_json()["user"]["is_admin"])  # 前端會看到 is_admin = True
        self.assertEqual(self.c.post("/api/admin/session", headers=self.auth(admin_tok)).status_code, 200)  # 申請後台通行證成功（存成 Cookie）
        page = self.c.get("/dashboard")  # 帶著 Cookie 打開後台
        self.assertEqual(page.status_code, 200)  # 可以進入
        self.assertIn("系統管理員", page.get_data(as_text=True))  # 右上角顯示管理員名稱
        self.c.post("/api/admin/logout")  # 登出
        self.assertEqual(self.c.get("/dashboard").status_code, 403)  # 登出後就進不去了

    def test_validation(self):  # 測試：伺服器會檢查資料格式
        tok = self.login_demo()  # 登入
        self.assertEqual(self.c.patch("/api/me", headers=self.auth(tok), json={"phone": "123"}).status_code, 400)  # 錯誤電話 → 400
        self.assertEqual(self.c.patch("/api/me", headers=self.auth(tok), json={"carrier_code": "/bad"}).status_code, 400)  # 錯誤載具 → 400


if __name__ == "__main__":  # 直接執行這個檔案時
    unittest.main()  # 執行所有測試
