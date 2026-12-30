import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { QuotaPolicy, QuotaState } from "@dashboard/types";
import { formatDate } from "@/lib/format";
import { createDashboard } from "@/lib/dashboard";
import { account, lease, loadedSignIns, signIn } from "./support/sign-ins";
import { renderWithDashboard } from "./support/render";

const context = vi.hoisted(() => ({ state: null as QuotaState | null, error: null as string | null,
  busy: false, refreshing: false, reload: vi.fn(), run: vi.fn(), setHistoryPage: vi.fn() }));
vi.mock("@/components/quota-provider", () => ({ useQuotas: () => context }));
import QuotasPage from "@/app/quotas/page";
import { QuotaIndicator } from "@/components/quota-indicator";
import { quotaActionLabel, skipReasonText } from "@/components/quota-run-history";

const policy: QuotaPolicy = {
  ping: { antigravity: true, codex: true, claude: true, opencode: true },
  interval_minutes: 30,
  no_ping: { enabled: true, start: "00:00", end: "06:00", timezone: "Asia/Kolkata" },
};
const schedule = { policy, last_scheduled_at: null, next_scheduled_at: null };

describe("quota observations and errors", () => {
  it("shows an unavailable API without fabricating numbers", () => {
    context.state = null;
    context.error = "Control plane unavailable";
    const page = renderWithDashboard(createElement(QuotasPage));
    expect(page).toContain("Control plane unavailable");
    expect(page).toContain("text-error");
    expect(page).not.toContain("danger");
    expect(page).not.toContain("100.0%");
    const indicator = renderToStaticMarkup(createElement(QuotaIndicator));
    expect(indicator).toContain("Quotas unavailable");
    expect(indicator).toContain("Quotas off");
    expect(indicator).toContain("bg-error");
    expect(indicator).not.toContain("bg-danger");
  });

  it("shows independent windows alongside per-profile fetch errors", () => {
    context.error = null;
    context.state = { ...schedule, active_run: null, last_run: null, history: [],
      history_page: 1, history_page_size: 3, history_total: 0, settings_history: [], profiles: [
      { provider: "antigravity", profile: "custom", checked_at: "2026-11-27T15:00:00Z",
        quota: { five_hour: { remaining_pct: 80, reset_at: null }, weekly: { remaining_pct: 7, reset_at: null } },
        last_ping_at: null, action: "check_only", error: null },
      { provider: "codex", profile: "B", checked_at: null, quota: null,
        last_ping_at: null, action: "error", error: "Weekly quota unavailable" },
      { provider: "claude", profile: "B", checked_at: "2026-11-27T15:00:00Z",
        quota: { five_hour: { remaining_pct: 95, reset_at: null }, weekly: { remaining_pct: 42, reset_at: null } },
        last_ping_at: null, action: "check_only", error: null },
    ] };
    const page = renderWithDashboard(createElement(QuotasPage));
    expect(page).toContain("80.0% remaining");
    expect(page).toContain("7.0% remaining");
    expect(page).toContain("95.0% remaining");
    expect(page).toContain("Claude · B");
    expect(page).toContain("Manage Claude sign-ins");
    expect(page).toContain("Codex and Claude: an eligible Sign-in per account");
    expect(page).not.toMatch(/profile B/i);
    expect(page).toContain('role="progressbar"');
    expect(page).toContain("Weekly quota unavailable");
    expect(page).toContain("Each run leases one eligible Sign-in per Provider Account for its check");
    expect(page).not.toContain("Monthly window");
    expect(page).not.toContain("OpenCode ·");
    expect(page).toContain("Refresh");
    expect(page).toContain("Check Quotas");
    expect(page).toContain("Run Refresher Now");
    expect(page).toContain("Every 30 minutes · No-ping period 00:00-06:00 Asia/Kolkata · Weekly guard 3%");
    expect(page).not.toContain("Turned off");
  });

  it("shows the OpenCode Sign-in with its optional monthly window", () => {
    context.error = null;
    const opencode = { provider: "opencode" as const, profile: "Sign-in", checked_at: "2026-11-30T01:43:58Z",
      quota: { five_hour: { remaining_pct: 100, reset_at: null }, weekly: { remaining_pct: 64.5, reset_at: "2099-01-01T00:00:00Z" },
        monthly: { remaining_pct: 8.5, reset_at: "2099-01-02T00:00:00Z" } },
      last_ping_at: null, action: "monthly_below_3_percent", error: null };
    context.state = { ...schedule, active_run: null, last_run: null, profiles: [opencode],
      history_page: 1, history_page_size: 3, history_total: 1, settings_history: [], history: [
        { id: "run", source: "manual", started_at: "2026-11-30T01:43:58Z", finished_at: null,
          status: "ok", profiles: [opencode], error: null }] };
    const page = renderWithDashboard(createElement(QuotasPage));
    expect(page).toContain("OpenCode · Sign-in");
    expect(page).not.toContain("Opencode");
    expect(page).toContain("Five-hour window");
    expect(page).toContain("Weekly window");
    expect(page).toContain("Monthly window");
    expect(page).toContain('aria-label="Monthly window remaining quota"');
    expect(page).toContain("8.5% remaining");
    expect(page).toContain("64.5% remaining");
    expect(page).toContain("Monthly allowance below 3%");
    expect(page).toContain("Five-hour 100.0% · Weekly 64.5% · Monthly 8.5%");
    expect(page).toContain("OpenCode: Sign-in (shared with sandboxes)");
    expect(page).toContain("allowance is shared with live sandboxes");
  });

  it("omits the monthly window for a Sign-in that reports none", () => {
    context.error = null;
    const legacy = { provider: "opencode" as const, profile: "Sign-in", checked_at: "2026-11-30T01:43:58Z",
      quota: { five_hour: { remaining_pct: 90, reset_at: null }, weekly: { remaining_pct: 70, reset_at: null } },
      last_ping_at: null, action: "check_only", error: null };
    context.state = { ...schedule, active_run: null, last_run: null, profiles: [legacy],
      history_page: 1, history_page_size: 3, history_total: 1, settings_history: [], history: [
        { id: "run", source: "cron", started_at: "2026-11-30T01:43:58Z", finished_at: null,
          status: "ok", profiles: [legacy], error: null }] };
    const page = renderWithDashboard(createElement(QuotasPage));
    expect(page).toContain("OpenCode · Sign-in");
    expect(page).toContain("90.0% remaining");
    expect(page).not.toContain("Monthly");
    expect(page).toContain("Five-hour 90.0% · Weekly 70.0%<");
  });

  it("shows an OpenCode error row without numbers", () => {
    context.error = null;
    context.state = { ...schedule, active_run: null, last_run: null, history: [], history_page: 1,
      history_page_size: 3, history_total: 0, settings_history: [], profiles: [
        { provider: "opencode", profile: "Sign-in", checked_at: null, quota: null, last_ping_at: null,
          action: "error", error: "OpenCode usage is temporarily unavailable" }] };
    const page = renderWithDashboard(createElement(QuotasPage));
    expect(page).toContain("OpenCode · Sign-in");
    expect(page).toContain("OpenCode usage is temporarily unavailable");
    expect(page).toContain("Quota numbers unavailable");
    expect(page).not.toContain("Monthly window");
  });

  it("deep-links each provider's sign-ins in the Settings Providers section", () => {
    context.error = null;
    context.state = null;
    const page = renderWithDashboard(createElement(QuotasPage));
    expect(page).toContain('href="/settings?section=providers&amp;provider=codex"');
    expect(page).toContain(">Manage Codex sign-ins<");
    expect(page).toContain('href="/settings?section=providers&amp;provider=claude"');
    expect(page).toContain(">Manage Claude sign-ins<");
    expect(page).toContain('href="/settings?section=providers&amp;provider=antigravity"');
    expect(page).toContain(">Manage Antigravity sign-ins<");
    expect(page).toContain('href="/settings?section=providers&amp;provider=opencode"');
    expect(page).toContain(">Manage OpenCode sign-ins<");
    for (const retired of ["/codex-profiles", "/claude-profiles", "/antigravity-profiles"]) {
      expect(page).not.toContain(retired);
    }
  });

  it("shows the read-only policy, per-provider ping state and a link to Settings, with no switch", () => {
    context.error = null;
    context.state = { ...schedule, active_run: null, last_run: null, history: [], profiles: [],
      policy: { ping: { antigravity: true, codex: false, claude: true, opencode: false }, interval_minutes: 60,
        no_ping: { enabled: false, start: "22:00", end: "06:00", timezone: "UTC" } },
      history_page: 1, history_page_size: 3, history_total: 0,
      settings_history: [{ changed_at: "2026-11-30T01:00:00Z", summary: "Codex pings off; interval 60 min" }] };
    const page = renderWithDashboard(createElement(QuotasPage));
    expect(page).toContain("Every 60 minutes · No-ping period Off · Weekly guard 3%");
    expect(page).toContain("Pings on: Claude, Antigravity");
    expect(page).toContain("Pings off: Codex, OpenCode");
    expect(page).toContain('href="/settings?section=quota-refresher"');
    expect(page).toContain(">Change in Settings<");
    expect(page).not.toContain('role="switch"');
    for (const retired of ["Automatic Refresher", "Turned off", "scheduled pings are disabled", "Quiet hours", "Manual runs still work"]) {
      expect(page).not.toContain(retired);
    }
    expect(page).toContain("Check Quotas");
    expect(page).toContain("Run Refresher Now");
    expect(page).toContain("Manual runs bypass the no-ping period.");
    expect(page).toMatch(/honor each provider(&#x27;|')s ping setting, the unused five-hour window and at least 3% weekly quota/);
    expect(page).toContain("Quota Refresher settings changes");
    expect(page).toContain('dateTime="2026-11-30T01:00:00Z"');
    expect(page).toContain("Codex pings off; interval 60 min");
  });

  it("lists only the ping side that has providers", () => {
    context.error = null;
    const base: QuotaState = { ...schedule, active_run: null, last_run: null, history: [], profiles: [],
      history_page: 1, history_page_size: 3, history_total: 0, settings_history: [] };
    context.state = base;
    const allOn = renderWithDashboard(createElement(QuotasPage));
    expect(allOn).toContain("Pings on: Codex, Claude, Antigravity, OpenCode");
    expect(allOn).not.toContain("Pings off:");
    context.state = { ...base, policy: { ...policy, ping: { antigravity: false, codex: false, claude: false, opencode: false } } };
    const allOff = renderWithDashboard(createElement(QuotasPage));
    expect(allOff).toContain("Pings off: Codex, Claude, Antigravity, OpenCode");
    expect(allOff).not.toContain("Pings on:");
  });

  it("shows the next scheduled run, or that it is due at the next check", () => {
    context.error = null;
    const base: QuotaState = { ...schedule, active_run: null, last_run: null, history: [], profiles: [],
      history_page: 1, history_page_size: 3, history_total: 0, settings_history: [] };
    context.state = { ...base, last_scheduled_at: "2099-01-01T00:00:00Z", next_scheduled_at: "2099-01-01T00:30:00Z" };
    expect(renderWithDashboard(createElement(QuotasPage))).toContain(`Next scheduled run: ${formatDate("2099-01-01T00:30:00Z")}`);
    context.state = { ...base, next_scheduled_at: null };
    expect(renderWithDashboard(createElement(QuotasPage))).toContain("Next scheduled run: Due at the next scheduler check");
    context.state = { ...base, next_scheduled_at: "2020-01-01T00:30:00Z" };
    expect(renderWithDashboard(createElement(QuotasPage))).toContain("Next scheduled run: Due at the next scheduler check");
  });

  it("still renders state saved before the Quota Refresher had settings", () => {
    context.error = null;
    context.state = { enabled: false, active_run: null, last_run: null, history: [], profiles: [],
      history_page: 1, history_page_size: 3, history_total: 0,
      settings_history: [{ changed_at: "2026-11-30T01:00:00Z", enabled: false }] } as unknown as QuotaState;
    const page = renderWithDashboard(createElement(QuotasPage));
    expect(page).toContain("Schedule not reported");
    expect(page).not.toContain("Pings on:");
    expect(page).not.toContain("Next scheduled run");
    expect(page).toContain("Automatic Refresher turned off");
    expect(page).toContain("Change in Settings");
  });

  it("shows pending resets without guessing a countdown and paginates run cards", () => {
    context.error = null;
    const profile = { provider: "claude" as const, profile: "B", checked_at: "2026-11-30T01:43:58Z",
      quota: { five_hour: { remaining_pct: 100, reset_at: null }, weekly: { remaining_pct: 94, reset_at: null } },
      last_ping_at: "2026-11-30T01:43:58Z", reset_pending: true, action: "pinged", error: null };
    context.state = { ...schedule, active_run: null, last_run: null, profiles: [profile],
      history_page: 2, history_page_size: 3, history_total: 46, settings_history: [], history: [
        { id: "run", source: "manual", started_at: "2026-11-30T01:43:58Z", finished_at: null,
          status: "ok", profiles: [profile], error: null },
        { id: "skipped", source: "cron", started_at: "2026-11-30T01:00:00Z", finished_at: null,
          status: "skipped_paused", profiles: [], error: null },
        { id: "quiet", source: "cron", started_at: "2026-11-30T00:30:00Z", finished_at: null,
          status: "skipped_quiet_hours", profiles: [], error: null },
        { id: "no-ping", source: "cron", started_at: "2026-11-30T00:00:00Z", finished_at: null, status: "ok",
          profiles: [{ ...profile, profile: "A", reset_pending: false, action: "no_ping_period" },
            { ...profile, profile: "C", reset_pending: false, action: "ping_disabled" },
            { ...profile, profile: "D", reset_pending: false, action: "quiet_hours" }], error: null },
      ] };
    const page = renderWithDashboard(createElement(QuotasPage));
    expect(page).toContain("Ping sent; reset pending");
    expect(page).not.toContain("Resets in");
    expect(page).toContain("Skipped: automatic refresher paused");
    expect(page).toContain("Skipped: quiet hours (00:00–06:00 IST)");
    expect(page).toContain("No-ping period (00:00-06:00 Asia/Kolkata)</p>");
    expect(page).toContain("Pings off for this provider");
    expect(page).toContain('<article');
    expect(page).not.toContain('<details');
    expect(page).toContain("Showing 4–6 of 46 runs · Page 2 of 16");
    expect(page).toContain('aria-label="Recent runs pagination"');
  });

  it("describes 48 hours of runs and caps the run card grid at 3 columns", () => {
    context.error = null;
    context.state = { ...schedule, active_run: null, last_run: null, profiles: [],
      history_page: 1, history_page_size: 3, history_total: 46, settings_history: [], history: [] };
    const page = renderWithDashboard(createElement(QuotasPage));
    expect(page).toContain("Past 48 hours · 3 runs per page");
    expect(page).toContain("Showing 1–3 of 46 runs · Page 1 of 16");
    expect(page).toContain("grid-cols-1 md:grid-cols-2 xl:grid-cols-3");
    expect(page).not.toContain("2xl:grid-cols-4");
  });

  it("uses the API page size in the caption and falls back to 3 when it is absent", () => {
    context.error = null;
    context.state = { ...schedule, active_run: null, last_run: null, profiles: [],
      history_page: 1, history_page_size: 5, history_total: 10, settings_history: [], history: [] };
    expect(renderWithDashboard(createElement(QuotasPage))).toContain("Past 48 hours · 5 runs per page");
    context.state = { ...schedule, active_run: null, last_run: null, profiles: [],
      history_page: 1, history_page_size: undefined, history_total: 0, settings_history: [], history: [],
    } as unknown as QuotaState;
    const empty = renderWithDashboard(createElement(QuotasPage));
    expect(empty).toContain("Past 48 hours · 3 runs per page");
    expect(empty).toContain("No runs in the past 48 hours.");
  });

  it("renders a configured no-ping window on no_ping_period rows while leaving legacy quiet-hours labels untouched", () => {
    context.error = null;
    const configuredPolicy: QuotaPolicy = {
      ...policy,
      no_ping: { enabled: true, start: "22:00", end: "06:00", timezone: "UTC" },
    };
    const baseProfile = {
      provider: "claude" as const,
      profile: "B",
      checked_at: "2026-11-30T01:43:58Z",
      quota: null,
      last_ping_at: null,
      reset_pending: false,
      error: null,
    };
    context.state = {
      policy: configuredPolicy,
      last_scheduled_at: null,
      next_scheduled_at: null,
      active_run: null,
      last_run: {
        id: "last",
        source: "cron",
        started_at: "2026-11-30T01:00:00Z",
        finished_at: null,
        status: "no_ping_period",
        profiles: [],
        error: null,
      },
      profiles: [{ ...baseProfile, action: "no_ping_period" }],
      history_page: 1,
      history_page_size: 3,
      history_total: 2,
      settings_history: [],
      history: [
        {
          id: "run-no-ping",
          source: "cron",
          started_at: "2026-11-30T01:00:00Z",
          finished_at: null,
          status: "no_ping_period",
          profiles: [{ ...baseProfile, profile: "A", action: "no_ping_period" }],
          error: null,
        },
        {
          id: "run-legacy",
          source: "cron",
          started_at: "2026-11-29T01:00:00Z",
          finished_at: null,
          status: "skipped_quiet_hours",
          profiles: [{ ...baseProfile, profile: "D", action: "quiet_hours" }],
          error: null,
        },
      ],
    };
    const page = renderWithDashboard(createElement(QuotasPage));
    expect(page).toContain("No-ping period (22:00-06:00 UTC)</p>");
    expect(page).toContain("· No-ping period (22:00-06:00 UTC)</p>");
    expect(page).toContain("Skipped: quiet hours (00:00–06:00 IST)");

    context.state = {
      ...context.state,
      policy: { ...configuredPolicy, no_ping: { ...configuredPolicy.no_ping, enabled: false } },
    };
    const disabledPage = renderWithDashboard(createElement(QuotasPage));
    expect(disabledPage).toContain("No-ping period</p>");
    expect(disabledPage).not.toContain("No-ping period (Off)");
  });

  it("marks the header indicator when every provider's pings are off", () => {
    context.error = null;
    const base: QuotaState = { ...schedule, active_run: null, last_run: null, history: [], profiles: [],
      history_page: 1, history_page_size: 3, history_total: 0, settings_history: [] };
    context.state = base;
    const on = renderToStaticMarkup(createElement(QuotaIndicator));
    expect(on).toContain("bg-success");
    expect(on).not.toContain("pings off");
    context.state = { ...base, policy: { ...policy, ping: { antigravity: true, codex: false, claude: false, opencode: false } } };
    expect(renderToStaticMarkup(createElement(QuotaIndicator))).toContain("bg-success");
    context.state = { ...base, policy: { ...policy, ping: { antigravity: false, codex: false, claude: false, opencode: false } } };
    const off = renderToStaticMarkup(createElement(QuotaIndicator));
    expect(off).toContain("Quota pings off");
    expect(off).toContain("Pings off");
    expect(off).toContain("bg-muted-soft");
    expect(off).not.toContain("Quota refresher paused");
  });
});

describe("quota action labels", () => {
  it("labels the actions of the configurable refresher", () => {
    expect(quotaActionLabel("no_ping_period")).toBe("No-ping period");
    expect(quotaActionLabel("no_ping_period", null)).toBe("No-ping period");
    expect(quotaActionLabel("no_ping_period", {} as QuotaPolicy)).toBe("No-ping period");
    expect(quotaActionLabel("no_ping_period", policy)).toBe("No-ping period (00:00-06:00 Asia/Kolkata)");
    const nonDefaultPolicy: QuotaPolicy = {
      ...policy,
      no_ping: { enabled: true, start: "22:00", end: "06:00", timezone: "UTC" },
    };
    expect(quotaActionLabel("no_ping_period", nonDefaultPolicy)).toBe("No-ping period (22:00-06:00 UTC)");
    expect(
      quotaActionLabel("no_ping_period", {
        ...nonDefaultPolicy,
        no_ping: { ...nonDefaultPolicy.no_ping, enabled: false },
      }),
    ).toBe("No-ping period");
    expect(quotaActionLabel("ping_disabled")).toBe("Pings off for this provider");
    expect(quotaActionLabel("check_only")).toBe("Quota checked; no ping sent");
    expect(quotaActionLabel("pinged")).toBe("Ping sent");
  });

  it("labels the OpenCode monthly guard", () => {
    expect(quotaActionLabel("monthly_below_3_percent")).toBe("Monthly allowance below 3%");
    expect(quotaActionLabel("weekly_below_3_percent")).toBe("Skipped: weekly quota below 3%");
  });

  it("keeps labels for runs recorded before it", () => {
    const nonDefaultPolicy: QuotaPolicy = {
      ...policy,
      no_ping: { enabled: true, start: "22:00", end: "06:00", timezone: "UTC" },
    };
    expect(quotaActionLabel("skipped_paused")).toBe("Skipped: automatic refresher paused");
    expect(quotaActionLabel("skipped_quiet_hours")).toBe("Skipped: quiet hours (00:00–06:00 IST)");
    expect(quotaActionLabel("skipped_quiet_hours", nonDefaultPolicy)).toBe("Skipped: quiet hours (00:00–06:00 IST)");
    expect(quotaActionLabel("quiet_hours")).toBe("Skipped: quiet hours (00:00–06:00 IST)");
    expect(quotaActionLabel("quiet_hours", nonDefaultPolicy)).toBe("Skipped: quiet hours (00:00–06:00 IST)");
    expect(quotaActionLabel("recent_ping_attempt_or_paused")).toBe("Skipped: recent ping attempt or refresher paused");
  });

  it("makes unknown actions readable", () => {
    expect(quotaActionLabel("some_new_action")).toBe("some new action");
  });
});

describe("quota Sign-in cards", () => {
  it("shows each Provider Account's Sign-ins with their eligibility and the consumers that lease them", () => {
    context.state = null;
    context.error = null;
    const page = renderWithDashboard(createElement(QuotasPage), createDashboard({
      initial: {
        signInAccounts: loadedSignIns([
          account({
            id: "a-codex",
            provider: "codex",
            name: "Work",
            sign_ins: [
              signIn({ id: "s-1", name: "Sign-in 1", leases: [lease("Sandbox repo-a")], eligible: false, reason: "all_in_use" }),
              signIn({ id: "s-2", name: "Sign-in 2", eligible: true, reason: "eligible" }),
            ],
          }),
          account({
            id: "a-claude",
            provider: "claude",
            name: "Personal",
            primary: false,
            sign_ins: [signIn({ id: "s-3", name: "Sign-in 1", state: "unknown", eligible: false, reason: "unknown_held", leases: [lease("Sandbox old", "held")] })],
          }),
        ]),
      },
    }));
    expect(page).toContain("Sign-ins behind these quotas");
    expect(page).toContain("In use by Sandbox repo-a");
    expect(page).toContain("In use by a running sandbox or run");
    expect(page).toContain("Eligible now");
    expect(page).toContain("Held by Sandbox old");
    expect(page).toContain("Unknown (held)");
  });
});

describe("quota run rows name the card and explain a skip", () => {
  const row = (overrides: Record<string, unknown>) => ({
    provider: "codex", profile: "acc-1", checked_at: null, quota: null, last_ping_at: null,
    action: "pinged", error: null, ...overrides,
  });
  const withHistory = (profiles: unknown[]) => {
    context.error = null;
    context.state = {
      ...schedule, active_run: null, last_run: null, profiles: [], settings_history: [],
      history_page: 1, history_page_size: 3, history_total: 1,
      history: [{ id: "run-1", source: "cron", started_at: "2026-11-30T01:43:58Z", finished_at: null, status: "ok", profiles, error: null }],
    } as unknown as QuotaState;
    return renderWithDashboard(createElement(QuotasPage));
  };

  it("titles each run row with its card and shows the Sign-in it checked, never the saved card id", () => {
    const page = withHistory([row({ display_name: "Work", sign_in_name: "Sign-in 2" })]);
    expect(page).toContain("Codex · Work");
    expect(page).toContain("Sign-in 2");
    expect(page).toContain("Ping sent");
    expect(page).not.toContain("acc-1");
  });

  it("renders a skipped card with the reason no Sign-in could be leased, not the bare action", () => {
    const page = withHistory([
      row({ profile: "acc-2", display_name: "Personal", action: "skipped", skip_reason: "all_in_use" }),
      row({ profile: "acc-3", display_name: "Spare", action: "skipped", skip_reason: null }),
    ]);
    expect(page).toContain("Codex · Personal");
    expect(page).toContain("Skipped: In use by a running sandbox or run");
    expect(page).toContain("Skipped: no Sign-in can be leased now");
    expect(page).not.toContain(">skipped<");
  });

  it("explains a ping the refresher did not send by its own reason", () => {
    const page = withHistory([row({ display_name: "Work", action: "skipped", skip_reason: "weekly_below_3_percent" })]);
    expect(page).toContain("Skipped: weekly quota below 3%");
  });

  it("keeps the saved slot name on rows recorded before cards carried names", () => {
    const page = withHistory([row({ provider: "claude", profile: "B", action: "pinged" })]);
    expect(page).toContain("Claude · B");
  });

  it("names the skipped card in the observation cards too", () => {
    context.error = null;
    context.state = {
      ...schedule, active_run: null, last_run: null, history: [], history_page: 1, history_page_size: 3,
      history_total: 0, settings_history: [],
      profiles: [row({ display_name: "Work", action: "skipped", skip_reason: "not_ready" })],
    } as unknown as QuotaState;
    const page = renderWithDashboard(createElement(QuotasPage));
    expect(page).toContain("Codex · Work");
    expect(page).toContain("Skipped: Not signed in");
  });

  it.each([
    ["all_in_use", "In use by a running sandbox or run"],
    ["none_configured", "No Sign-in configured"],
    ["weekly_below_3_percent", "weekly quota below 3%"],
    ["monthly_below_3_percent", "monthly allowance below 3%"],
    ["window_already_started", "five-hour window already active"],
    [null, "no Sign-in can be leased now"],
  ])("words the skip reason %s", (reason, text) => {
    expect(skipReasonText(reason)).toBe(text);
  });
});

