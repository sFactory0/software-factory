# ADR 0213: The Factory Dashboard Installs as a PWA With an Offline Page

**Status**: Accepted and implemented in the repository 2026-12-15 (builds on [ADR 0096](0096-nextjs-sandbox-dashboard-and-bff.md), [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md), and [ADR 0203](0203-vercel-dashboards-deploy-through-the-vercel-cli.md)). Installed copies on phones and desktops are not verified yet; see Verification.

The Factory Dashboard is used from phones and desktops, and it had no web app manifest, icons, or service worker. Operators wanted it on the home screen or dock, opening in its own window, and showing a clear message instead of a browser error when the connection drops. Two existing rules bound the design. [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md) forbids any reconnect, prefetch, or background work that refreshes GitHub or Vercel data. [ADR 0096](0096-nextjs-sandbox-dashboard-and-bff.md) protects every page and API route with HTTP Basic Auth.

## Decisions

1. **Installable, with the same application.** `app/manifest.ts` declares the Factory Dashboard as a standalone app that starts at `/`. Its icons are PNG files in `public/icons`, including a maskable icon whose glyph stays inside the safe zone. The dashboard does not get a separate app shell, routes, or API. Installation needs a secure origin (HTTPS or localhost), so the Factory Host's plain-HTTP fallback address works as a tab but does not install.
2. **The service worker answers only a failed page navigation.** `public/sw.js` handles one event type for each request kind: a same-origin `GET` navigation outside `/api/` that the network cannot complete gets the cached offline page. It caches only `/offline.html`. It never stores a navigation response, an `/api/` response, a `_next` asset, or any Factory data. It registers no push, background sync, or periodic sync handler, so nothing contacts GitHub or Vercel in the background ([ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md) decision 1). It is registered only in production, over a secure origin.
3. **Offline behavior is a message and a Retry, nothing else.** The offline page says the connection is unavailable and that the dashboard keeps no data for offline use. Its Retry link is an empty `href`, which reloads the address that failed, so it needs no script. Nothing is queued, and no request is retried in the background. A reload is a page load, which serves saved Factory data and contacts no provider.
4. **Basic Auth is unchanged, with public installable files exempt.** The manifest, `/sw.js`, `/offline.html`, and the four icon files are exempt from the Basic Auth gate. None carries Factory data, and the browser must fetch them before it has credentials to send. `/sw.js` is served with `Cache-Control: no-cache, no-store, must-revalidate`, so a changed worker is picked up on the next update check. Credential storage stays with the browser. An installed iPhone or iPad home-screen app keeps its own storage, so it may ask for the password again; this is the platform behavior that still needs device verification.
5. **Install guidance matches the platform.** Where the browser offers an install prompt (Chromium-based browsers), the header's **Install app** button starts it. On iPhone and iPad Safari the button shows the Share, Add to Home Screen steps. On macOS Safari it shows File > Add to Dock. The button does not appear in an installed window, or in a browser that cannot install the app.
6. **Installed windows keep their safe areas.** The viewport already uses `viewport-fit=cover`, so an installed window on iOS draws under the status bar and home indicator. Standalone-only CSS pads the body by the safe-area insets and keeps the sticky header below the status bar. The iOS touch icon and the maskable icon are opaque, so no transparent corner shows as black.

## Alternatives

- **Serwist or another service-worker framework.** Rejected for now. The worker has one job and a cache of one file; a framework adds build tooling and a larger surface for caching decisions that this ADR forbids.
- **Caching the application shell for offline reloads.** Rejected. An offline reload of a private page would show stale Factory data, which [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md) does not allow the browser to keep as a refresh substitute. A future shell cache needs its own ADR and a data policy.
- **Next.js `useOffline`.** Rejected for this scope. It is experimental, it covers soft navigations and Server Actions rather than a full page load while offline, and the offline page must work when the app has never loaded.
- **Push notifications and PWAs for the other dashboards.** Deferred. This ADR covers only the Factory Dashboard.

## Consequences

- Users install the app from the browser. No app store listing or signing is involved.
- To change `public/offline.html`, bump `CACHE_NAME` in `public/sw.js`. Browsers run the install step again only when the worker's bytes change, so an unchanged version keeps serving the old page.
- The files under `public/` ship in the Vercel build and in the Factory Host image, whose Dockerfile copies `apps/web/public`.
- Reaching users needs a dashboard release through the existing paths ([ADR 0203](0203-vercel-dashboards-deploy-through-the-vercel-cli.md) for Vercel; the Factory Host image for the fallback).
- The root file is still named `middleware.ts`, which Next.js 16 reports as deprecated in favor of `proxy.ts`. Renaming it is a separate change and is not part of this decision.

## Verification

- `dashboard/apps/web/tests/pwa.test.ts` checks that every manifest icon exists and that its declared size matches its PNG header; that the iOS and maskable icons have no alpha channel; that only the public installable files bypass Basic Auth; that `public/sw.js` registers only install, activate, and fetch, precaches only the offline page, answers failed navigations with it, and leaves every other request to the browser, and that the offline page is self-contained; and the install-guidance rules for each platform.
- The production build passes, and the standalone server serves `/manifest.webmanifest`, `/sw.js`, `/offline.html`, and the icons without credentials, while `/` still returns `401` without them.
- A headless Chromium check against the production standalone server confirmed that the worker activates and caches only `/offline.html`, Chrome's installability check reports no errors, a navigation while the server is stopped shows **Connection unavailable** at the requested address, Retry works while disconnected and after reconnecting, reconnecting contacts only the dashboard origin, the header shows the native install button when a prompt is offered and hides it when none is, and the 390px iPhone layout shows the Share steps without horizontal scrolling.
- Not yet verified: installing the app and reopening it on iPhone, Android, and desktop Chrome or Edge, and whether an installed iPhone app asks for the password again. These need device checks before the behavior is described as working on those platforms.
