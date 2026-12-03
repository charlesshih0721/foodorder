# 美味快點：Python 用在哪裡、做了什麼

一句話：**網頁和 APK 只負責「畫面」，所有重要的事情都交給 Python 做。**

```
 使用者按按鈕（網頁 / APK）
        │  送出 JSON 請求，例如 POST /api/orders
        ▼
 ┌──────────────────── Python（Flask）────────────────────┐
 │ app.py      收到請求 → 檢查有沒有登入 → 檢查資料格式      │
 │ auth.py     驗證 Google 登入、簽發／檢查會員通行證        │
 │ pricing.py  重新計算價格（不相信前端送來的金額）           │
 │ db.py       讀寫資料庫（會員、購物車、訂單）               │
 └─────────────────────────────────────────────────────────┘
        │  回傳 JSON 結果
        ▼
 畫面更新；另一台裝置 4 秒內透過 /api/sync 發現資料變了 → 自動更新
```

## 四個 Python 檔案

| 檔案 | Python 在做什麼 | 報告時可以強調 |
|---|---|---|
| `app.py` | 網站伺服器本體：定義每個網址（路由）、讀取請求、檢查資料、回傳結果；用 Jinja2 產生網頁與後台頁 | 「整個網站就是一支 Python 程式」 |
| `auth.py` | 向 Google 伺服器確認 Google 登入是真的；用密鑰簽發 30 天有效的會員通行證；`@login_required` 擋住沒登入的請求 | 「前端沒辦法偽造身分」 |
| `pricing.py` | 讀取菜單，依配餐、飲料、食材加量、加購、VIP 折扣碼算出正確價格 | 「改瀏覽器裡的價格沒有用」 |
| `db.py` | 建立 users / orders 兩張資料表；新增、查詢、修改；每次修改把版本號 +1 | 「手機和電腦共用同一個資料庫」 |
| `tests/test_api.py` | 7 個自動化測試，確認上面功能都正確 | 「每次改程式都能自動檢查」 |

> 每個 `.py` 檔案的**每一行**後面都有中文註解，說明那一行的作用。

## 一個完整例子：手機按下「確定送出訂單」

1. 網頁送出 `POST /api/orders`，標頭帶著通行證。
2. `auth.py` 的 `login_required` 驗證通行證 → 知道是哪位會員。
3. `app.py` 的 `create_order()` 讀取購物車。
4. `pricing.py` 的 `reprice_cart()` 把每個餐點用菜單價格重算；`calculate_totals()` 算外送費、服務費、折扣。
5. `db.py` 的 `insert_order()` 寫入訂單、`update_user()` 清空購物車並把版本號 +1。
6. 回傳訂單給手機；電腦下一次 `/api/sync` 發現版本號不同，重新下載，畫面出現同一張訂單。

## 哪些部分不是 Python

| 部分 | 技術 | 原因 |
|---|---|---|
| 畫面 | HTML + Tailwind CSS + JavaScript | 瀏覽器只看得懂這些 |
| 跳出 Google 登入視窗 | Firebase（JavaScript） | Google 登入視窗必須在瀏覽器裡開；**但驗證是 Python 做的** |
| APK 外殼 | PWABuilder 產生的 TWA | 把網站包成 App，內容仍是同一個 Python 網站 |

## 你要先做的事（依順序）

1. **安裝 Python 3.10 以上**（python.org，安裝時勾選「Add Python to PATH」）。
2. 解壓專案，在資料夾打開終端機：`pip install flask requests`
3. 執行 `python app.py`，瀏覽器開 http://127.0.0.1:5000 ，用示範帳號試用。
4. 執行 `python -m unittest discover tests -v`，看到 7 個 OK。
5. 都正常後，再照 README 做：GitHub → Render → Firebase 授權網域 → PWABuilder 打包 APK。
