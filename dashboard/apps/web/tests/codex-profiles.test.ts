import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { CodexProfileView } from "@dashboard/types";
import { CodexProfileCard } from "@/components/codex-profile-card";

const base: CodexProfileView = {
  profile: "A", role: "sandbox", saved_login: true, state: "available", owner: null,
  account: "alice@example.test", last_login_at: null, attempt: null,
};
const render = (row: CodexProfileView) => renderToStaticMarkup(createElement(CodexProfileCard, {
  row, now: Date.parse("2026-11-28T12:00:00Z"), busy: false, act: async () => {},
}));

describe("Codex profile login", () => {
  it("blocks login while a sandbox or refresher owns the profile", () => {
    for (const state of ["in use", "quota refresher", "unknown"]) {
      const html = render({ ...base, state, owner: "repo-sandbox" });
      expect(html).toContain("repo-sandbox");
      expect(html).toContain("disabled");
      expect(html).toContain("until this profile is free");
    }
  });

  it("labels a launch reservation as reserved, not in use, and says when it can be cleared", () => {
    const html = render({ ...base, state: "reserving", owner: "repo-sandbox", clearable_at: "2026-11-29T16:55:37Z" });
    expect(html).toContain("Reserved by a launch");
    expect(html).toContain("Clearable after");
    expect(html).not.toContain("In use by");
    expect(html).toContain("until this profile is free");
  });

  it("renders a resumable sign-in code with copy button, expiry, and cancellation", () => {
    const html = render({ ...base, state: "login", attempt: {
      id: "attempt-1", status: "pending", started_at: "2026-11-28T12:00:00Z",
      expires_at: "2026-11-28T12:15:00Z", finished_at: null, error: null,
      verification_url: "https://auth.openai.com/codex/device", user_code: "ABCD-1234",
    } });
    expect(html).toContain("ABCD-1234");
    expect(html).toContain("Copy code");
    expect(html).toContain("https://auth.openai.com/codex/device");
    expect(html).toContain("15m 0s");
    expect(html).toContain("Cancel login for A");
    expect(html).not.toContain("Re-login to A");
  });

  it("shows saving progress and hides login and cancel buttons while persisting credentials", () => {
    const html = render({ ...base, state: "login", attempt: {
      id: "attempt-save", status: "saving", started_at: "2026-11-28T12:00:00Z",
      expires_at: "2026-11-28T12:15:00Z", finished_at: null, error: null,
      verification_url: null, user_code: null,
    } });
    expect(html).toContain("Saving ChatGPT sign-in");
    expect(html).not.toContain("Cancel login for A");
    expect(html).not.toContain("Re-login to A");
  });

  it("distinguishes saved credentials from validity and retains previous identity after failure", () => {
    const html = render({ ...base, attempt: {
      id: "attempt-2", status: "failed", started_at: "2026-11-28T12:00:00Z",
      expires_at: "2026-11-28T12:15:00Z", finished_at: "2026-11-28T12:01:00Z",
      verification_url: null, user_code: null, error: "Sign-in could not complete.",
    } });
    expect(html).toContain("alice@example.test");
    expect(html).toContain("validity not checked");
    expect(html).toContain("Sign-in could not complete.");
    expect(html).toContain("text-error");
    expect(html).not.toContain("text-danger");
    expect(html).toContain("Re-login");
  });
});
