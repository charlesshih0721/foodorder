// FoodOrder Service Worker（由 Python Flask 於網站根目錄 /sw.js 提供）
// 讓網站可以「安裝」成 App，並且是打包 Android APK（TWA）的必要條件。
const CACHE_NAME = "foodorder-cache-v4";
const APP_BASE = new URL("/", self.location.href);
const STATIC_CDN_HOSTS = ["cdn.tailwindcss.com", "fonts.googleapis.com", "fonts.gstatic.com"];
const INDEX_URL = APP_BASE.href;

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    try {
      await cache.add(new Request(INDEX_URL, { cache: "reload" }));
    } catch (error) {
      console.warn("[FoodOrder SW] 首頁快取失敗：", error);
    }
    const optionalFiles = [
      "manifest.json", "icons/icon-192.png", "icons/icon-512.png",
      "icons/icon-maskable-192.png", "icons/icon-maskable-512.png",
      "icons/apple-touch-icon.png", "icons/favicon-32.png"
    ].map((p) => new URL(p, APP_BASE).href);
    await Promise.all(optionalFiles.map(async (url) => {
      try {
        const response = await fetch(url);
        if (response.ok) await cache.put(url, response);
      } catch (error) {
        console.warn("[FoodOrder SW] 選用檔案快取略過：", url, error);
      }
    }));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys
      .filter((key) => key.startsWith("foodorder-cache-") && key !== CACHE_NAME)
      .map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);

  // 外部資源：只快取樣式與字型 CDN；Google 登入、Firebase、地圖一律不攔截
  if (url.origin !== self.location.origin) {
    if (STATIC_CDN_HOSTS.includes(url.hostname)) {
      event.respondWith((async () => {
        const cache = await caches.open(CACHE_NAME);
        const cached = await cache.match(request);
        const network = fetch(request).then((res) => {
          if (res && (res.ok || res.type === "opaque")) cache.put(request, res.clone());
          return res;
        }).catch(() => cached);
        return cached || network;
      })());
    }
    return;
  }

  // Python API 與後台：永遠直接連伺服器，不使用快取（資料必須是最新的）
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/dashboard") ||
      url.pathname.startsWith("/.well-known/")) return;

  // 網頁導覽：網路優先，離線時回傳快取首頁
  if (request.mode === "navigate") {
    event.respondWith((async () => {
      try {
        const response = await fetch(request);
        if (response && response.ok && url.pathname === "/") {
          const cache = await caches.open(CACHE_NAME);
          await cache.put(INDEX_URL, response.clone());
        }
        return response;
      } catch (error) {
        const cachedHome = await caches.match(INDEX_URL);
        if (cachedHome) return cachedHome;
        return new Response("目前無法連線，請確認網路後重新整理美味快點。", {
          status: 503, headers: { "Content-Type": "text/plain; charset=utf-8" }
        });
      }
    })());
    return;
  }

  // 同網域靜態檔案：網路優先，失敗時使用快取
  event.respondWith((async () => {
    try {
      const response = await fetch(request);
      if (response && response.ok) {
        const cache = await caches.open(CACHE_NAME);
        await cache.put(request, response.clone());
      }
      return response;
    } catch (error) {
      const cached = await caches.match(request);
      return cached || Response.error();
    }
  })());
});
