import { describe, expect, it } from "vitest";
import { createSignInApi } from "@/lib/sign-ins/api";
import { PROVIDER_UI_LIST } from "@/lib/provider-ui";
import {
  automaticAccountLabel,
  buildLaunchSignIns,
  effectiveLaunchChoices,
  groupAccounts,
  initialLaunchChoice,
  initialLaunchChoices,
  launchRefusal,
  orderAccountIds,
  primaryAccountId,
  setLaunchAccount,
  type LaunchSignInChoice,
} from "@/lib/sign-ins/launch-accounts";
import { launchSignInTexts, NONE } from "@/lib/sign-ins/selection";
import { LaunchSignInLineSchema, type LaunchSignInLine } from "@/lib/sign-ins/types";
import { eligibility } from "./support/sign-ins";

const PROVIDERS = ["codex", "claude", "antigravity", "opencode"];

/** Codex has two accounts, "Work" listed first and free, "Spare" listed second and busy. */
const codexRows = () => [
  eligibility({ id: "s-work", name: "Work Sign-in", account_id: "a-work", account_name: "Work" }),
  eligibility({
    id: "s-spare",
    name: "Spare Sign-in",
    account_id: "a-spare",
    account_name: "Spare",
    eligible: false,
    reason: "all_in_use",
    account_reason: "all_in_use",
  }),
];

/** Two free Codex accounts, "One" then "Two", for the payload tests. */
const twoFreeAccounts = () => [
  eligibility({ id: "s-1", name: "One Sign-in", account_id: "a-1", account_name: "One" }),
  eligibility({ id: "s-2", name: "Two Sign-in", account_id: "a-2", account_name: "Two" }),
];

/** Three Shared accounts, "One" (eligible), "Two" (busy), "Three" (eligible), in account order. */
const sharedRows = () => [
  eligibility({ id: "s-1", name: "One Sign-in", account_id: "a-1", account_name: "One" }),
  eligibility({
    id: "s-2", name: "Two Sign-in", account_id: "a-2", account_name: "Two",
    eligible: false, reason: "all_in_use", account_reason: "all_in_use",
  }),
  eligibility({ id: "s-3", name: "Three Sign-in", account_id: "a-3", account_name: "Three" }),
];

describe("grouping a Provider's accounts", () => {
  it("groups rows by account in first-seen order, and names each account", () => {
    const rows = [
      eligibility({ id: "s-2", name: "Second", account_id: "a-2", account_name: "Two" }),
      eligibility({ id: "s-1a", name: "First A", account_id: "a-1", account_name: "One" }),
      eligibility({ id: "s-1b", name: "First B", account_id: "a-1", account_name: "One", eligible: false, reason: "all_in_use", account_reason: "eligible" }),
    ];
    expect(groupAccounts(rows)).toEqual([
      { id: "a-2", name: "Two", reason: "eligible", state: "ready", eligible: true },
      { id: "a-1", name: "One", reason: "eligible", state: "ready", eligible: true },
    ]);
  });

  it("states an account by its aggregate reason, and derives it for an older backend that reports none", () => {
    expect(groupAccounts(codexRows())).toEqual([
      { id: "a-work", name: "Work", reason: "eligible", state: "ready", eligible: true },
      { id: "a-spare", name: "Spare", reason: "all_in_use", state: "ready", eligible: false },
    ]);
    const older = [
      eligibility({ id: "s-o", name: "Old Sign-in", account_id: "a-o", account_name: "", account_reason: "", eligible: false, reason: "login_in_progress", state: "unsigned" }),
    ];
    expect(groupAccounts(older)).toEqual([
      { id: "a-o", name: "Old Sign-in", reason: "login_in_progress", state: "unsigned", eligible: false },
    ]);
    const olderEligible = [eligibility({ id: "s-e", account_id: "a-e", name: "Free", account_name: "", account_reason: "" })];
    expect(groupAccounts(olderEligible)).toEqual([
      { id: "a-e", name: "Free", reason: "eligible", state: "ready", eligible: true },
    ]);
  });

  it("names Automatic after the first eligible account, or says none is eligible", () => {
    expect(automaticAccountLabel(groupAccounts(codexRows()))).toBe("Automatic (Work)");
    const busy = groupAccounts([codexRows()[1]]);
    expect(automaticAccountLabel(busy)).toBe("Automatic (no account is eligible now)");
  });
});

describe("the primary marker and account order", () => {
  const accounts = groupAccounts([
    eligibility({ id: "s-1", name: "One", account_id: "a-1", account_name: "One" }),
    eligibility({ id: "s-2", name: "Two", account_id: "a-2", account_name: "Two" }),
    eligibility({ id: "s-3", name: "Three", account_id: "a-3", account_name: "Three" }),
  ]);

  it("is the first checked account in account order, whatever order they were checked in", () => {
    expect(primaryAccountId(accounts, ["a-3", "a-2"])).toBe("a-2");
    expect(primaryAccountId(accounts, ["a-3"])).toBe("a-3");
    expect(primaryAccountId(accounts, [])).toBeNull();
    expect(primaryAccountId(accounts, ["a-gone"])).toBeNull();
  });

  it("sorts checked ids into account order, and an id no account lists last in the order checked", () => {
    expect(orderAccountIds(["a-3", "a-2", "a-2"], accounts)).toEqual(["a-2", "a-3"]);
    expect(orderAccountIds(["a-gone-2", "a-3", "a-gone"], accounts)).toEqual(["a-3", "a-gone-2", "a-gone"]);
  });

  it("keeps the checks in the order made, marks the choice edited, and unchecks one account without touching the rest", () => {
    let choice: LaunchSignInChoice = { mode: "accounts", accountIds: [] };
    choice = setLaunchAccount(choice, "a-2", true);
    choice = setLaunchAccount(choice, "a-1", true);
    expect(choice).toEqual({ mode: "accounts", accountIds: ["a-2", "a-1"], edited: true });
    expect(setLaunchAccount(choice, "a-2", false)).toEqual({
      mode: "accounts", accountIds: ["a-1"], edited: true,
    });
    expect(setLaunchAccount(choice, "a-9", false).accountIds).toEqual(["a-2", "a-1"]);
  });
});

describe("Shared Provider defaults and operator edits", () => {
  it("pre-checks every eligible Shared account in account order, leaving ineligible accounts out", () => {
    const choices = effectiveLaunchChoices(initialLaunchChoices(PROVIDERS), { antigravity: sharedRows() });
    expect(choices.antigravity).toEqual({ mode: "accounts", accountIds: ["a-1", "a-3"], edited: false });
    expect(choices.opencode).toEqual({ mode: "accounts", accountIds: [], edited: false });
    expect(choices.codex).toEqual({ mode: "automatic", accountIds: [] });
    expect(choices.claude).toEqual({ mode: "automatic", accountIds: [] });
  });

  it("starts each Provider from its sharing mode, not a hardcoded Provider name", () => {
    for (const entry of PROVIDER_UI_LIST) {
      const choice = initialLaunchChoice(entry.id);
      if (entry.sharing === "shared") expect(choice.mode).toBe("accounts");
      else expect(choice.mode).toBe("automatic");
    }
  });

  it("keeps the operator's checkbox edits across a Refresh sign-ins answer", () => {
    const first = effectiveLaunchChoices(initialLaunchChoices(PROVIDERS), { antigravity: sharedRows() });
    const edited = { ...first, antigravity: setLaunchAccount(first.antigravity, "a-3", false) };
    const refreshed = effectiveLaunchChoices(edited, {
      antigravity: [
        ...sharedRows(),
        eligibility({ id: "s-4", name: "Four Sign-in", account_id: "a-4", account_name: "Four" }),
      ],
    });
    expect(refreshed.antigravity).toEqual({ mode: "accounts", accountIds: ["a-1"], edited: true });
  });

  it("keeps an operator's zero checked Shared accounts as an explicit edited none", () => {
    const first = effectiveLaunchChoices(initialLaunchChoices(PROVIDERS), { antigravity: sharedRows() });
    let edited = first;
    for (const accountId of first.antigravity.accountIds) {
      edited = { ...edited, antigravity: setLaunchAccount(edited.antigravity, accountId, false) };
    }
    expect(effectiveLaunchChoices(edited, { antigravity: sharedRows() }).antigravity).toEqual({
      mode: "accounts", accountIds: [], edited: true,
    });
  });

  it("leaves an unexplored Shared Provider pending while no eligibility answer has arrived", () => {
    const choices = initialLaunchChoices(PROVIDERS);
    expect(effectiveLaunchChoices(choices, {})).toEqual(choices);
  });
});

describe("the launch payload", () => {
  it("sends Automatic for untouched Exclusive Providers and explicit none for untouched Shared Providers", () => {
    expect(buildLaunchSignIns(initialLaunchChoices(PROVIDERS), {})).toEqual({
      ok: true,
      sign_ins: { codex: "automatic", claude: "automatic", antigravity: NONE, opencode: NONE },
    });
  });

  it("sends each Provider's checked account ids in account order, beside Automatic for Exclusive and none for untouched Shared", () => {
    const choices = {
      ...initialLaunchChoices(PROVIDERS),
      codex: { mode: "accounts", accountIds: ["a-2", "a-1"] },
      antigravity: { mode: "accounts", accountIds: ["a-3", "a-1"] },
    } satisfies Record<string, LaunchSignInChoice>;
    expect(buildLaunchSignIns(choices, { codex: twoFreeAccounts(), antigravity: sharedRows() })).toEqual({
      ok: true,
      sign_ins: {
        codex: ["a-1", "a-2"], claude: "automatic", antigravity: ["a-1", "a-3"], opencode: NONE,
      },
    });
  });

  it("blocks the launch with an inline message only for an Exclusive Provider in Select accounts with no account checked", () => {
    const choices: Record<string, LaunchSignInChoice> = {
      codex: { mode: "accounts", accountIds: [] },
      claude: { mode: "automatic", accountIds: [] },
      antigravity: { mode: "accounts", accountIds: [] },
      opencode: { mode: "accounts", accountIds: [] },
    };
    expect(buildLaunchSignIns(choices, {})).toEqual({
      ok: false,
      issues: {
        codex: "Check at least one Codex account, or choose Automatic.",
      },
    });
  });

  it("sends explicit none for a Shared Provider with zero checked accounts without blocking", () => {
    const choices: Record<string, LaunchSignInChoice> = {
      ...initialLaunchChoices(PROVIDERS),
      antigravity: { mode: "accounts", accountIds: [], edited: true },
    };
    expect(buildLaunchSignIns(choices, { antigravity: sharedRows() })).toMatchObject({
      ok: true,
      sign_ins: { antigravity: NONE },
    });
  });

  it("is not blocked by a checked account that the form no longer lists, which the backend refuses instead", () => {
    const choices = { codex: { mode: "accounts", accountIds: ["a-gone"] } } satisfies Record<string, LaunchSignInChoice>;
    expect(buildLaunchSignIns(choices, { codex: twoFreeAccounts() })).toEqual({ ok: true, sign_ins: { codex: ["a-gone"] } });
  });

  it("sends Automatic for an empty Exclusive Provider and none for an empty Shared Provider, whatever they were set to", () => {
    const choices = {
      codex: { mode: "accounts", accountIds: ["a-gone"] },
      claude: { mode: "accounts", accountIds: [] },
      antigravity: { mode: "accounts", accountIds: ["a-gone"] },
      opencode: { mode: "accounts", accountIds: [] },
    } satisfies Record<string, LaunchSignInChoice>;
    expect(buildLaunchSignIns(choices, { codex: [], claude: [], antigravity: [], opencode: [] })).toEqual({
      ok: true,
      sign_ins: { codex: "automatic", claude: "automatic", antigravity: NONE, opencode: NONE },
    });
  });

  it("keeps a checked account of a Provider that still has a Sign-in, beside hidden Providers' defaults", () => {
    const choices = {
      codex: { mode: "accounts", accountIds: ["a-2"] },
      claude: { mode: "accounts", accountIds: ["a-gone"] },
      antigravity: { mode: "accounts", accountIds: ["a-1"] },
    } satisfies Record<string, LaunchSignInChoice>;
    expect(buildLaunchSignIns(choices, { codex: twoFreeAccounts(), claude: [], antigravity: sharedRows() })).toEqual({
      ok: true,
      sign_ins: { codex: ["a-2"], claude: "automatic", antigravity: ["a-1"] },
    });
  });

  it("keeps every Provider's choice while no read has answered, so a pending or failed read hides no row", () => {
    const choices = {
      codex: { mode: "accounts", accountIds: ["a-gone"] },
      claude: { mode: "accounts", accountIds: [] },
    } satisfies Record<string, LaunchSignInChoice>;
    expect(buildLaunchSignIns(choices, {})).toEqual({
      ok: false,
      issues: { claude: "Check at least one Claude account, or choose Automatic." },
    });
  });
});

describe("a refused launch", () => {
  const refusedBody = {
    detail: {
      code: "sign_in_unavailable",
      message: "The selected Codex account Work is unavailable (all_in_use).",
      provider: "codex",
      account_id: "a-work",
      account_name: "Work",
      reason: "all_in_use",
    },
  };

  it("reads the refused account from a 409 the backend sends for it", () => {
    expect(launchRefusal(409, refusedBody, "Server error (409)")).toEqual({
      kind: "account",
      provider: "codex",
      accountId: "a-work",
      accountName: "Work",
      reason: "all_in_use",
      message: "The selected Codex account Work is unavailable (all_in_use).",
    });
  });

  it("words the refused account itself when the body carries no message", () => {
    const body = { detail: { code: "sign_in_unavailable", provider: "claude", account_name: "Work", reason: "all_in_use" } };
    expect(launchRefusal(409, body, "Server error (409)")).toMatchObject({
      kind: "account",
      provider: "claude",
      message: "The selected Claude account Work is unavailable (In use by a running sandbox or run).",
    });
  });

  it("treats a refused account outside a 409, and any unknown Provider, as text", () => {
    expect(launchRefusal(400, refusedBody, "Server error (400)")).toEqual({
      kind: "message",
      message: "The selected Codex account Work is unavailable (all_in_use).",
    });
    const unknown = { detail: { code: "sign_in_unavailable", provider: "gemini", message: "Gemini is not a launch Provider." } };
    expect(launchRefusal(409, unknown, "Server error (409)")).toEqual({ kind: "message", message: "Gemini is not a launch Provider." });
  });

  it("reads any other error's detail as text, and falls back when the body is not readable", () => {
    expect(launchRefusal(400, { detail: "Invalid sign_ins value for codex." }, "Server error (400)")).toEqual({
      kind: "message",
      message: "Invalid sign_ins value for codex.",
    });
    expect(launchRefusal(500, null, "Server error (500)")).toEqual({ kind: "message", message: "Server error (500)" });
    expect(launchRefusal(409, { detail: { code: "sign_in_unavailable" } }, "Launch failed")).toEqual({
      kind: "message",
      message: "Launch failed",
    });
  });
});

describe("launch lines and eligibility rows", () => {
  it("parses a launch line with and without the account fields, and accepts nulls", () => {
    expect(
      LaunchSignInLineSchema.parse({
        provider: "codex",
        sign_in_id: "s-1",
        name: "Work",
        reason: null,
        account_id: "a-1",
        account_name: "Work",
        primary: true,
        instance_id: "codex",
      }),
    ).toMatchObject({ account_name: "Work", primary: true, instance_id: "codex" });
    expect(
      LaunchSignInLineSchema.parse({
        provider: "claude",
        sign_in_id: null,
        name: null,
        reason: "not_used",
        account_id: null,
        account_name: null,
        primary: false,
        instance_id: null,
      }),
    ).toMatchObject({ sign_in_id: null, primary: false, instance_id: null });
    expect(LaunchSignInLineSchema.parse({ provider: "codex", sign_in_id: "s-1", name: "Work", reason: null })).toEqual({
      provider: "codex",
      sign_in_id: "s-1",
      name: "Work",
      reason: null,
    });
  });

  it("words several lines for one Provider by account, marks the primary one, and reads one line as before", () => {
    const lines: LaunchSignInLine[] = [
      { provider: "codex", sign_in_id: "s-1", name: "Sign-in 1", reason: null, account_id: "a-1", account_name: "Work", primary: true, instance_id: "codex" },
      { provider: "codex", sign_in_id: "s-2", name: "Sign-in 2", reason: null, account_id: "a-2", account_name: "Spare", primary: false, instance_id: "codex-spare" },
      { provider: "claude", sign_in_id: "s-3", name: "Claude", reason: null },
    ];
    expect(launchSignInTexts(lines)).toEqual([
      "Codex Sign-in: Work · Sign-in 1 (primary)",
      "Codex Sign-in: Spare · Sign-in 2",
      "Claude Sign-in: Claude",
    ]);
    const single: LaunchSignInLine[] = [
      { provider: "codex", sign_in_id: "s-1", name: "Work", reason: null, account_id: "a-1", account_name: "Work", primary: true },
    ];
    expect(launchSignInTexts(single)).toEqual(["Codex Sign-in: Work"]);
  });

  it("reads an eligibility row from an older backend with empty account fields, and a newer one with them", async () => {
    const api = createSignInApi(async () =>
      Response.json({
        sign_ins: [
          { id: "s-old", account_id: "a-old", name: "Old", eligible: true, reason: "eligible", state: "ready" },
          { id: "s-new", account_id: "a-new", name: "New", eligible: false, reason: "all_in_use", state: "ready", account_name: "Work", account_reason: "all_in_use" },
        ],
      }),
    );
    const rows = await api.eligibility("codex");
    expect(rows.map((row) => [row.account_name, row.account_reason])).toEqual([
      ["", ""],
      ["Work", "all_in_use"],
    ]);
  });
});
