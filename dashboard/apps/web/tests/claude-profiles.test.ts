import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { ClaudeProfileView } from "@dashboard/types";
import { ClaudeProfileCard } from "@/components/claude-profile-card";
import { ownerRefreshMessage } from "@/components/provider-profile-card";

const base: ClaudeProfileView = {
  profile: "A",
  role: "sandbox",
  saved_login: true,
  state: "available",
  owner: null,
  account: "dev@example.test",
  last_login_at: null,
  attempt: null,
};

const render = (row: ClaudeProfileView) =>
  renderToStaticMarkup(
    createElement(ClaudeProfileCard, {
      row,
      now: Date.parse("2026-11-28T12:00:00Z"),
      busy: false,
      act: async () => true,
    }),
  );

describe("Claude profile login", () => {
  it("blocks login while a sandbox or refresher owns the profile", () => {
    for (const state of ["in use", "quota refresher", "unknown"]) {
      const html = render({ ...base, state, owner: "repo-sandbox" });
      expect(html).toContain("repo-sandbox");
      expect(html).toContain("disabled");
      expect(html).toContain("until this profile is free");
    }
  });

  it("calls only a verifiably running sandbox the owner, not a reservation or a missing sandbox", () => {
    const running = render({ ...base, state: "in use", owner: "live-sandbox" });
    expect(running).toContain("In use by");
    expect(running).toContain("live-sandbox");

    const reserving = render({
      ...base,
      profile: "C",
      state: "reserving",
      owner: "software-factory-10b126ef",
      clearable_at: "2026-11-29T16:55:37Z",
    });
    expect(reserving).toContain("Reserved by a launch");
    expect(reserving).toContain("software-factory-10b126ef");
    expect(reserving).toContain("Clearable after");
    expect(reserving).toContain("can be cleared once the time above passes");
    expect(reserving).not.toContain("In use by");
    expect(reserving).toContain("until this profile is free");

    const unverified = render({ ...base, state: "unknown", owner: "live-sandbox" });
    expect(unverified).toContain("Recorded owner");
    expect(unverified).not.toContain("In use by");

    const stale = render({ ...base, profile: "C", state: "stale", owner: "software-factory-10b126ef" });
    expect(stale).toContain("Last claimed by");
    expect(stale).toContain("claim is stale and can be cleared");
    expect(stale).not.toContain("In use by");
    expect(stale).not.toContain("Clearable after");
  });

  it("renders a resumable Anthropic sign-in URL, code#state input, expiry, and cancellation", () => {
    const html = render({
      ...base,
      state: "login",
      attempt: {
        id: "attempt-1",
        status: "pending",
        started_at: "2026-11-28T12:00:00Z",
        expires_at: "2026-11-28T12:15:00Z",
        finished_at: null,
        error: null,
        authorization_url: "https://claude.com/cai/oauth/authorize?code=true&state=abc",
      },
    });
    expect(html).toContain("https://claude.com/cai/oauth/authorize?code=true&amp;state=abc");
    expect(html).toContain("Open Anthropic sign-in");
    expect(html).toContain("Paste authorization code (code#state)");
    expect(html).toContain("Complete login for A");
    expect(html).toContain("15m 0s");
    expect(html).toContain("Cancel login for A");
    expect(html).not.toContain("Re-login to A");
  });

  it("shows saving progress and hides login and cancel buttons while persisting credentials", () => {
    const html = render({
      ...base,
      state: "login",
      attempt: {
        id: "attempt-save",
        status: "saving",
        started_at: "2026-11-28T12:00:00Z",
        expires_at: "2026-11-28T12:15:00Z",
        finished_at: null,
        error: null,
        authorization_url: null,
      },
    });
    expect(html).toContain("Saving Anthropic sign-in");
    expect(html).not.toContain("Cancel login for A");
    expect(html).not.toContain("Re-login to A");
  });

  it("distinguishes saved credentials from validity and retains previous identity after failure", () => {
    const html = render({
      ...base,
      attempt: {
        id: "attempt-2",
        status: "failed",
        started_at: "2026-11-28T12:00:00Z",
        expires_at: "2026-11-28T12:15:00Z",
        finished_at: "2026-11-28T12:01:00Z",
        authorization_url: null,
        error: "Sign-in could not complete.",
      },
    });
    expect(html).toContain("dev@example.test");
    expect(html).toContain("validity not checked");
    expect(html).toContain("Sign-in could not complete.");
    expect(html).toContain("text-error");
    expect(html).not.toContain("text-danger");
    expect(html).toContain("Re-login");
  });
});

describe("Claude profile claim refresh", () => {
  it("offers the refresh control on sandbox profiles A and C only", () => {
    for (const profile of ["A", "C"] as const) {
      const html = render({ ...base, profile, role: "sandbox" });
      expect(html).toContain(`aria-label="Refresh sandbox claim for ${profile}"`);
      expect(html).toContain("Refresh claim");
    }
    const refresher = render({ ...base, profile: "B", role: "quota refresher" });
    expect(refresher).not.toContain("Refresh claim");
  });

  it("explains each refresh outcome without implying a cleared claim when it was kept", () => {
    expect(ownerRefreshMessage({ label: "A", result: "cleared", owner: "old-sandbox" })).toContain(
      "Cleared the stale claim from old-sandbox",
    );
    expect(ownerRefreshMessage({ label: "A", result: "in_use", owner: "live-sandbox" })).toContain(
      "still running, so its claim was kept",
    );
    expect(ownerRefreshMessage({ label: "C", result: "reserving", owner: "new" })).toContain("claim was kept");
    const reserving = ownerRefreshMessage(
      { label: "C", result: "reserving", owner: "new" },
      "2026-11-29T16:55:37Z",
    );
    expect(reserving).toContain("may still be starting, so its claim was kept");
    expect(reserving).toContain("it can be cleared after");
    expect(ownerRefreshMessage({ label: "C", result: "unknown", owner: "x" })).toContain("claim was kept");
    expect(ownerRefreshMessage({ label: "A", result: "free", owner: null })).toContain("is free");
  });

  it("ignores failed or empty responses so the page error stays the only signal", () => {
    expect(ownerRefreshMessage(false)).toBeNull();
    expect(ownerRefreshMessage(true)).toBeNull();
    expect(ownerRefreshMessage(null)).toBeNull();
  });
});
