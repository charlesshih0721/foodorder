"""
pricing.py ─ 菜單資料與「伺服器端計價」

【Python 在這裡的作用】
前端畫面上顯示的價格只是參考；真正寫進訂單的金額一律由這支 Python 程式重新計算，
避免使用者在瀏覽器竄改價格（例如把 $78 的大麥克改成 $1）。
"""
import json  # 匯入 json 模組：用來讀取 catalog.json 菜單檔
import re  # 匯入 re（正規表示式）模組：用來從飲料名稱中找出「+$10」這種加價文字
from pathlib import Path  # 匯入 Path：用來組合檔案路徑，Windows / Linux 都通用

CATALOG_PATH = Path(__file__).parent / "data" / "catalog.json"  # 菜單檔的位置：這支程式所在資料夾底下的 data/catalog.json

with open(CATALOG_PATH, encoding="utf-8") as f:  # 用 UTF-8 編碼打開菜單檔（中文才不會變亂碼），with 會在結束時自動關檔
    CATALOG = json.load(f)  # 把 JSON 文字轉成 Python 字典，存成全域變數 CATALOG

PRICING = CATALOG["PRICING"]  # 取出價格規則：外送費、服務費、VIP 折扣碼
RESTAURANTS = {r["id"]: r for r in CATALOG["RESTAURANTS"]}  # 把餐廳清單轉成「餐廳 id → 餐廳資料」的字典，查詢比較快
MENU_INDEX = {}  # 建立空字典：之後存「餐點 id → (餐廳, 餐點)」
for _r in CATALOG["RESTAURANTS"]:  # 逐一走訪每一家餐廳
    for _m in _r.get("menu", []):  # 逐一走訪這家餐廳的每一道餐點（沒有菜單就用空清單）
        MENU_INDEX[_m["id"]] = (_r, _m)  # 記錄這道餐點屬於哪家餐廳，結帳時用餐點 id 就能直接查到

_EXTRA_RE = re.compile(r"\+\$(\d+)")  # 預先編譯正規表示式：找出「+$數字」並把數字抓出來


def addon_map_for(restaurant):  # 定義函式：取得某家餐廳的「加購項目 → 價格」對照表
    """餐廳專屬加購，沒有的話就用分類共用加購。"""
    return restaurant.get("custom_addons") or CATALOG["CATEGORY_ADDONS"].get(restaurant["category"], {})  # 優先用餐廳自己的加購表，沒有就用同分類的共用加購表，都沒有回傳空字典


def price_cart_item(item):  # 定義函式：計算購物車中「一個品項」的正確單價
    """
    依照 item["selection"] 重新計算單價，回傳 (unit_price, restaurant, menu_item)。
    selection 格式：
      {
        "combo_id": "classic",          # 配餐（麥當勞/肯德基/必勝客）
        "drink": "可口可樂（中）",        # 配餐飲料（名稱含 +$N 代表加價）
        "upsize_fries": true,            # 薯條升級
        "ingredients": {"切達吉事片": 2},  # 食材 0/1/2
        "addons": ["加購蘋果派"]          # 額外加購
      }
    找不到的餐點回傳 None。
    """
    found = MENU_INDEX.get(item.get("item_id"))  # 用前端傳來的餐點 id 去菜單索引查詢
    if not found:  # 如果查不到（餐點不存在或被竄改）
        return None  # 回傳 None，代表這個品項無效
    rest, menu_item = found  # 拆開查到的結果：餐廳資料、餐點資料
    sel = item.get("selection") or {}  # 取出使用者的客製化選擇，沒有就當作空字典
    price = int(menu_item["price"])  # 起始價格 = 菜單上的原價（以伺服器資料為準，不看前端）

    # 1) 額外加購
    amap = addon_map_for(rest)  # 取得這家餐廳的加購價目表
    addon_labels = sel.get("addons")  # 取出使用者勾選的加購項目名稱
    if addon_labels is None:  # 舊資料沒有 selection 欄位時
        addon_labels = [a for a in item.get("addons", []) if a in amap]  # 改從文字標籤中挑出存在於價目表的加購項目
    for label in addon_labels:  # 逐一處理每個加購項目
        if label in amap:  # 只承認價目表上真的有的項目（防止亂填）
            price += int(amap[label])  # 加上該加購的價格

    # 2) 配餐
    brand = rest.get("combo_brand")  # 取得餐廳的配餐品牌代號（mcd / kfc / pizzahut），沒有就是 None
    combo_id = sel.get("combo_id", "single")  # 取得使用者選的配餐，預設為單點
    if menu_item.get("allow_combo") and brand and combo_id != "single":  # 只有「可配餐的餐點」且「有選配餐」才計算
        combo = next((c for c in CATALOG["BRAND_COMBOS"].get(brand, []) if c["id"] == combo_id), None)  # 在該品牌的配餐清單中找出對應配餐，找不到就是 None
        if combo:  # 找到配餐才加價
            price += int(combo["price"])  # 加上配餐價格
            drink = sel.get("drink", "")  # 取出選擇的配餐飲料
            if drink in CATALOG["BRAND_DRINKS"].get(brand, []):  # 確認飲料真的在該品牌的飲料清單中
                m = _EXTRA_RE.search(drink)  # 在飲料名稱中找「+$數字」
                if m:  # 如果有找到加價文字
                    price += int(m.group(1))  # 加上飲料升級的價格
            if combo.get("hasFries") and sel.get("upsize_fries"):  # 配餐有薯條且使用者勾選升級大薯
                price += 16  # 大薯升級加 16 元

    # 3) 食材加量
    preset = CATALOG["KIOSK_PRESETS"].get(menu_item.get("kiosk_preset") or "", [])  # 取得這道餐點的食材配方清單，沒有就是空清單
    chosen = sel.get("ingredients") or {}  # 取出使用者對每樣食材選的份數
    for ing in preset:  # 逐一檢查每樣食材
        qty = chosen.get(ing["name"], ing["defaultQty"])  # 讀取使用者選的份數，沒選就用預設份數
        try:  # 嘗試把份數轉成整數
            qty = int(qty)  # 轉成整數（防止前端傳文字進來）
        except (TypeError, ValueError):  # 轉換失敗時
            qty = ing["defaultQty"]  # 改用預設份數
        qty = max(ing["min"], min(ing["max"], qty))  # 把份數限制在允許範圍內（例如 0～2，主料最少 1）
        if qty > ing["defaultQty"]:  # 如果份數超過預設（代表加量）
            price += int(ing.get("extraPrice", 0))  # 加上加量的費用

    return price, rest, menu_item  # 回傳：正確單價、餐廳資料、餐點資料


def reprice_cart(cart):  # 定義函式：把整台購物車用伺服器價格重新計算
    """把整台購物車用伺服器價格重算，丟掉不存在的餐點。"""
    clean = []  # 建立空清單：存放驗證過的品項
    for item in cart or []:  # 逐一走訪購物車每個品項（購物車是 None 就當空清單）
        result = price_cart_item(item)  # 計算這個品項的正確單價
        if not result:  # 如果品項無效
            continue  # 跳過，不放進購物車
        unit_price, rest, menu_item = result  # 拆開計算結果
        qty = max(1, min(99, int(item.get("qty", 1) or 1)))  # 數量限制在 1～99 之間
        clean.append({  # 把整理好的品項加入清單
            **item,  # 保留原本品項的所有欄位（冰塊、甜度、備註…）
            "restaurant_id": rest["id"],  # 以伺服器資料覆蓋餐廳 id
            "restaurant_name": rest["name"],  # 以伺服器資料覆蓋餐廳名稱
            "restaurant_category": rest["category"],  # 以伺服器資料覆蓋餐廳分類（推薦功能會用到）
            "name": menu_item["name"],  # 以伺服器資料覆蓋餐點名稱
            "category": menu_item["category"],  # 以伺服器資料覆蓋餐點分類
            "base_price": menu_item["price"],  # 以伺服器資料覆蓋原價
            "unit_price": unit_price,  # 寫入伺服器算出的正確單價（覆蓋前端傳來的價格）
            "qty": qty,  # 寫入檢查過的數量
        })  # 字典結束
    return clean  # 回傳乾淨、正確計價的購物車


def calculate_totals(cart, is_vip, delivery_mode, promo_code):  # 定義函式：計算整筆訂單的金額明細
    """與前端 calculateCartTotals() 同一套規則，但以伺服器結果為準。"""
    subtotal = sum(i["unit_price"] * i["qty"] for i in cart)  # 餐點小計 = 每項「單價 × 數量」加總
    if not cart:  # 如果購物車是空的
        return dict(subtotal=0, delivery_fee=0, service_fee=0, discount=0, total=0, promo_code="")  # 全部金額回傳 0
    delivery_fee = 0 if (delivery_mode == "pickup" or is_vip) else PRICING["DELIVERY_FEE"]  # 外送費：自取或 VIP 免費，否則收 39 元
    service_fee = 0 if is_vip else PRICING["SERVICE_FEE"]  # 平台服務費：VIP 免費，否則收 15 元

    discount = 0  # 折扣預設為 0
    code = (promo_code or "").strip().upper()  # 折扣碼去掉空白並轉大寫（pro85 也能用）
    rule = PRICING["VIP_PROMO_CODES"].get(code)  # 查詢折扣碼規則，不存在就是 None
    if is_vip and rule:  # 只有 VIP 會員且折扣碼有效才折扣
        if rule["type"] == "percent":  # 百分比折扣（PRO85 = 打 85 折）
            discount = int(subtotal * rule["value"] + 0.5)  # 折扣金額四捨五入（與 JS Math.round 一致）
        else:  # 固定金額折扣（VIP50 = 折 50 元）
            discount = min(subtotal, rule["value"])  # 折扣不能超過小計（避免變負數）
    total = max(0, subtotal + delivery_fee + service_fee - discount)  # 應付總額 = 小計 + 外送費 + 服務費 − 折扣，最低 0 元
    return dict(subtotal=subtotal, delivery_fee=delivery_fee, service_fee=service_fee,  # 回傳金額明細（第 1 行）
                discount=discount, total=total, promo_code=code if discount > 0 else "")  # 回傳金額明細（第 2 行）：有折扣才記錄折扣碼
