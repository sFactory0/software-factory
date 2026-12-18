import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";
import manifest from "@/app/manifest";
import { isExemptFromBasicAuth } from "@/lib/auth";
import { middleware } from "@/middleware";
import { installGuidanceFor, isStandaloneDisplay, type InstallEnvironment } from "@/lib/pwa/install-state";

const WEB_ROOT = path.resolve(import.meta.dirname, "..");
const PUBLIC_DIR = path.join(WEB_ROOT, "public");
const ORIGIN = "https://deploy.example";
const CACHE_NAME = /^deployment-dashboard-offline-/;

/** Width and height from the PNG IHDR chunk, read straight from the file rather than from the manifest code. */
function pngHeader(bytes: Buffer): { size: string; colorType: number } {
  expect(bytes.subarray(0, 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]))).toBe(true);
  expect(bytes.subarray(12, 16).toString("ascii")).toBe("IHDR");
  return {
    size: `${bytes.readUInt32BE(16)}x${bytes.readUInt32BE(20)}`,
    colorType: bytes.readUInt8(25),
  };
}

describe("installable manifest (ADR 0213, 2026-12-18 amendment)", () => {
  it("declares a standalone app that starts at the deployment console root", () => {
    const value = manifest();
    expect(value.name).toBe("Deployment Dashboard");
    expect(value.short_name).toBe("Deployment");
    expect(value.start_url).toBe("/");
    expect(value.scope).toBe("/");
    expect(value.display).toBe("standalone");
  });

  it("lists PNG icons whose declared sizes match the files, including a maskable icon", () => {
    const icons = manifest().icons ?? [];
    expect(icons.map((icon) => icon.sizes)).toEqual(expect.arrayContaining(["192x192", "512x512"]));
    expect(icons.some((icon) => icon.purpose === "maskable")).toBe(true);
    for (const icon of icons) {
      expect(icon.type, icon.src).toBe("image/png");
      const file = path.join(PUBLIC_DIR, icon.src);
      expect(existsSync(file), icon.src).toBe(true);
      expect(pngHeader(readFileSync(file)).size, icon.src).toBe(icon.sizes);
    }
  });

  it("ships the iOS touch icon and the maskable icon without an alpha channel", () => {
    const RGB = 2;
    expect(pngHeader(readFileSync(path.join(PUBLIC_DIR, "icons/apple-touch-icon.png")))).toEqual({
      size: "180x180",
      colorType: RGB,
    });
    expect(pngHeader(readFileSync(path.join(PUBLIC_DIR, "icons/icon-maskable-512.png"))).colorType).toBe(RGB);
  });
});

describe("PWA files behind Basic Auth (ADR 0213, 2026-12-18 amendment)", () => {
  it("exempts exactly the public installable files", () => {
    for (const pathname of [
      "/manifest.webmanifest",
      "/sw.js",
      "/offline.html",
      "/icons/icon-192.png",
      "/icons/icon-512.png",
      "/icons/icon-maskable-512.png",
      "/icons/apple-touch-icon.png",
    ]) {
      expect(isExemptFromBasicAuth(pathname), pathname).toBe(true);
    }
    for (const pathname of ["/icons/other.png", "/sw.js/", "/manifest.json", "/offline", "/settings", "/api/deploy"]) {
      expect(isExemptFromBasicAuth(pathname), pathname).toBe(false);
    }
  });

  it("lets an unauthenticated browser fetch the service worker while the console still asks for credentials", () => {
    const savedUser = process.env.WEB_UI_USERNAME;
    const savedPass = process.env.WEB_UI_PASSWORD;
    process.env.WEB_UI_USERNAME = "admin";
    process.env.WEB_UI_PASSWORD = "pw";
    try {
      expect(middleware(new NextRequest(`${ORIGIN}/sw.js`)).status).toBe(200);
      expect(middleware(new NextRequest(`${ORIGIN}/offline.html`)).status).toBe(200);
      expect(middleware(new NextRequest(`${ORIGIN}/`)).status).toBe(401);
    } finally {
      if (savedUser === undefined) delete process.env.WEB_UI_USERNAME;
      else process.env.WEB_UI_USERNAME = savedUser;
      if (savedPass === undefined) delete process.env.WEB_UI_PASSWORD;
      else process.env.WEB_UI_PASSWORD = savedPass;
    }
  });
});

describe("offline page", () => {
  const html = readFileSync(path.join(PUBLIC_DIR, "offline.html"), "utf8");

  it("says the connection is unavailable and offers Retry, which reloads the same address", () => {
    expect(html).toContain("<h1>Connection unavailable</h1>");
    expect(html).toContain("Deployment Dashboard");
    // An empty href reloads the address that failed, so Retry works without script.
    expect(html).toMatch(/<a class="retry" href="">Retry<\/a>/);
  });

  it("is self-contained, so the worker needs to cache nothing but this file", () => {
    expect(html).not.toMatch(/<script|<link|<img|\bsrc=|https?:|\/_next/);
  });
});

interface FakeRequest {
  url: string;
  method: string;
  mode: string;
}

interface FakeEvent {
  request?: FakeRequest;
  waitUntil: (promise: Promise<unknown>) => void;
  respondWith: (promise: Promise<Response>) => void;
}

const SW_SOURCE = readFileSync(path.join(PUBLIC_DIR, "sw.js"), "utf8");

/** Runs public/sw.js in a VM with a scripted network and an in-memory CacheStorage. */
function loadServiceWorker(network: (request: FakeRequest) => Promise<Response>) {
  const handlers = new Map<string, (event: FakeEvent) => void>();
  const store = new Map<string, Map<string, Response>>();
  const fetched: FakeRequest[] = [];
  const self = {
    location: { origin: ORIGIN },
    addEventListener: (type: string, handler: (event: FakeEvent) => void) => {
      handlers.set(type, handler);
    },
    skipWaiting: vi.fn(async () => undefined),
    clients: { claim: vi.fn(async () => undefined) },
  };
  const caches = {
    open: async (name: string) => {
      if (!store.has(name)) store.set(name, new Map());
      const entries = store.get(name) as Map<string, Response>;
      return {
        addAll: async (urls: string[]) => {
          for (const url of urls) {
            const request = { url: new URL(url, ORIGIN).href, method: "GET", mode: "same-origin" };
            const response = await network(request);
            if (!response.ok) throw new TypeError(`addAll failed for ${url}`);
            entries.set(url, response.clone());
          }
        },
        match: async (url: string) => entries.get(url)?.clone(),
      };
    },
    keys: async () => [...store.keys()],
    delete: async (name: string) => store.delete(name),
  };
  const fetch = (request: FakeRequest) => {
    fetched.push(request);
    return network(request);
  };
  vm.runInNewContext(SW_SOURCE, { self, caches, fetch, Response, URL, console }, { filename: "sw.js" });

  /** Dispatches one event and resolves with what the worker did: the response it supplied and the lifecycle promises. */
  async function dispatch(type: "install" | "activate" | "fetch", request?: FakeRequest) {
    const waits: Promise<unknown>[] = [];
    let responded: Promise<Response> | undefined;
    const event: FakeEvent = {
      request,
      waitUntil: (promise) => waits.push(promise),
      respondWith: (promise) => {
        responded = promise;
      },
    };
    handlers.get(type)?.(event);
    await Promise.all(waits);
    return { response: responded ? await responded : undefined, lifecycleWaits: waits.length };
  }

  const cachedUrls = () => [...store.values()].flatMap((entries) => [...entries.keys()]);
  return { handlers, store, self, fetched, dispatch, cachedUrls };
}

const navigation = (pathname: string, method = "GET"): FakeRequest => ({
  url: `${ORIGIN}${pathname}`,
  method,
  mode: "navigate",
});

const offlineNetwork = async (request: FakeRequest): Promise<Response> => {
  if (request.url === `${ORIGIN}/offline.html`) {
    return new Response("<!doctype html><title>offline</title>", {
      headers: { "Content-Type": "text/html; charset=utf-8" },
    });
  }
  throw new TypeError("Failed to fetch");
};

describe("service worker (ADR 0213, 2026-12-18 amendment)", () => {
  it("registers only install, activate, and fetch, so it never syncs, pushes, or refreshes in the background", () => {
    const worker = loadServiceWorker(offlineNetwork);
    expect([...worker.handlers.keys()].sort()).toEqual(["activate", "fetch", "install"]);
  });

  it("precaches only the offline page during install and then takes control", async () => {
    const worker = loadServiceWorker(offlineNetwork);
    const result = await worker.dispatch("install");
    expect(result.lifecycleWaits).toBe(1);
    expect(worker.cachedUrls()).toEqual(["/offline.html"]);
    expect([...worker.store.keys()].every((name) => CACHE_NAME.test(name))).toBe(true);
    expect(worker.self.skipWaiting).toHaveBeenCalledTimes(1);
  });

  it("fails install when the offline page cannot be fetched, so no worker takes over without it", async () => {
    const worker = loadServiceWorker(async () => {
      throw new TypeError("Failed to fetch");
    });
    await expect(worker.dispatch("install")).rejects.toThrow();
    expect(worker.self.skipWaiting).not.toHaveBeenCalled();
  });

  it("answers an online navigation from the network and stores none of the page", async () => {
    const worker = loadServiceWorker(async (request) =>
      request.url === `${ORIGIN}/offline.html`
        ? offlineNetwork(request)
        : new Response("<html>live deployment console</html>", { status: 200 }),
    );
    await worker.dispatch("install");
    const result = await worker.dispatch("fetch", navigation("/"));
    expect(await result.response?.text()).toBe("<html>live deployment console</html>");
    expect(worker.cachedUrls()).toEqual(["/offline.html"]);
  });

  it("answers a failed navigation with the cached offline page, and the same address stays in the browser", async () => {
    const worker = loadServiceWorker(offlineNetwork);
    await worker.dispatch("install");
    const result = await worker.dispatch("fetch", navigation("/?card=deploy"));
    expect(result.response?.status).toBe(200);
    expect(await result.response?.text()).toContain("<title>offline</title>");
  });

  it("answers a failed navigation with a 503 text reply when the offline page was never cached", async () => {
    const worker = loadServiceWorker(async () => {
      throw new TypeError("Failed to fetch");
    });
    const result = await worker.dispatch("fetch", navigation("/"));
    expect(result.response?.status).toBe(503);
    expect(await result.response?.text()).toBe("Connection unavailable.\n");
  });

  it("leaves subresource, API, form, and cross-origin requests to the browser", async () => {
    const worker = loadServiceWorker(offlineNetwork);
    await worker.dispatch("install");
    const passThrough: FakeRequest[] = [
      { url: `${ORIGIN}/api/status`, method: "GET", mode: "cors" },
      { url: `${ORIGIN}/_next/static/chunks/app.js`, method: "GET", mode: "no-cors" },
      { url: `${ORIGIN}/api/deploy/dash-1`, method: "GET", mode: "navigate" },
      { url: `${ORIGIN}/`, method: "POST", mode: "navigate" },
      { url: "https://docs.example/", method: "GET", mode: "navigate" },
    ];
    for (const request of passThrough) {
      const result = await worker.dispatch("fetch", request);
      expect(result.response, `${request.method} ${request.url}`).toBeUndefined();
    }
    expect(worker.fetched).toEqual([]);
  });

  it("removes older worker caches on activate and keeps the current one", async () => {
    const worker = loadServiceWorker(offlineNetwork);
    await worker.dispatch("install");
    const [current] = [...worker.store.keys()];
    expect(current).toMatch(CACHE_NAME);
    worker.store.set("deployment-dashboard-offline-v0", new Map());
    await worker.dispatch("activate");
    expect([...worker.store.keys()]).toEqual([current]);
    expect(worker.self.clients.claim).toHaveBeenCalledTimes(1);
  });
});

const IPHONE_SAFARI =
  "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1";
const IPADOS_SAFARI =
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15";
const MAC_SAFARI = IPADOS_SAFARI;
const MAC_CHROME =
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
const MAC_FIREFOX = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:133.0) Gecko/20100101 Firefox/133.0";

describe("install guidance (ADR 0213, 2026-12-18 amendment)", () => {
  const environment = (overrides: Partial<InstallEnvironment>): InstallEnvironment => ({
    standalone: false,
    userAgent: MAC_CHROME,
    maxTouchPoints: 0,
    nativePromptAvailable: false,
    ...overrides,
  });

  it.each<[string, Partial<InstallEnvironment>, ReturnType<typeof installGuidanceFor>]>([
    ["a captured browser prompt is offered on Chromium", { nativePromptAvailable: true }, "native-prompt"],
    ["iPhone Safari gets the Share sheet steps", { userAgent: IPHONE_SAFARI, maxTouchPoints: 5 }, "ios-share-sheet"],
    ["iPadOS Safari, which reports a desktop user agent, gets the Share sheet steps", { userAgent: IPADOS_SAFARI, maxTouchPoints: 5 }, "ios-share-sheet"],
    ["macOS Safari gets the File menu steps", { userAgent: MAC_SAFARI }, "safari-dock"],
    ["Chrome without a captured prompt gets nothing", {}, "none"],
    ["Firefox cannot install and gets nothing", { userAgent: MAC_FIREFOX }, "none"],
    ["an installed window never shows install guidance", { standalone: true, userAgent: IPHONE_SAFARI, nativePromptAvailable: true }, "none"],
  ])("%s", (_name, overrides, expected) => {
    expect(installGuidanceFor(environment(overrides))).toBe(expected);
  });

  it("treats either standalone signal as an installed window", () => {
    expect(isStandaloneDisplay({ displayModeStandalone: true })).toBe(true);
    expect(isStandaloneDisplay({ displayModeStandalone: false, navigatorStandalone: true })).toBe(true);
    expect(isStandaloneDisplay({ displayModeStandalone: false, navigatorStandalone: false })).toBe(false);
    expect(isStandaloneDisplay({ displayModeStandalone: false })).toBe(false);
  });
});
