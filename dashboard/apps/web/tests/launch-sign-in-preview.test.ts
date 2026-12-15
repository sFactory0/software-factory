import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { LaunchSignInPreview } from "@/components/modals/launch-sign-in-preview";
import {
  createSignInEligibilityObserver,
  emptySignInEligibility,
  type SignInEligibilityView,
} from "@/lib/launch-sign-in-preview";
import { automaticChoices, AUTOMATIC, launchSignInLines, launchSignInText, signInIdOf, choiceOf } from "@/lib/sign-ins/selection";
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
  const selectOf = (html: string, id: string) => html.match(new RegExp(`<select[^>]*id="${id}"[^>]*>([\\s\\S]*?)</select>`))?.[1] ?? "";
  /** An option's markup, with its attributes in any order, as React emits them. */
  const option = (value: string, text: string, flags: string[] = []) =>
    new RegExp(`<option(?=[^>]*value="${value}")${flags.map((flag) => `(?=[^>]*${flag})`).join("")}[^>]*>${text}</option>`);

  it("starts every Provider on Automatic, which is the eligible Sign-in the launch will lease", () => {
    expect(automaticChoices(PROVIDERS)).toEqual({ codex: AUTOMATIC, claude: AUTOMATIC, antigravity: AUTOMATIC, opencode: AUTOMATIC });
    const html = renderToStaticMarkup(createElement(LaunchSignInPreview, {
      view: loaded({ codex: [eligibility({ id: "s-free", name: "Work" }), eligibility({ id: "s-busy", name: "Spare", eligible: false, reason: "all_in_use" })] }),
      choices: automaticChoices(PROVIDERS),
      disabled: false,
      onChoose: () => undefined,
      onRefresh: () => undefined,
    }));
    const codex = selectOf(html, "launch-sign-in-codex");
    expect(codex).toMatch(option("automatic", "Automatic \\(Work\\)", ['selected=""']));
    expect(codex).toMatch(option("s-free", "Work"));
  });

  it("lists an ineligible Sign-in disabled, with the reason it cannot be leased", () => {
    const html = renderToStaticMarkup(createElement(LaunchSignInPreview, {
      view: loaded({
        codex: [
          eligibility({ id: "s-busy", name: "Spare", eligible: false, reason: "all_in_use" }),
          eligibility({ id: "s-login", name: "Renewing", eligible: false, reason: "login_in_progress" }),
          eligibility({ id: "s-unknown", name: "Held", eligible: false, reason: "unknown_held", state: "unknown" }),
          eligibility({ id: "s-unsigned", name: "Fresh", eligible: false, reason: "not_ready", state: "unsigned" }),
        ],
      }),
      choices: {},
      disabled: false,
      onChoose: () => undefined,
      onRefresh: () => undefined,
    }));
    const codex = selectOf(html, "launch-sign-in-codex");
    expect(codex).toMatch(option("s-busy", "Spare · In use by a running sandbox or run", ['disabled=""']));
    expect(codex).toContain("Renewing · Signing in now");
    expect(codex).toContain("Held · Unknown until an operator recovers it");
    expect(codex).toContain("Fresh · Not signed in");
  });

  it("keeps a chosen Sign-in visible when it is no longer offered, and selects a chosen eligible one", () => {
    const html = renderToStaticMarkup(createElement(LaunchSignInPreview, {
      view: loaded({ codex: [eligibility({ id: "s-free", name: "Work" })], claude: [] }),
      choices: { codex: "s-free", claude: "s-gone" },
      disabled: false,
      onChoose: () => undefined,
      onRefresh: () => undefined,
    }));
    expect(selectOf(html, "launch-sign-in-codex")).toMatch(option("s-free", "Work", ['selected=""']));
    expect(selectOf(html, "launch-sign-in-claude")).toMatch(option("s-gone", "Saved Sign-in is no longer available", ['disabled=""', 'selected=""']));
  });

  it("says a Provider with no saved Sign-in leaves it to manual sign-in, and shows loading and failure states", () => {
    const empty = renderToStaticMarkup(createElement(LaunchSignInPreview, {
      view: loaded({ claude: [] }), choices: {}, disabled: false, onChoose: () => undefined, onRefresh: () => undefined,
    }));
    expect(empty).toContain("No Claude Sign-in is saved. Automatic leaves this Provider for manual sign-in.");

    const loading = renderToStaticMarkup(createElement(LaunchSignInPreview, {
      view: emptySignInEligibility, choices: {}, disabled: false, onChoose: () => undefined, onRefresh: () => undefined,
    }));
    expect(loading).toContain("Checking Sign-ins…");

    const failed = renderToStaticMarkup(createElement(LaunchSignInPreview, {
      view: { loading: false, error: "Factory Host unreachable", byProvider: {} }, choices: {}, disabled: false, onChoose: () => undefined, onRefresh: () => undefined,
    }));
    expect(failed).toContain('role="alert"');
    expect(failed).toContain("Factory Host unreachable");
    expect(failed).toContain("Sign-ins unavailable");
  });
});

describe("Sign-in choices and launch lines", () => {
  it("maps Automatic to no Sign-in id, and a Sign-in id to itself", () => {
    expect(signInIdOf(AUTOMATIC)).toBeNull();
    expect(signInIdOf("s-free")).toBe("s-free");
    expect(choiceOf(null)).toBe(AUTOMATIC);
    expect(choiceOf("s-free")).toBe("s-free");
  });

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
