/*
 * Factory Dashboard service worker (ADR 0213).
 *
 * It answers one situation: a page navigation that cannot reach the network shows the
 * "Connection unavailable" page. The only cached response is that page. Every other request
 * passes through untouched, so dashboard pages, /api responses, and bulk transfers are never
 * stored here. The worker has no push, background sync, or periodic sync handlers, because
 * GitHub and Vercel data refresh only on an explicit operator action (ADR 0199).
 */

const CACHE_NAME = "factory-dashboard-offline-v1";
const OFFLINE_URL = "/offline.html";

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll([OFFLINE_URL]))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((names) =>
        Promise.all(names.filter((name) => name !== CACHE_NAME).map((name) => caches.delete(name))),
      )
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET" || request.mode !== "navigate") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return;
  event.respondWith(answerNavigation(request));
});

async function answerNavigation(request) {
  try {
    return await fetch(request);
  } catch (error) {
    const cache = await caches.open(CACHE_NAME);
    const offline = await cache.match(OFFLINE_URL);
    if (offline) return offline;
    return new Response("Connection unavailable.\n", {
      status: 503,
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  }
}
