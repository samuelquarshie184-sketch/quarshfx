/* QUARSHFX Intelligence — service worker.
   Provides an app-shell cache so the dashboard UI loads instantly and works
   offline (the live API data obviously needs a network, but the shell + last
   cached data render immediately). */

const CACHE = "quarshfx-v135";
const SHELL = [
  "/",
  "/static/css/dashboard.css",
  "/static/js/auth.js",
  "/static/logo.svg",
  "/static/icon-192.png",
  "/manifest.json",
];

// Install: pre-cache the app shell.
self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(SHELL).catch(() => {}))
  );
  self.skipWaiting();
});

// Activate: clean up old caches.
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

// Fetch strategy:
//   - App shell + static assets  -> cache-first (instant, offline)
//   - API calls                   -> network-first, fall back to cache
//   - Everything else             -> network, fall back to cache
self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);

  // API requests: network-first (live data is time-sensitive)
  if (url.pathname.startsWith("/api/")) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => {});
          return res;
        })
        .catch(() => caches.match(req).then((r) => r || new Response(
          JSON.stringify({ error: "offline", message: "No connection — showing last cached data" }),
          { headers: { "Content-Type": "application/json" } }
        )))
    );
    return;
  }

  // App shell + static: cache-first
  event.respondWith(
    caches.match(req).then((cached) => {
      if (cached) return cached;
      return fetch(req).then((res) => {
        const copy = res.clone();
        caches.open(CACHE).then((c) => c.put(req, copy)).catch(() => {});
        return res;
      }).catch(() => cached);
    })
  );
});
