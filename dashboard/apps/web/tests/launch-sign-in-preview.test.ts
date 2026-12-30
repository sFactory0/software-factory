import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { LaunchSignInPreview } from "@/components/modals/launch-sign-in-preview";
import {
  createSignInEligibilityObserver,
  emptySignInEligibility,
  signInEligibilityReady,
  type SignInEligibilityView,
} from "@/lib/launch-sign-in-preview";
import type { LaunchSignInChoice } from "@/lib/sign-ins/launch-accounts";
import { launchSignInLines, launchSignInText } from "@/lib/sign-ins/selection";
import { eligibility } from "./support/sign-ins";
import { deferred } from "./support/render";

const PROVIDERS = ["codex", "claude", "antigravity", "opencode"];
const reply = (signIns: unknown[]) => Response.json({ sign_ins: signIns });

/** One answer per Provider, in dashboard order: Codex has a free Sign-in and a busy one, the rest are empty. */
function answers(): Response[] {
  return PROVIDERS.map((provider) =>
    provider === "codex"
      ? reply([
          eligibility({ id: "s-free", name: "Work", eligible: true, reason: "eligible" }),
          eligibility({ id: "s-busy", name: "Spare", eligible: false, reason: "all_in_use" }),
        ])
      : reply([]),
  );
}

describe("launch Sign-in eligibility reads", () => {
  it("reads every Provider's Sign-ins in dashboard order, and publishes them together", async () => {
    const requested: string[] = [];
    const replies = answers();
    const request = vi.fn(async (path: string) => {
      requested.push(path);
      return replies[PROVIDERS.indexOf(new URLSearchParams(path.split("?")[1]).get("provider") ?? "")];
    });
    const published: SignInEligibilityView[] = [];
    await createSignInEligibilityObserver(request, (view) => published.push(view)).load();

    expect(requested).toEqual(PROVIDERS.map((provider) => `/api/sign-ins/eligibility?provider=${provider}`));
    expect(published[0]).toEqual({ loading: true, error: "", byProvider: {} });
    const last = published.at(-1);
    expect(last?.loading).toBe(false);
    expect(Object.keys(last?.byProvider ?? {})).toEqual(PROVIDERS);
    expect(last?.byProvider.codex?.map((entry) => entry.id)).toEqual(["s-free", "s-busy"]);
  });

  it("discards an answer that arrives after a newer read started", async () => {
    const first = PROVIDERS.map(() => deferred<Response>());
    let round = 0;
    const request = vi.fn(async (path: string) => {
      const provider = new URLSearchParams(path.split("?")[1]).get("provider") ?? "";
      if (round === 0) return first[PROVIDERS.indexOf(provider)].promise;
      return reply([eligibility({ id: "s-new", name: "Newer" })]);
    });
    let view = emptySignInEligibility;
    const observer = createSignInEligibilityObserver(request, (next) => { view = next; });
    const stale = observer.load();
    round = 1;
    await observer.load();
    expect(view.byProvider.codex?.map((entry) => entry.id)).toEqual(["s-new"]);
    first.forEach((item) => item.resolve(reply([eligibility({ id: "s-stale", name: "Older" })])));
    await stale;
    expect(view.byProvider.codex?.map((entry) => entry.id)).toEqual(["s-new"]);
  });

  it("publishes the read's error and no partial list when a Provider's read fails", async () => {
    const request = vi.fn(async (path: string) =>
      path.endsWith("provider=claude")
        ? Response.json({ detail: "Factory Host unreachable" }, { status: 503 })
        : reply([]),
    );
    let view = emptySignInEligibility;
    await createSignInEligibilityObserver(request, (next) => { view = next; }).load();
    expect(view).toEqual({ loading: false, error: "Factory Host unreachable", byProvider: {} });
  });

  it("refuses an answer it cannot read with a plain message", async () => {
    const request = vi.fn(async () => reply([{ id: "s-1" }]));
    let view = emptySignInEligibility;
    await createSignInEligibilityObserver(request, (next) => { view = next; }).load();
    expect(view.error).toBe("The Factory Host sent a Sign-in answer this dashboard cannot read.");
  });

  it("drops a read that is cancelled while it is in flight", async () => {
    const gate = deferred<Response>();
    const request = vi.fn(async () => gate.promise);
    const published: SignInEligibilityView[] = [];
    const observer = createSignInEligibilityObserver(request, (view) => published.push(view));
    const pending = observer.load();
    observer.cancel();
    gate.resolve(reply([]));
    await pending;
    expect(published.map((view) => view.loading)).toEqual([true]);
  });
});

describe("launch Sign-in selector", () => {
  const loaded = (byProvider: SignInEligibilityView["byProvider"]): SignInEligibilityView => ({ loading: false, error: "", byProvider });
  /** One Provider's control as the form renders it: its fieldset, through the closing tag. */
  const controlOf = (html: string, id: string) => html.match(new RegExp(`<fieldset[^>]*id="${id}"[\\s\\S]*?</fieldset>`))?.[0] ?? "";
  /** Each account row's visible text, and whether its checkbox is disabled, in list order. */
  const accountRows = (html: string, id: string) =>
    [...controlOf(html, id).matchAll(/<li>([\s\S]*?)<\/li>/g)].map(([, row]) => ({
      text: row.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim(),
      disabled: row.includes('disabled=""'),
    }));
  const render = (
    view: SignInEligibilityView,
    choices: Record<string, LaunchSignInChoice> = {},
    issues: Partial<Record<string, string>> = {},
  ) =>
    renderToStaticMarkup(createElement(LaunchSignInPreview, {
      view,
      choices,
      issues,
      disabled: false,
      onChoose: () => undefined,
      onRefresh: () => undefined,
    }));
  const selecting = (accountIds: string[]): LaunchSignInChoice => ({ mode: "accounts", accountIds });
  /** The Provider rows of a form, in order, each by its legend. */
  const legendsOf = (html: string) => [...html.matchAll(/<legend[^>]*>([^<]+)<\/legend>/g)].map(([, label]) => label);
  const EVERY_PROVIDER = ["Codex Sign-in", "Claude Sign-in", "Antigravity Sign-in", "OpenCode Sign-in"];

  it("starts every Provider with a saved Sign-in on Automatic, naming the account it would lease", () => {
    const html = render(loaded({ codex: [eligibility({ id: "s-free", name: "Work", account_id: "a-work", account_name: "Work" })], claude: [] }));
    const codex = controlOf(html, "launch-sign-in-codex");
    expect(codex).toMatch(/<input(?=[^>]*type="radio")(?=[^>]*value="automatic")(?=[^>]*checked="")/);
    expect(codex).toContain("Automatic (Work)");
    expect(codex).not.toContain('type="checkbox"');
  });

  it("lists accounts in account order with their state, and disables one that cannot be leased", () => {
    const html = render(
      loaded({
        codex: [
          eligibility({ id: "s-work", name: "Work", account_id: "a-work", account_name: "Work" }),
          eligibility({ id: "s-busy", name: "Spare", account_id: "a-spare", account_name: "Spare", eligible: false, reason: "all_in_use" }),
          eligibility({ id: "s-login", name: "Renewing", account_id: "a-renew", account_name: "Renewing", eligible: false, reason: "login_in_progress" }),
        ],
      }),
      { codex: selecting(["a-work"]) },
    );
    expect(controlOf(html, "launch-sign-in-codex")).toMatch(/<input(?=[^>]*value="accounts")(?=[^>]*checked="")/);
    expect(accountRows(html, "launch-sign-in-codex")).toEqual([
      { text: "Work Eligible Primary", disabled: false },
      { text: "Spare In use by a running sandbox or run", disabled: true },
      { text: "Renewing Signing in now", disabled: true },
    ]);
  });

  it("marks the first checked account in account order as Primary, whatever order they were checked in", () => {
    const view = loaded({
      codex: [
        eligibility({ id: "s-1", name: "One", account_id: "a-1", account_name: "One" }),
        eligibility({ id: "s-2", name: "Two", account_id: "a-2", account_name: "Two" }),
        eligibility({ id: "s-3", name: "Three", account_id: "a-3", account_name: "Three" }),
      ],
    });
    const rows = accountRows(render(view, { codex: selecting(["a-3", "a-2"]) }), "launch-sign-in-codex");
    expect(rows.map((row) => row.text)).toEqual(["One Eligible", "Two Eligible Primary", "Three Eligible"]);
  });

  it("keeps a checked account the list no longer shows, so the operator can see it and uncheck it", () => {
    const html = render(loaded({ codex: [eligibility({ id: "s-1", account_id: "a-1", account_name: "One" })] }), {
      codex: selecting(["a-gone"]),
    });
    expect(accountRows(html, "launch-sign-in-codex")).toEqual([
      { text: "One Eligible", disabled: false },
      { text: "Saved account is no longer available", disabled: false },
    ]);
  });

  it("shows a Provider's message beside its own control only", () => {
    const html = render(
      loaded({ codex: [eligibility({ id: "s-1", account_id: "a-1", account_name: "One" })] }),
      { codex: selecting([]) },
      { codex: "Check at least one Codex account, or choose Automatic." },
    );
    const codex = controlOf(html, "launch-sign-in-codex");
    expect(codex).toContain('role="alert"');
    expect(codex).toContain("Check at least one Codex account, or choose Automatic.");
    expect(controlOf(html, "launch-sign-in-claude")).not.toContain('role="alert"');
  });

  it("has no row for a Provider with no saved Sign-in, and no section once no row remains", () => {
    const html = render(loaded({
      codex: [eligibility({ id: "s-free", account_id: "a-work", account_name: "Work" })],
      claude: [],
      antigravity: [],
      opencode: [],
    }));
    expect(legendsOf(html)).toEqual(["Codex Sign-in"]);
    expect(html).not.toContain("No Claude account is saved");
    expect(render(loaded({ codex: [], claude: [], antigravity: [], opencode: [] }))).toBe("");
  });

  it("keeps a row for each saved Sign-in, even one that cannot be leased, so its reason stays visible", () => {
    const html = render(
      loaded({
        codex: [eligibility({ id: "s-old", account_id: "a-old", account_name: "Old", eligible: false, reason: "removal_pending" })],
        claude: [eligibility({ id: "s-new", account_id: "a-new", account_name: "New", eligible: false, reason: "not_ready", state: "unsigned" })],
        antigravity: [eligibility({ id: "s-busy", account_id: "a-busy", account_name: "Busy", eligible: false, reason: "all_in_use" })],
        opencode: [],
      }),
      { codex: selecting([]), claude: selecting([]), antigravity: selecting([]) },
    );
    expect(legendsOf(html)).toEqual(["Codex Sign-in", "Claude Sign-in", "Antigravity Sign-in"]);
    expect(accountRows(html, "launch-sign-in-codex")).toEqual([{ text: "Old Being removed", disabled: true }]);
    expect(accountRows(html, "launch-sign-in-claude")).toEqual([{ text: "New Not signed in", disabled: true }]);
    expect(accountRows(html, "launch-sign-in-antigravity")).toEqual([{ text: "Busy In use by a running sandbox or run", disabled: true }]);
  });

  it("keeps every row while the read is pending or has failed, and shows that state", () => {
    const loading = render(emptySignInEligibility);
    expect(legendsOf(loading)).toEqual(EVERY_PROVIDER);
    expect(loading).toContain("Checking Sign-ins…");
    expect(controlOf(loading, "launch-sign-in-codex")).toMatch(/<input(?=[^>]*type="radio")(?=[^>]*value="automatic")(?=[^>]*checked="")/);
    expect(controlOf(loading, "launch-sign-in-antigravity")).not.toContain('type="radio"');
    expect(controlOf(loading, "launch-sign-in-antigravity")).not.toContain('type="checkbox"');

    const failed = render({ loading: false, error: "Factory Host unreachable", byProvider: {} });
    expect(legendsOf(failed)).toEqual(EVERY_PROVIDER);
    expect(failed).toContain('role="alert"');
    expect(failed).toContain("Factory Host unreachable");
    expect(failed).toContain("Sign-ins unavailable");
  });

  it("gives Shared Providers direct checkboxes only, with eligible accounts pre-checked and ineligible accounts disabled", () => {
    const view = loaded({
      antigravity: [
        eligibility({ id: "s-1", name: "One", account_id: "a-1", account_name: "One" }),
        eligibility({
          id: "s-2", name: "Two", account_id: "a-2", account_name: "Two",
          eligible: false, reason: "all_in_use", account_reason: "all_in_use",
        }),
        eligibility({ id: "s-3", name: "Three", account_id: "a-3", account_name: "Three" }),
      ],
      opencode: [eligibility({ id: "o-1", name: "Go", account_id: "o-1", account_name: "Go" })],
    });
    const choices = {
      antigravity: { mode: "accounts", accountIds: ["a-1", "a-3"] },
      opencode: { mode: "accounts", accountIds: ["o-1"] },
    } satisfies Record<string, LaunchSignInChoice>;
    const html = render(view, choices);
    const antigravity = controlOf(html, "launch-sign-in-antigravity");
    expect(antigravity).not.toContain('type="radio"');
    expect(antigravity).not.toContain("Automatic");
    expect(antigravity).not.toContain("Select accounts");
    expect(antigravity.match(/<input(?=[^>]*type="checkbox")(?=[^>]*checked="")/g)).toHaveLength(2);
    expect(accountRows(html, "launch-sign-in-antigravity")).toEqual([
      { text: "One Eligible Primary", disabled: false },
      { text: "Two In use by a running sandbox or run", disabled: true },
      { text: "Three Eligible", disabled: false },
    ]);
    const opencode = controlOf(html, "launch-sign-in-opencode");
    expect(opencode).not.toContain('type="radio"');
    expect(accountRows(html, "launch-sign-in-opencode")).toEqual([
      { text: "Go Eligible Primary", disabled: false },
    ]);
  });

  it("shows no Primary marker when the operator unchecks every Shared account", () => {
    const view = loaded({
      antigravity: [
        eligibility({ id: "s-1", name: "One", account_id: "a-1", account_name: "One" }),
        eligibility({ id: "s-2", name: "Two", account_id: "a-2", account_name: "Two" }),
      ],
    });
    const html = render(view, { antigravity: { mode: "accounts", accountIds: [], edited: true } });
    expect(controlOf(html, "launch-sign-in-antigravity")).not.toMatch(/<input(?=[^>]*type="checkbox")(?=[^>]*checked="")/);
    expect(accountRows(html, "launch-sign-in-antigravity").map((row) => row.text)).toEqual(["One Eligible", "Two Eligible"]);
    expect(controlOf(html, "launch-sign-in-antigravity")).not.toContain("Primary");
  });

  it("gates launch readiness on a loaded, error-free eligibility view", () => {
    expect(signInEligibilityReady(emptySignInEligibility)).toBe(false);
    expect(signInEligibilityReady({ loading: false, error: "Factory Host unreachable", byProvider: {} })).toBe(false);
    expect(signInEligibilityReady({ loading: true, error: "", byProvider: {} })).toBe(false);
    expect(signInEligibilityReady(loaded({ antigravity: [] }))).toBe(true);
  });
});

describe("Sign-in choices and launch lines", () => {
  it("reads the per-Provider lines a launch response reports, and words each one", () => {
    const response = {
      sandbox_id: "sb-1",
      sign_ins: [
        { provider: "codex", sign_in_id: "s-free", name: "Work", reason: null },
        { provider: "claude", sign_in_id: null, name: null, reason: "all_in_use" },
      ],
    };
    const lines = launchSignInLines(response);
    expect(lines.map(launchSignInText)).toEqual(["Codex Sign-in: Work", "Claude Sign-in: none (In use by a running sandbox or run)"]);
    expect(launchSignInLines({ sandbox_id: "sb-1" })).toEqual([]);
  });
});
