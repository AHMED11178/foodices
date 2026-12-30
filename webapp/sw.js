/* Service worker: keeps the app shell available offline and shows push notifications. */
const CACHE = "foodices-v90";
// ngrok's free plan shows a warning page to browsers unless this header is sent
const SKIP = { "ngrok-skip-browser-warning": "1" };
const SHELL = ["/app.js?v=87", "/app.css?v=87", "/bowl.js?v=2", "/manifest.webmanifest", "/icons/icon-192.png", "/icons/icon-180.png"];

/** Is this page really the app? Another program answering on our address must never be saved as the shell. */
const isApp = (html) => html.includes("/app.js?v=");
// "reload" skips the browser's own saved copy: a foreign page may have been kept there for months
const page = () => fetch("/", { headers: SKIP, credentials: "same-origin", cache: "reload" });

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE)
    .then((c) => Promise.all([
      page().then(async (r) => r.ok && isApp(await r.clone().text()) && c.put("/", r)),
      ...SHELL.map((u) => fetch(u, { headers: SKIP }).then((r) => r.ok && c.put(u, r))),
    ]))
    .then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    const saved = await caches.match("/");
    const bad = saved && !isApp(await saved.text());
    const keys = await caches.keys();
    await Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)));
    await self.clients.claim();
    // a phone that saved a foreign page is showing it now: reload it into the app
    if (bad) (await self.clients.matchAll({ type: "window" })).forEach((c) => c.navigate(c.url).catch(() => {}));
  })());
});

const FONTS = /^https:\/\/fonts\.(googleapis|gstatic)\.com\//;

function fromNetwork(req) {
  const own = new URL(req.url).origin === location.origin;
  return fetch(own ? req.url : req, own ? { headers: SKIP, credentials: "same-origin" } : undefined).then((res) => {
    if (res.ok || res.type === "opaque") {
      const copy = res.clone();
      caches.open(CACHE).then((c) => c.put(req, copy));
    }
    return res;
  });
}

/** The page shell: show the saved copy at once, fetch the new one behind it, and tell the app if it changed. */
function shell(req) {
  const fresh = page().then(async (res) => {
    if (!res.ok) return res;
    const cache = await caches.open(CACHE);
    const old = await cache.match("/");
    const [a, b] = [await res.clone().text(), old ? await old.text() : null];
    if (!isApp(a)) return res;
    await cache.put("/", res.clone());
    if (b !== null && a !== b) {
      const list = await self.clients.matchAll({ type: "window" });
      list.forEach((c) => c.postMessage({ update: true }));
    }
    return res;
  });
  return caches.match("/").then((hit) => hit || fresh).catch(() => caches.match("/"));
}

// Versioned files (?v=N), icons and fonts never change: cache first. The API is never cached here, except profile photos.
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET") return;
  if (FONTS.test(e.request.url)) {
    e.respondWith(caches.match(e.request).then((hit) => hit || fromNetwork(e.request)));
    return;
  }
  // profile photos sit behind the login (/api/avatar/<id>?v=N) but are versioned files like the rest
  if (url.origin !== location.origin || (url.pathname.startsWith("/api/") && !url.pathname.startsWith("/api/avatar/"))) return;
  if (e.request.mode === "navigate" || url.pathname === "/" || url.pathname === "/index.html") {
    e.respondWith(shell(e.request));
  } else if (url.searchParams.has("v") || url.pathname.startsWith("/icons/") || url.pathname === "/manifest.webmanifest") {
    e.respondWith(caches.match(e.request).then((hit) => hit || fromNetwork(e.request)));
  } else {
    e.respondWith(fromNetwork(e.request).catch(() => caches.match(e.request)));
  }
});

self.addEventListener("push", (e) => {
  let d = {};
  try { d = e.data.json(); } catch { d = { title: "طلبات الأكل", body: e.data ? e.data.text() : "" }; }
  const title = d.title || "طلبات الأكل";
  // An open app plays its own sound (the loud alarm only when the food arrives); a closed app gets the phone's
  const loud = d.sound === "alarm";
  const tell = self.clients.matchAll({ type: "window", includeUncontrolled: true })
    .then((list) => list.forEach((c) => c.postMessage({ alert: { title, body: d.body || "", sound: d.sound || "chime" } })));
  e.waitUntil(Promise.all([tell, self.registration.showNotification(title, {
    body: d.body || "",
    // one card per order that updates in place (the newest replaces the last), else a new card each time
    tag: d.tag || "foodices-" + Date.now(),
    timestamp: Date.now(),
    renotify: true,
    requireInteraction: loud,
    silent: false,
    vibrate: loud ? [600, 150, 600, 150, 600, 150, 1200] : [80, 60, 80],
    icon: "/icons/icon-192.png",
    badge: "/icons/icon-192.png",
    lang: "ar",
    dir: "rtl",
    data: { url: d.url || "/" },
  })]));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = e.notification.data?.url || "/";
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((list) => {
    for (const c of list) {
      if (new URL(c.url).origin === location.origin) {
        c.postMessage({ url });
        return c.focus();
      }
    }
    return self.clients.openWindow(url);
  }));
});
