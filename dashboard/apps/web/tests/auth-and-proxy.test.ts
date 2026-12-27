import { describe, expect, it } from "vitest";
import { NextRequest } from "next/server";
import { middleware } from "@/middleware";
import {
  constantTimeEqual,
  extractBasicAuth,
  isExemptFromBasicAuth,
} from "@/lib/auth";
import {
  buildUpstreamApiUrl,
  isBulkBffPath,
  proxyToControlPlane,
  resolveControlPlaneOrigin,
} from "@/lib/control-plane";
import { buildFactoryExternalLinks } from "@/lib/factory-links";

describe("Basic Auth middleware and helpers", () => {
  it("exempts /api/health, /_next/*, /favicon.ico, and /icon.svg", () => {
    expect(isExemptFromBasicAuth("/api/health")).toBe(true);
    expect(isExemptFromBasicAuth("/_next/static/chunk.js")).toBe(true);
    expect(isExemptFromBasicAuth("/favicon.ico")).toBe(true);
    expect(isExemptFromBasicAuth("/icon.svg")).toBe(true);
    expect(isExemptFromBasicAuth("/api/github-app/connection/callback")).toBe(true);
    expect(isExemptFromBasicAuth("/")).toBe(false);
    expect(isExemptFromBasicAuth("/api/apps")).toBe(false);
  });

  it("extracts credentials including passwords containing colons", () => {
    const token = Buffer.from("admin:p@ss:word:123").toString("base64");
    expect(extractBasicAuth(`Basic ${token}`)).toEqual({
      user: "admin",
      pass: "p@ss:word:123",
    });
    expect(extractBasicAuth("Bearer xyz")).toBeNull();
    expect(extractBasicAuth(null)).toBeNull();
  });

  it("compares strings in constant time", () => {
    expect(constantTimeEqual("secret-1", "secret-1")).toBe(true);
    expect(constantTimeEqual("secret-1", "secret-2")).toBe(false);
    expect(constantTimeEqual("short", "longer-string")).toBe(false);
  });

  it("enforces Basic Auth when WEB_UI_USERNAME and WEB_UI_PASSWORD are set", async () => {
    const prevUser = process.env.WEB_UI_USERNAME;
    const prevPass = process.env.WEB_UI_PASSWORD;
    process.env.WEB_UI_USERNAME = "admin";
    process.env.WEB_UI_PASSWORD = "pw";

    try {
      const unauth = await middleware(new NextRequest("http://localhost:3000/"));
      expect(unauth.status).toBe(401);

      const health = await middleware(new NextRequest("http://localhost:3000/api/health"));
      expect(health.status).toBe(200);

      const creds = Buffer.from("admin:pw").toString("base64");
      const ok = await middleware(
        new NextRequest("http://localhost:3000/api/apps", {
          headers: { Authorization: `Basic ${creds}` },
        }),
      );
      expect(ok.status).toBe(200);
    } finally {
      if (prevUser === undefined) delete process.env.WEB_UI_USERNAME;
      else process.env.WEB_UI_USERNAME = prevUser;
      if (prevPass === undefined) delete process.env.WEB_UI_PASSWORD;
      else process.env.WEB_UI_PASSWORD = prevPass;
    }
  });

  it("lets a writer Bearer token through for /api/t3-usage/* only", async () => {
    const savedUser = process.env.WEB_UI_USERNAME;
    const savedPass = process.env.WEB_UI_PASSWORD;
    process.env.WEB_UI_USERNAME = "admin";
    process.env.WEB_UI_PASSWORD = "pw";
    try {
      expect((await middleware(new NextRequest("http://localhost:3000/api/t3-usage/manifest", {
        headers: { Authorization: "Bearer writer-token" },
      }))).status).toBe(200);
      expect((await middleware(new NextRequest("http://localhost:3000/api/t3-usage/tokens", {
        method: "POST",
        headers: { Authorization: "Bearer writer-token" },
      }))).status).toBe(200);
      expect((await middleware(new NextRequest("http://localhost:3000/api/t3-usage/manifest"))).status).toBe(401);
      expect((await middleware(new NextRequest("http://localhost:3000/api/apps", {
        headers: { Authorization: "Bearer writer-token" },
      }))).status).toBe(401);
    } finally {
      if (savedUser === undefined) delete process.env.WEB_UI_USERNAME;
      else process.env.WEB_UI_USERNAME = savedUser;
      if (savedPass === undefined) delete process.env.WEB_UI_PASSWORD;
      else process.env.WEB_UI_PASSWORD = savedPass;
    }
  });
});

describe("Control Plane BFF proxy", () => {
  it("resolves valid control plane origins and blocks self-proxy loops", () => {
    expect(
      resolveControlPlaneOrigin({
        SANDBOX_CONTROL_PLANE_URL: "https://ws--sandbox-control-plane-fastapi-app.modal.run/",
        APPS_BASE_DOMAIN: "apps.example.com",
      } as unknown as NodeJS.ProcessEnv),
    ).toBe("https://ws--sandbox-control-plane-fastapi-app.modal.run");

    expect(() =>
      resolveControlPlaneOrigin({
        SANDBOX_CONTROL_PLANE_URL: "https://apps.example.com",
        APPS_BASE_DOMAIN: "apps.example.com",
      } as unknown as NodeJS.ProcessEnv),
    ).toThrow(/proxy loop guard/);

    expect(() =>
      resolveControlPlaneOrigin({
        SANDBOX_CONTROL_PLANE_URL: "https://dashboard.apps.example.com",
        APPS_BASE_DOMAIN: "apps.example.com",
      } as unknown as NodeJS.ProcessEnv),
    ).toThrow(/proxy loop guard/);

    expect(
      resolveControlPlaneOrigin({
        SANDBOX_CONTROL_PLANE_URL: "https://api.apps.example.com",
        FACTORY_HOST_API_ORIGIN: "https://api.apps.example.com",
        APPS_BASE_DOMAIN: "apps.example.com",
      } as unknown as NodeJS.ProcessEnv),
    ).toBe("https://api.apps.example.com");

    expect(() =>
      resolveControlPlaneOrigin({
        SANDBOX_CONTROL_PLANE_URL: "https://other.apps.example.com",
        FACTORY_HOST_API_ORIGIN: "https://api.apps.example.com",
        APPS_BASE_DOMAIN: "apps.example.com",
      } as unknown as NodeJS.ProcessEnv),
    ).toThrow(/proxy loop guard/);

    expect(() =>
      resolveControlPlaneOrigin({
        SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run/extra",
      } as unknown as NodeJS.ProcessEnv),
    ).toThrow(/origin without path/);
  });

  it("exempts only the exact Preview host API origin from the loop guard", () => {
    const env = { APPS_BASE_DOMAIN: "apps.example.com" } as unknown as NodeJS.ProcessEnv;
    const resolve = (url: string) =>
      resolveControlPlaneOrigin({ ...env, SANDBOX_CONTROL_PLANE_URL: url } as unknown as NodeJS.ProcessEnv);

    expect(resolve("https://preview-api.apps.example.com")).toBe("https://preview-api.apps.example.com");

    // Siblings, the Preview dashboard itself, other schemes, and ports stay rejected.
    expect(() => resolve("https://preview.apps.example.com")).toThrow(/proxy loop guard/);
    expect(() => resolve("https://x.preview-api.apps.example.com")).toThrow(/proxy loop guard/);
    expect(() => resolve("http://preview-api.apps.example.com")).toThrow(/proxy loop guard/);
    expect(() => resolve("https://preview-api.apps.example.com:8443")).toThrow(/proxy loop guard/);
  });

  it("rejects path traversal segments", () => {
    expect(() => buildUpstreamApiUrl("https://ws.modal.run", ["..", "secret"], "")).toThrow();
  });

  it("injects server-side Basic Auth and forwards queries/errors", async () => {
    let capturedUrl = "";
    let capturedAuth = "";
    const env = {
      SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
      WEB_UI_USERNAME: "operator",
      WEB_UI_PASSWORD: "secret",
    } as unknown as NodeJS.ProcessEnv;

    const res = await proxyToControlPlane(
      new Request("http://localhost:3000/api/apps?profile=work"),
      ["apps"],
      {
        env,
        fetchImpl: async (input, init) => {
          capturedUrl = String(input);
          capturedAuth = new Headers(init?.headers).get("Authorization") ?? "";
          return Response.json(
            { detail: { code: "sandbox_stopped", message: "Stopped" } },
            { status: 409 },
          );
        },
      },
    );

    expect(capturedUrl).toBe("https://ws.modal.run/api/apps?profile=work");
    expect(capturedAuth).toBe(
      `Basic ${Buffer.from("operator:secret").toString("base64")}`,
    );
    expect(res.status).toBe(409);
    const json = (await res.json()) as { detail: { code: string } };
    expect(json.detail.code).toBe("sandbox_stopped");
  });

  it("forwards a usage Bearer token unchanged and keeps Basic auth for token minting", async () => {
    const captured: Array<{ url: string; auth: string }> = [];
    const env = {
      SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
      WEB_UI_USERNAME: "operator",
      WEB_UI_PASSWORD: "secret",
    } as unknown as NodeJS.ProcessEnv;
    const fetchImpl = async (input: RequestInfo | URL, init?: RequestInit) => {
      captured.push({
        url: String(input),
        auth: new Headers(init?.headers).get("Authorization") ?? "",
      });
      return Response.json({ ok: true });
    };

    await proxyToControlPlane(
      new Request("http://localhost:3000/api/t3-usage/manifest", {
        headers: { Authorization: "Bearer writer-token" },
      }),
      ["t3-usage", "manifest"],
      { env, fetchImpl },
    );
    await proxyToControlPlane(
      new Request("http://localhost:3000/api/t3-usage/tokens", { method: "POST", body: "{}" }),
      ["t3-usage", "tokens"],
      { env, fetchImpl },
    );

    expect(captured[0]).toEqual({
      url: "https://ws.modal.run/api/t3-usage/manifest",
      auth: "Bearer writer-token",
    });
    expect(captured[1].auth).toBe(
      `Basic ${Buffer.from("operator:secret").toString("base64")}`,
    );
  });

  it("forwards the restore upload passphrase and filename headers", async () => {
    let captured: Headers | undefined;
    const env = {
      SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
      WEB_UI_USERNAME: "operator",
      WEB_UI_PASSWORD: "secret",
    } as unknown as NodeJS.ProcessEnv;
    const res = await proxyToControlPlane(
      new Request("http://localhost:3000/api/drive-backup/restore/upload", {
        method: "POST",
        headers: {
          "content-type": "application/octet-stream",
          "x-backup-passphrase": "correct horse battery staple",
          "x-backup-filename": "backup.tar.gz.age",
        },
        body: new Uint8Array([1, 2, 3]),
      }),
      ["drive-backup", "restore", "upload"],
      {
        env,
        fetchImpl: async (_input, init) => {
          captured = new Headers(init?.headers);
          return Response.json({ token: "preview-token" });
        },
      },
    );
    expect(res.status).toBe(200);
    expect(captured?.get("x-backup-passphrase")).toBe("correct horse battery staple");
    expect(captured?.get("x-backup-filename")).toBe("backup.tar.gz.age");
  });

  it("preserves an upstream redirect for the Google Drive callback", async () => {
    const env = {
      SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
      WEB_UI_USERNAME: "operator",
      WEB_UI_PASSWORD: "secret",
    } as unknown as NodeJS.ProcessEnv;
    const res = await proxyToControlPlane(
      new Request("http://localhost:3000/api/drive-backup/callback?code=c&state=s"),
      ["drive-backup", "callback"],
      {
        env,
        fetchImpl: async () =>
          new Response(null, {
            status: 303,
            headers: { Location: "/settings?section=backup-transfer&drive=connected" },
          }),
      },
    );
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("/settings?section=backup-transfer&drive=connected");
  });

  it("forwards Origin so the GitHub App Manifest flow can use the Dashboard origin", async () => {
    let captured: Headers | undefined;
    const res = await proxyToControlPlane(
      new Request("http://localhost:3000/api/github-app/connection/manifest", {
        method: "POST",
        headers: { "Content-Type": "application/json", Origin: "http://localhost:3000" },
        body: JSON.stringify({ organization: "acme" }),
      }),
      ["github-app", "connection", "manifest"],
      {
        env: {
          SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
          WEB_UI_USERNAME: "operator",
          WEB_UI_PASSWORD: "secret",
        } as unknown as NodeJS.ProcessEnv,
        fetchImpl: async (_input, init) => {
          captured = new Headers(init?.headers);
          return Response.json({ manifest_url: "https://github.com/settings/apps/new" });
        },
      },
    );
    expect(res.status).toBe(200);
    expect(captured?.get("origin")).toBe("http://localhost:3000");
  });

  it("forwards PUT settings updates to the control plane", async () => {
    let capturedMethod = "";
    let capturedBody = "";
    const body = JSON.stringify({ writing_model: "codex-luna", default_repository: null });
    const res = await proxyToControlPlane(
      new Request("http://localhost:3000/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body,
      }),
      ["settings"],
      {
        env: {
          SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
          WEB_UI_USERNAME: "operator",
          WEB_UI_PASSWORD: "secret",
        } as unknown as NodeJS.ProcessEnv,
        fetchImpl: async (_input, init) => {
          capturedMethod = String(init?.method);
          capturedBody = await new Request("https://ws.modal.run/api/settings", init).text();
          return Response.json({ writing_model: "codex-luna" });
        },
      },
    );

    expect(res.status).toBe(200);
    expect(capturedMethod).toBe("PUT");
    expect(capturedBody).toBe(body);
  });

  it("forwards OpenCode Sign-in PUT, check, and DELETE requests with server-side auth and the upstream status", async () => {
    const env = {
      SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
      WEB_UI_USERNAME: "operator",
      WEB_UI_PASSWORD: "secret",
    } as unknown as NodeJS.ProcessEnv;
    const seen: { url: string; method: string; auth: string | null; body: string }[] = [];
    const fetchImpl: typeof fetch = async (input, init) => {
      const request = new Request(String(input), init);
      seen.push({ url: request.url, method: request.method, auth: request.headers.get("authorization"), body: await request.text() });
      return Response.json({ detail: "No active OpenCode Go subscription." }, { status: 409 });
    };
    const key = JSON.stringify({ key: "not-a-real-key" });
    const calls: [string, string[], string?][] = [
      ["PUT", ["opencode-admin"], key],
      ["POST", ["opencode-admin", "check"]],
      ["DELETE", ["opencode-admin"]],
      ["PATCH", ["sign-in-accounts", "a-1"], JSON.stringify({ name: "Work" })],
    ];
    for (const [method, path, body] of calls) {
      const res = await proxyToControlPlane(
        new Request(`http://localhost:3000/api/${path.join("/")}`, { method, headers: { "Content-Type": "application/json" }, body }),
        path,
        { env, fetchImpl },
      );
      expect(res.status).toBe(409);
      expect(res.headers.get("cache-control")).toBe("no-store");
      expect(await res.json()).toEqual({ detail: "No active OpenCode Go subscription." });
    }
    expect(seen.map(({ method, url, body }) => [method, url, body])).toEqual([
      ["PUT", "https://ws.modal.run/api/opencode-admin", key],
      ["POST", "https://ws.modal.run/api/opencode-admin/check", ""],
      ["DELETE", "https://ws.modal.run/api/opencode-admin", ""],
      ["PATCH", "https://ws.modal.run/api/sign-in-accounts/a-1", JSON.stringify({ name: "Work" })],
    ]);
    for (const { auth } of seen) expect(auth).toBe(`Basic ${Buffer.from("operator:secret").toString("base64")}`);
  });

  it("forwards Host Configuration list, PUT, and DELETE requests with server-side auth and the upstream status", async () => {
    const env = {
      SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
      WEB_UI_USERNAME: "operator",
      WEB_UI_PASSWORD: "secret",
    } as unknown as NodeJS.ProcessEnv;
    const seen: { url: string; method: string; auth: string | null; body: string }[] = [];
    const fetchImpl: typeof fetch = async (input, init) => {
      const request = new Request(String(input), init);
      seen.push({ url: request.url, method: request.method, auth: request.headers.get("authorization"), body: await request.text() });
      return Response.json({ detail: "Enter an IANA timezone such as Europe/Berlin." }, { status: 422, headers: { "Cache-Control": "no-store" } });
    };
    const value = JSON.stringify({ value: "Not/AZone" });
    const calls: [string, string[], string?][] = [
      ["GET", ["host-config"]],
      ["PUT", ["host-config", "timezone"], value],
      ["DELETE", ["host-config", "timezone"]],
    ];
    for (const [method, path, body] of calls) {
      const res = await proxyToControlPlane(
        new Request(`http://localhost:3000/api/${path.join("/")}`, { method, headers: { "Content-Type": "application/json" }, body }),
        path,
        { env, fetchImpl },
      );
      expect(res.status).toBe(422);
      expect(res.headers.get("cache-control")).toBe("no-store");
      expect(await res.json()).toEqual({ detail: "Enter an IANA timezone such as Europe/Berlin." });
    }
    expect(seen.map(({ method, url, body }) => [method, url, body])).toEqual([
      ["GET", "https://ws.modal.run/api/host-config", ""],
      ["PUT", "https://ws.modal.run/api/host-config/timezone", value],
      ["DELETE", "https://ws.modal.run/api/host-config/timezone", ""],
    ]);
    for (const { auth } of seen) expect(auth).toBe(`Basic ${Buffer.from("operator:secret").toString("base64")}`);
  });

  it("forwards every Modal Profile method, PUT and DELETE included, with server-side auth and the upstream status", async () => {
    const env = {
      SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
      WEB_UI_USERNAME: "operator",
      WEB_UI_PASSWORD: "secret",
    } as unknown as NodeJS.ProcessEnv;
    const seen: { url: string; method: string; auth: string | null; body: string }[] = [];
    const fetchImpl: typeof fetch = async (input, init) => {
      const request = new Request(String(input), init);
      seen.push({ url: request.url, method: request.method, auth: request.headers.get("authorization"), body: await request.text() });
      return Response.json({ detail: "Modal Profile “work” is still used by 1 running sandbox." }, { status: 409, headers: { "Cache-Control": "no-store" } });
    };
    const credentials = JSON.stringify({ token_id: "ak-1", token_secret: "as-1" });
    const calls: [string, string[], string?][] = [
      ["GET", ["host-config", "modal-profiles"]],
      ["POST", ["host-config", "modal-profiles"], JSON.stringify({ name: "work", ...JSON.parse(credentials) })],
      ["PUT", ["host-config", "modal-profiles", "work", "token"], credentials],
      ["PUT", ["host-config", "modal-profiles", "work", "default"]],
      ["DELETE", ["host-config", "modal-profiles", "work"]],
    ];
    for (const [method, path, body] of calls) {
      const res = await proxyToControlPlane(
        new Request(`http://localhost:3000/api/${path.join("/")}`, { method, headers: { "Content-Type": "application/json" }, body }),
        path,
        { env, fetchImpl },
      );
      expect(res.status).toBe(409);
      expect(res.headers.get("cache-control")).toBe("no-store");
      expect(await res.json()).toEqual({ detail: "Modal Profile “work” is still used by 1 running sandbox." });
    }
    expect(seen.map(({ method, url, body }) => [method, url, body])).toEqual([
      ["GET", "https://ws.modal.run/api/host-config/modal-profiles", ""],
      ["POST", "https://ws.modal.run/api/host-config/modal-profiles", calls[1][2]],
      ["PUT", "https://ws.modal.run/api/host-config/modal-profiles/work/token", credentials],
      ["PUT", "https://ws.modal.run/api/host-config/modal-profiles/work/default", ""],
      ["DELETE", "https://ws.modal.run/api/host-config/modal-profiles/work", ""],
    ]);
    for (const { auth } of seen) expect(auth).toBe(`Basic ${Buffer.from("operator:secret").toString("base64")}`);
  });

  it("forwards Modal Apps GET, refresh POST, and stop POST with server-side auth and no-store", async () => {
    const env = {
      SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
      WEB_UI_USERNAME: "operator",
      WEB_UI_PASSWORD: "secret",
    } as unknown as NodeJS.ProcessEnv;
    const seen: { url: string; method: string; auth: string | null; body: string }[] = [];
    const fetchImpl: typeof fetch = async (input, init) => {
      const request = new Request(String(input), init);
      seen.push({
        url: request.url,
        method: request.method,
        auth: request.headers.get("authorization"),
        body: await request.text(),
      });
      return Response.json(
        { detail: "Modal Apps could not be refreshed. Try again." },
        { status: 503, headers: { "Cache-Control": "no-store" } },
      );
    };
    const stopBody = JSON.stringify({ profile: "work", app_ids: ["ap-1"] });
    const calls: [string, string[], string?][] = [
      ["GET", ["modal-apps"]],
      ["POST", ["modal-apps", "refresh"]],
      ["POST", ["modal-apps", "stop"], stopBody],
    ];
    for (const [method, path, body] of calls) {
      const res = await proxyToControlPlane(
        new Request(`http://localhost:3000/api/${path.join("/")}`, {
          method,
          headers: { "Content-Type": "application/json" },
          body,
        }),
        path,
        { env, fetchImpl },
      );
      expect(res.status).toBe(503);
      expect(res.headers.get("cache-control")).toBe("no-store");
      expect(await res.json()).toEqual({ detail: "Modal Apps could not be refreshed. Try again." });
    }
    expect(seen.map(({ method, url, body }) => [method, url, body])).toEqual([
      ["GET", "https://ws.modal.run/api/modal-apps", ""],
      ["POST", "https://ws.modal.run/api/modal-apps/refresh", ""],
      ["POST", "https://ws.modal.run/api/modal-apps/stop", stopBody],
    ]);
    for (const { auth } of seen) expect(auth).toBe(`Basic ${Buffer.from("operator:secret").toString("base64")}`);
  });

  it("streams text/event-stream responses unbuffered", async () => {
    const encoder = new TextEncoder();
    const stream = new ReadableStream({
      start(controller) {
        controller.enqueue(encoder.encode('data: {"type":"log","message":"ok"}\n\n'));
        controller.close();
      },
    });

    const res = await proxyToControlPlane(
      new Request("http://localhost:3000/api/sandboxes/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: "repo", repo: "software-factory" }),
      }),
      ["sandboxes", "stream"],
      {
        env: {
          SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
          WEB_UI_USERNAME: "admin",
          WEB_UI_PASSWORD: "pw",
        } as unknown as NodeJS.ProcessEnv,
        fetchImpl: async () =>
          new Response(stream, {
            status: 200,
            headers: { "Content-Type": "text/event-stream" },
          }),
      },
    );

    expect(res.headers.get("content-type")).toContain("text/event-stream");
    expect(res.headers.get("x-accel-buffering")).toBe("no");
    expect(await res.text()).toContain('"type":"log"');
  });

  it("returns 502 if upstream fetch throws", async () => {
    const res = await proxyToControlPlane(
      new Request("http://localhost:3000/api/apps"),
      ["apps"],
      {
        env: {
          SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
          WEB_UI_USERNAME: "admin",
          WEB_UI_PASSWORD: "pw",
        } as unknown as NodeJS.ProcessEnv,
        fetchImpl: async () => {
          throw new Error("ECONNREFUSED");
        },
      },
    );
    expect(res.status).toBe(502);
    const body = (await res.json()) as { detail: string };
    expect(body.detail).toContain("ECONNREFUSED");
  });

  it("derives Resources, Deployer, and Docs links strictly from APPS_BASE_DOMAIN", () => {
    expect(buildFactoryExternalLinks(undefined)).toEqual([]);
    expect(buildFactoryExternalLinks("")).toEqual([]);
    expect(buildFactoryExternalLinks("localhost")).toEqual([]);

    expect(buildFactoryExternalLinks("https://*.Apps.Example.com/path")).toEqual([
      {
        id: "resources",
        label: "Resources",
        title: "Resources Dashboard (resources.apps.example.com)",
        href: "https://resources.apps.example.com",
      },
      {
        id: "deployer",
        label: "Deployer",
        title: "Deployment Dashboard (deploy.apps.example.com)",
        href: "https://deploy.apps.example.com",
      },
      {
        id: "docs",
        label: "Docs",
        title: "Factory Docs (docs.apps.example.com)",
        href: "https://docs.apps.example.com",
      },
    ]);
  });
});


describe("Bulk transfer guard and range forwarding", () => {
  const baseEnv = {
    SANDBOX_CONTROL_PLANE_URL: "https://ws.modal.run",
    WEB_UI_USERNAME: "operator",
    WEB_UI_PASSWORD: "secret",
  } as unknown as NodeJS.ProcessEnv;

  it("recognizes every dashboard bulk route", () => {
    expect(isBulkBffPath(["sandboxes", "stream"])).toBe(true);
    expect(isBulkBffPath(["sandbox-launches", "abc", "stream"])).toBe(true);
    expect(isBulkBffPath(["docker-launches", "abc", "stream"])).toBe(true);
    expect(isBulkBffPath(["modal-launches", "abc", "stream"])).toBe(true);
    expect(isBulkBffPath(["drive-backup", "archives", "a", "download"])).toBe(true);
    expect(isBulkBffPath(["drive-backup", "restore", "upload"])).toBe(true);
    expect(isBulkBffPath(["drive-backup", "archives"])).toBe(false);
    expect(isBulkBffPath(["modal-launches", "abc"])).toBe(false);
    expect(isBulkBffPath(["modal-launches", "abc", "stream", "extra"])).toBe(false);
    expect(isBulkBffPath(["t3-usage", "files", "cache", "deltas", "w.json"])).toBe(true);
    // The Database page reads bounded windows (ADR 0229), so they stay on the same-origin BFF.
    expect(isBulkBffPath(["factory-database"])).toBe(false);
    expect(isBulkBffPath(["factory-database", "tables", "launches"])).toBe(false);
    expect(isBulkBffPath(["factory-database", "tables", "singletons", "rows", "7", "cells", "data_json"])).toBe(false);
    expect(isBulkBffPath(["t3-usage", "manifest"])).toBe(true);
    expect(isBulkBffPath(["t3-usage"])).toBe(true);
    expect(isBulkBffPath(["t3-usages", "manifest"])).toBe(false);
  });

  it("refuses sandbox usage sync on a Vercel build with a relaunch instruction, without contacting the upstream", async () => {
    let called = false;
    const res = await proxyToControlPlane(
      new Request("http://localhost:3000/api/t3-usage/files/cache/deltas/w.json", { method: "PUT", body: "x".repeat(16) }),
      ["t3-usage", "files", "cache", "deltas", "w.json"],
      {
        env: { ...baseEnv, VERCEL: "1" } as unknown as NodeJS.ProcessEnv,
        fetchImpl: async () => {
          called = true;
          return Response.json({});
        },
      },
    );
    expect(res.status).toBe(409);
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(called).toBe(false);
    const detail = ((await res.json()) as { detail: string }).detail;
    expect(detail).toMatch(/Factory Host API/);
    expect(detail).toMatch(/Relaunch this sandbox/);
  });

  it("still forwards sandbox usage sync from the Factory Host dashboard", async () => {
    let forwardedTo = "";
    const res = await proxyToControlPlane(
      new Request("http://localhost:3000/api/t3-usage/manifest", {
        headers: { Authorization: "Bearer writer-token" },
      }),
      ["t3-usage", "manifest"],
      {
        env: baseEnv,
        fetchImpl: async (input) => {
          forwardedTo = String(input);
          return Response.json({ ok: true });
        },
      },
    );
    expect(res.status).toBe(200);
    expect(forwardedTo).toBe("https://ws.modal.run/api/t3-usage/manifest");
  });

  it("refuses a bulk route on a Vercel build before contacting the upstream", async () => {
    let called = false;
    const res = await proxyToControlPlane(
      new Request("http://localhost:3000/api/drive-backup/archives/a/download"),
      ["drive-backup", "archives", "a", "download"],
      {
        env: { ...baseEnv, VERCEL: "1" } as unknown as NodeJS.ProcessEnv,
        fetchImpl: async () => {
          called = true;
          return Response.json({});
        },
      },
    );
    expect(res.status).toBe(409);
    expect(res.headers.get("cache-control")).toBe("no-store");
    expect(called).toBe(false);
    expect(((await res.json()) as { detail: string }).detail).toMatch(/directly to the Factory Host/);
  });

  it("still proxies the same bulk route on the Factory Host dashboard", async () => {
    const res = await proxyToControlPlane(
      new Request("http://localhost:3000/api/drive-backup/restore/upload", { method: "POST" }),
      ["drive-backup", "restore", "upload"],
      {
        env: baseEnv,
        fetchImpl: async () => Response.json({ token: "preview" }),
      },
    );
    expect(res.status).toBe(200);
  });

  it("forwards Range and the upstream range headers", async () => {
    let capturedRange = "";
    const res = await proxyToControlPlane(
      new Request("http://localhost:3000/api/drive-backup/archives/a/download", {
        headers: { range: "bytes=0-99", "if-range": "etag-1" },
      }),
      ["drive-backup", "archives", "a", "download"],
      {
        env: baseEnv,
        fetchImpl: async (_input, init) => {
          const headers = new Headers(init?.headers);
          capturedRange = headers.get("range") ?? "";
          return new Response(new Uint8Array(100), {
            status: 206,
            headers: {
              "content-type": "application/zip",
              "content-range": "bytes 0-99/1000",
              "accept-ranges": "bytes",
              "content-length": "100",
              etag: "etag-1",
            },
          });
        },
      },
    );
    expect(capturedRange).toBe("bytes=0-99");
    expect(res.status).toBe(206);
    expect(res.headers.get("content-range")).toBe("bytes 0-99/1000");
    expect(res.headers.get("accept-ranges")).toBe("bytes");
    expect(res.headers.get("content-length")).toBe("100");
    expect(res.headers.get("etag")).toBe("etag-1");
  });
});
