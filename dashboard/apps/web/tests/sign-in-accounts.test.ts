import { describe, expect, it } from "vitest";
import { createSignInAccounts } from "@/lib/dashboard/sign-in-accounts";
import { createSignInApi } from "@/lib/sign-ins/api";
import { account, attempt, signIn, SIGN_IN_PROVIDERS } from "./support/sign-ins";
import { deferred } from "./support/render";

type Call = { method: string; path: string; body: unknown };

/** A scripted backend: lists the accounts, and answers any other request with `reply` or an account view. */
function backend(options: { accounts?: () => unknown[]; reply?: (call: Call) => Response | Promise<Response> | undefined } = {}) {
  const calls: Call[] = [];
  const request = async (path: string, init?: RequestInit): Promise<Response> => {
    const call = {
      method: init?.method ?? "GET",
      path,
      body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined,
    };
    calls.push(call);
    const custom = await options.reply?.(call);
    if (custom) return custom;
    if (call.path.split("?")[0] === "/api/sign-in-accounts") {
      return Response.json({ accounts: options.accounts?.() ?? [], providers: SIGN_IN_PROVIDERS });
    }
    return Response.json(account(), { status: 200 });
  };
  return { calls, request, describeCalls: () => calls.map((call) => `${call.method} ${call.path}`) };
}

const flush = () => new Promise<void>((resolve) => setImmediate(resolve));
const timers = () => {
  const state: { tick?: () => void; cleared: unknown[]; starts: number } = { cleared: [], starts: 0 };
  return {
    state,
    interval: (fn: () => void) => {
      state.starts += 1;
      state.tick = fn;
      return { handle: state.starts } as unknown as ReturnType<typeof setInterval>;
    },
    clearInterval: (handle: unknown) => {
      state.cleared.push(handle);
    },
  };
};

describe("Sign-in accounts: adding and loading", () => {
  it("adds an account by creating its card, then starting the login of its first Sign-in", async () => {
    const created = account({
      id: "a-new",
      provider: "codex",
      name: "Work",
      identity: null,
      identity_label: null,
      primary: false,
      sign_ins: [signIn({ id: "s-new", name: "Sign-in 1", state: "unsigned", eligible: false, reason: "not_ready", detail: "Not signed in" })],
    });
    const fake = backend({
      accounts: () => [created],
      reply: (call) => (call.method === "POST" && call.path === "/api/sign-in-accounts" ? Response.json(created, { status: 201 }) : undefined),
    });
    const store = createSignInAccounts({ request: fake.request, ...timers() });
    expect(await store.createAccount("codex", "Work")).toBe(true);
    expect(fake.describeCalls()).toEqual([
      "POST /api/sign-in-accounts",
      "POST /api/sign-in-accounts/sign-ins/s-new/login",
      "GET /api/sign-in-accounts",
    ]);
    expect(fake.calls[0].body).toEqual({ provider: "codex", name: "Work" });
    expect(store.snapshot().accounts.map((item) => item.id)).toEqual(["a-new"]);
    expect(store.snapshot().busyId).toBeNull();
  });

  it("adds an OpenCode account without a browser login, because its Sign-in takes a key", async () => {
    const created = account({ id: "a-oc", provider: "opencode", sharing: "shared", sign_ins: [signIn({ id: "s-oc", state: "unsigned" })] });
    const fake = backend({
      accounts: () => [created],
      reply: (call) => (call.method === "POST" && call.path === "/api/sign-in-accounts" ? Response.json(created, { status: 201 }) : undefined),
    });
    const store = createSignInAccounts({ request: fake.request, ...timers() });
    expect(await store.createAccount("opencode", "Go")).toBe(true);
    expect(fake.describeCalls()).toEqual(["POST /api/sign-in-accounts", "GET /api/sign-in-accounts"]);
  });

  it("keeps the last good list and reports a failed read", async () => {
    let fail = false;
    const fake = backend({
      accounts: () => [account({ id: "a-1" })],
      reply: (call) => (fail && call.path === "/api/sign-in-accounts" ? Response.json({ detail: "Factory Host unreachable" }, { status: 503 }) : undefined),
    });
    const store = createSignInAccounts({ request: fake.request, ...timers() });
    await store.load();
    expect(store.snapshot()).toMatchObject({ loaded: true, error: "" });
    fail = true;
    await store.load();
    expect(store.snapshot().error).toBe("Factory Host unreachable");
    expect(store.snapshot().accounts.map((item) => item.id)).toEqual(["a-1"]);
  });
});

describe("Sign-in accounts: changes", () => {
  it("reports a refused change with the backend's message and frees the in-flight marker", async () => {
    const fake = backend({
      reply: (call) => (call.path === "/api/sign-in-accounts/sign-ins/s-1/login" ? Response.json({ detail: "Sign-in is currently in use" }, { status: 409 }) : undefined),
    });
    const store = createSignInAccounts({ request: fake.request, ...timers() });
    expect(await store.beginLogin("s-1")).toBe(false);
    expect(store.snapshot()).toMatchObject({ error: "Sign-in is currently in use", busyId: null });
  });

  it("refuses a second change while one is in flight, without sending it", async () => {
    const gate = deferred<Response>();
    const fake = backend({ reply: (call) => (call.method === "PATCH" ? gate.promise : undefined) });
    const store = createSignInAccounts({ request: fake.request, ...timers() });
    const first = store.renameAccount("a-1", "Renamed");
    expect(store.snapshot().busyId).toBe("a-1");
    expect(await store.removeAccount("a-1")).toBe(false);
    gate.resolve(Response.json(account({ name: "Renamed" })));
    expect(await first).toBe(true);
    expect(fake.describeCalls()).toEqual(["PATCH /api/sign-in-accounts/a-1", "GET /api/sign-in-accounts"]);
  });

  type Store = ReturnType<typeof createSignInAccounts>;
  it.each<[string, (store: Store) => Promise<boolean>, string, string, unknown]>([
    ["rename an account", (store) => store.renameAccount("a-1", "Home"), "PATCH", "/api/sign-in-accounts/a-1", { name: "Home" }],
    ["set the primary account", (store) => store.setPrimary("a-1"), "POST", "/api/sign-in-accounts/a-1/primary", undefined],
    ["remove an account", (store) => store.removeAccount("a-1"), "DELETE", "/api/sign-in-accounts/a-1", undefined],
    ["add a Sign-in", (store) => store.addSignIn("a-1"), "POST", "/api/sign-in-accounts/a-1/sign-ins", undefined],
    ["rename a Sign-in", (store) => store.renameSignIn("s-1", "Home"), "PATCH", "/api/sign-in-accounts/sign-ins/s-1", { name: "Home" }],
    ["remove a Sign-in", (store) => store.removeSignIn("s-1"), "DELETE", "/api/sign-in-accounts/sign-ins/s-1", undefined],
    ["start a login", (store) => store.beginLogin("s-1"), "POST", "/api/sign-in-accounts/sign-ins/s-1/login", undefined],
    ["submit a pasted code", (store) => store.submitCode("s-1", "not-a-real-code"), "POST", "/api/sign-in-accounts/sign-ins/s-1/login/code", { code: "not-a-real-code" }],
    ["cancel a login", (store) => store.cancelLogin("s-1"), "DELETE", "/api/sign-in-accounts/sign-ins/s-1/login", undefined],
    ["check a Sign-in", (store) => store.check("s-1"), "POST", "/api/sign-in-accounts/sign-ins/s-1/check", undefined],
    ["recover a held Sign-in", (store) => store.recover("s-1"), "POST", "/api/sign-in-accounts/sign-ins/s-1/recover", undefined],
  ])("sends %s to its route, then reloads the list", async (_label, act, method, path, body) => {
    const fake = backend();
    const store = createSignInAccounts({ request: fake.request, ...timers() });
    expect(await act(store)).toBe(true);
    expect(fake.calls[0]).toEqual({ method, path, body });
    expect(fake.calls.at(-1)?.path).toBe("/api/sign-in-accounts");
  });
});

describe("Sign-in accounts: Modal login import", () => {
  const report = {
    imported: [{ provider: "codex", volume: "codex-a", account: "work@example.test", credentials: "synthetic-secret" }],
    already_present: [{ provider: "claude", volume: "claude-b", account: "claude@example.test" }],
    skipped: [
      { provider: "codex", volume: "codex-b", reason: "in_use" },
      { provider: "claude", volume: "claude-a", reason: "no_saved_login" },
    ],
    counts: { imported: 1, already_present: 1, skipped: 2 },
  };

  it("posts the import once, returns its counts and names, drops content it should never see, and reloads", async () => {
    const fake = backend({
      reply: (call) =>
        call.method === "POST" && call.path === "/api/sign-in-accounts/import-modal-volumes"
          ? Response.json(report)
          : undefined,
    });
    const store = createSignInAccounts({ request: fake.request, ...timers() });
    const result = await store.importModalVolumes();
    expect(fake.calls[0]).toEqual({ method: "POST", path: "/api/sign-in-accounts/import-modal-volumes", body: undefined });
    expect(fake.calls.at(-1)?.path).toBe("/api/sign-in-accounts");
    expect(store.snapshot()).toMatchObject({ busyId: null, error: "" });
    expect(result).toMatchObject({
      counts: { imported: 1, already_present: 1, skipped: 2 },
      skipped: [
        { provider: "codex", volume: "codex-b", reason: "in_use" },
        { provider: "claude", volume: "claude-a", reason: "no_saved_login" },
      ],
    });
    expect(JSON.stringify(result)).not.toContain("synthetic-secret");
  });

  it("reports a failed import with the backend's message and leaves the list in place", async () => {
    const fake = backend({
      accounts: () => [account({ id: "a-1" })],
      reply: (call) =>
        call.path === "/api/sign-in-accounts/import-modal-volumes"
          ? Response.json({ detail: "Sign-in working copies are unavailable. Try again." }, { status: 503 })
          : undefined,
    });
    const store = createSignInAccounts({ request: fake.request, ...timers() });
    await store.load();
    expect(await store.importModalVolumes()).toBeNull();
    expect(store.snapshot()).toMatchObject({
      error: "Sign-in working copies are unavailable. Try again.",
      busyId: null,
    });
    expect(store.snapshot().accounts.map((item) => item.id)).toEqual(["a-1"]);
  });
});

describe("Sign-in accounts: polling", () => {
  it("polls each running login while one runs, and otherwise reloads the list only when it is stale", async () => {
    let now = 0;
    const running = account({ id: "a-1", sign_ins: [signIn({ id: "s-1", state: "unsigned", eligible: false, reason: "login_in_progress", login: attempt({ status: "pending" }) })] });
    let accounts: unknown[] = [running];
    const fake = backend({ accounts: () => accounts });
    const clock = timers();
    const store = createSignInAccounts({ request: fake.request, now: () => now, ...clock });

    const stop = store.start();
    await flush();
    expect(fake.describeCalls()).toEqual(["GET /api/sign-in-accounts"]);

    clock.state.tick?.();
    await flush();
    expect(fake.describeCalls().slice(1)).toEqual([
      "GET /api/sign-in-accounts/sign-ins/s-1/login",
      "GET /api/sign-in-accounts",
    ]);

    accounts = [];
    now = 1_000;
    await store.load();
    fake.calls.length = 0;
    clock.state.tick?.();
    await flush();
    expect(fake.calls).toEqual([]);

    now = 16_000;
    clock.state.tick?.();
    await flush();
    expect(fake.describeCalls()).toEqual(["GET /api/sign-in-accounts"]);
    stop();
  });

  it("starts one timer for nested starts, and clears it when the last stop runs", async () => {
    const clock = timers();
    const store = createSignInAccounts({ request: backend().request, ...clock });
    const stopFirst = store.start();
    const stopSecond = store.start();
    expect(clock.state.starts).toBe(1);
    stopFirst();
    expect(clock.state.cleared).toEqual([]);
    stopSecond();
    expect(clock.state.cleared).toHaveLength(1);
  });
});

describe("Sign-in API contract", () => {
  it("maps a backend refusal to its message", async () => {
    const api = createSignInApi(async () => Response.json({ detail: "Not found" }, { status: 404 }));
    await expect(api.removeSignIn("missing")).rejects.toThrow("Not found");
  });

  it("reads one Provider's eligibility from the eligibility route, with the Provider as a query", async () => {
    const requested: string[] = [];
    const api = createSignInApi(async (path) => {
      requested.push(path);
      return Response.json({ sign_ins: [{ id: "s-1", account_id: "a-1", name: "Work", eligible: true, reason: "eligible", state: "ready" }] });
    });
    const rows = await api.eligibility("codex");
    expect(requested).toEqual(["/api/sign-ins/eligibility?provider=codex"]);
    expect(rows).toEqual([
      { id: "s-1", account_id: "a-1", name: "Work", eligible: true, reason: "eligible", state: "ready", account_name: "", account_reason: "" },
    ]);
  });
});

describe("Sign-in accounts: scope", () => {
  it("reads one Provider's accounts with its query when a Providers tab starts the store, and every account otherwise", async () => {
    const fake = backend();
    const clock = timers();
    const store = createSignInAccounts({ request: fake.request, ...clock });
    const stopTab = store.start("codex");
    await flush();
    expect(fake.describeCalls()).toEqual(["GET /api/sign-in-accounts?provider=codex"]);
    stopTab();

    fake.calls.length = 0;
    const stopQuotas = store.start();
    await flush();
    expect(fake.describeCalls()).toEqual(["GET /api/sign-in-accounts"]);
    stopQuotas();
  });
});
