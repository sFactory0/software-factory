/*
 * Deployment Dashboard service worker (ADR 0213, 2026-12-18 amendment).
 *
 * It answers one situation: a page navigation that cannot reach the network shows the
 * "Connection unavailable" page. The only cached response is that page. Every other request
 * passes through untouched, so deployment status, logs, /api responses, and assets are never
 * stored here. The worker has no push, background sync, or periodic sync handlers, because
 * deployment data is live operational state and actions need the Deployment Backend.
 */

const CACHE_NAME = "deployment-dashboard-offline-v1";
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
  } catch {
    const cache = await caches.open(CACHE_NAME);
    const offline = await cache.match(OFFLINE_URL);
    if (offline) return offline;
    return new Response("Connection unavailable.\n", {
      status: 503,
      headers: { "Content-Type": "text/plain; charset=utf-8" },
    });
  }
}
