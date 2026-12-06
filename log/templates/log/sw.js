// Service worker: keeps the app usable with bad or no signal.
//  - static files: served from cache
//  - pages: network first, falling back to the last saved copy
//  - POSTs are never touched; the outbox in app.js retries those
//  - session pages linked from the home page are saved ahead of time
const STATIC_CACHE = "gym-static-{{ version }}";
const PAGE_CACHE = "gym-pages-v1";
const ASSETS = {{ assets_json|safe }};
const SLOW_MS = 4000;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE).then((cache) => cache.addAll(ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k.startsWith("gym-static-") && k !== STATIC_CACHE).map((k) => caches.delete(k))
      ))
      .then(() => self.clients.claim())
  );
});

function offlinePage() {
  return new Response(
    "<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width, initial-scale=1'>" +
    "<meta name=color-scheme content='dark light'><title>No connection</title>" +
    "<body style='font:16px/1.5 system-ui,sans-serif;padding:1.5rem;max-width:32rem;margin:0 auto'>" +
    "<h1 style='font-size:1.5rem'>No connection</h1>" +
    "<p>This page has not been saved on this phone yet. It will load when there is signal.</p>" +
    "<p><a href='/' style='display:inline-block;padding:.75rem 0'>Go to the home page</a></p>",
    { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } }
  );
}

async function page(event) {
  const request = event.request;
  const cache = await caches.open(PAGE_CACHE);
  const saved = await cache.match(request, { ignoreVary: true });
  const network = fetch(request).then((response) => {
    if (response.ok && !response.redirected) cache.put(request, response.clone());
    return response;
  });
  event.waitUntil(network.catch(() => {}));
  if (!saved) return network.catch(offlinePage);
  // With a saved copy, do not make the user stare at a spinner on weak signal.
  const slow = new Promise((resolve) => setTimeout(() => resolve(saved), SLOW_MS));
  return Promise.race([network, slow]).catch(() => saved);
}

// The home page asks for the session pages to be saved ahead of time.
self.addEventListener("message", (event) => {
  const urls = event.data && event.data.warm;
  if (!Array.isArray(urls)) return;
  event.waitUntil(caches.open(PAGE_CACHE).then(async (cache) => {
    for (const url of urls.slice(0, 20)) {
      if (new URL(url, self.location.href).origin !== self.location.origin) continue;
      try {
        const response = await fetch(url, { credentials: "same-origin" });
        if (response.ok && !response.redirected) await cache.put(url, response);
      } catch (err) {
        return; // no signal: try again next time the home page is opened
      }
    }
  }));
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;

  if (url.pathname.startsWith("/static/")) {
    event.respondWith(
      caches.match(request).then((hit) => hit || fetch(request).then((response) => {
        if (response.ok) {
          const copy = response.clone();
          caches.open(STATIC_CACHE).then((cache) => cache.put(request, copy));
        }
        return response;
      }))
    );
    return;
  }

  const skip = url.pathname.startsWith("/admin/") || url.pathname.startsWith("/login") || url.pathname.startsWith("/logout");
  if (request.mode === "navigate" && !skip) event.respondWith(page(event));
});
