
const CACHE_NAME = "sapta-ppob-shell-v2";

const APP_SHELL = [
  "/",
  "/static/manifest.webmanifest",
  "/static/css/app.css",
  "/static/js/app.js",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png"
];

// INSTALL: Simpan file utama aplikasi ke cache.
self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(async (cache) => {
        await cache.addAll(APP_SHELL);
      })
      .then(() => self.skipWaiting())
  );
});

// ACTIVATE: Hapus cache versi lama.
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((cacheNames) => {
        return Promise.all(
          cacheNames
            .filter((cacheName) => cacheName !== CACHE_NAME)
            .map((cacheName) => caches.delete(cacheName))
        );
      })
      .then(() => self.clients.claim())
  );
});

// FETCH: Strategi network-first untuk halaman dan aset.
self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);

  // Abaikan request selain GET.
  if (request.method !== "GET") {
    return;
  }

  // Abaikan request dari domain lain.
  if (url.origin !== self.location.origin) {
    return;
  }

  // API harus selalu mengambil data terbaru dari server.
  // Jangan menyimpan respons API ke cache.
  if (url.pathname.startsWith("/api/")) {
    return;
  }

  event.respondWith(
    fetch(request)
      .then((response) => {
        // Hanya cache respons yang berhasil.
        if (response && response.ok) {
          const responseClone = response.clone();

          caches.open(CACHE_NAME)
            .then((cache) => cache.put(request, responseClone))
            .catch(() => {});
        }

        return response;
      })
      .catch(async () => {
        // Jika jaringan gagal, gunakan cache.
        const cachedResponse = await caches.match(request);

        if (cachedResponse) {
          return cachedResponse;
        }

        // Jika halaman navigasi tidak tersedia,
        // coba tampilkan halaman utama dari cache.
        if (request.mode === "navigate") {
          const fallback = await caches.match("/");

          if (fallback) {
            return fallback;
          }
        }

        return new Response(
          "Koneksi internet tidak tersedia dan halaman belum tersimpan.",
          {
            status: 503,
            statusText: "Offline",
            headers: {
              "Content-Type": "text/plain; charset=utf-8"
            }
          }
        );
      })
  );
});
