import { createElement } from "react";
import { describe, expect, it } from "vitest";
import type { FactorySettingsView } from "@dashboard/types";
import SettingsPage from "@/app/settings/page";
import { createDashboard } from "@/lib/dashboard";
import { renderWithDashboard } from "./support/render";

const settings: FactorySettingsView = {
  writing_model: "codex-luna",
  default_repository: "sFactory0/software-factory",
  org: "sFactory0",
  updated_at: "2026-11-30T10:00:00Z",
  work_on_issues_template: "Work on these:\n{{issues}}",
  work_on_issues_default: "Default:\n{{issues}}",
  issue_improvement_prompt: "Be terse and specific.",
  issue_improvement_default: "Default improvement prompt.",
  options: [
    { id: "antigravity-hydrogen-low", provider: "antigravity", model: "gemini-4-hydrogen-low", label: "Antigravity · Gemini 4 Hydrogen Low", is_default: true, thought_levels: [], issues_ready: true, issues_detail: "2 Antigravity account(s) configured" },
    { id: "codex-luna", provider: "codex", model: "gpt-6-luna", label: "Codex · GPT-6 Luna (low)", is_default: false, thought_levels: [], issues_ready: false, issues_detail: "Codex profile B: signed out" },
  ],
};

const repo = (full_name: string) => ({ full_name, name: full_name.split("/")[1], owner: "sFactory0" });

function render(
  saved: FactorySettingsView | null,
  repos: { full_name: string }[] = [],
): string {
  return renderWithDashboard(
    createElement(SettingsPage),
    createDashboard({
      initial: {
        factorySettings: {
          settings: saved,
          catalog: { org: "sFactory0", refreshed_at: null, repos: repos.map((r) => repo(r.full_name)) } as never,
        },
      },
    }),
  );
}

describe("Factory Settings page", () => {
  it("waits cleanly until settings load", () => {
    const html = render(null);
    expect(html).toContain("Factory Settings");
    expect(html).toContain("Loading settings");
    expect(html).not.toContain("settings-save-btn");
  });

  it("shows the saved Writing Model, per-provider readiness, Default Repository and last-saved time", () => {
    const html = render(settings, [
      { full_name: "sFactory0/software-factory" },
      { full_name: "sFactory0/app" },
    ]);
    expect(html).toContain("Writing Model");
    expect(html).toContain("One model, no fallback");
    expect(html).toContain("Needs attention");
    expect(html).toContain("Codex profile B: signed out");
    expect(html).toContain("Scratchpad Issues will fail with this model");
    expect(html).toContain("None — no preselection");
    expect(html).toContain("sFactory0/software-factory");
    expect(html).toContain("Apply saved Writing Model to running sandboxes");
    expect(html).not.toMatch(/Last saved:[^<]*<span[^>]*>[^<]*not saved yet/);
    // Single shared Basic Auth login: no actor is ever shown.
    expect(html).not.toMatch(/saved by|operator:/i);
  });

  it("shows the shared Work on Issues Template with its placeholder and Reset to default", () => {
    const html = render(settings);
    expect(html).toContain("Work on Issues");
    expect(html).toMatch(/id="settings-work-on-issues-template"[^>]*>Work on these:\n\{\{issues\}\}<\/textarea>/);
    expect(html).toContain("Open in Builder");
    expect(html).toMatch(/id="settings-work-on-issues-reset"[^>]*>Reset to default/);
    expect(html).not.toMatch(/id="settings-work-on-issues-reset"[^>]*disabled=""/);
    expect(html).not.toContain("cannot be empty");
  });

  it("mounts the Quota Refresher section after Work on Issues, with its own Save", () => {
    const html = render(settings);
    const workOnIssues = html.indexOf('id="settings-work-on-issues"');
    const quotaRefresher = html.indexOf('id="settings-quota-refresher"');
    expect(workOnIssues).toBeGreaterThan(-1);
    expect(quotaRefresher).toBeGreaterThan(workOnIssues);
    expect(html).toContain("Loading Quota Refresher settings…");
    expect(html).toContain('id="settings-save-btn"');
    expect(html.indexOf('id="settings-save-btn"')).toBeLessThan(quotaRefresher);
  });

  it("keeps the Quota Refresher section reachable while Factory Settings load", () => {
    const html = render(null);
    expect(html).toContain("Loading settings");
    expect(html).toContain('id="settings-quota-refresher"');
  });

  it("disables Reset to default when the template already is the default", () => {
    const html = render({ ...settings, work_on_issues_template: "Default:\n{{issues}}" });
    expect(html).toMatch(/id="settings-work-on-issues-reset"[^>]*disabled=""/);
  });

  it("shows the shared Issue Improvement Prompt with its limit and Reset to default", () => {
    const html = render(settings);
    expect(html).toContain("Issue Improvement Prompt");
    expect(html).toMatch(/id="settings-issue-improvement-prompt"[^>]*>Be terse and specific\.<\/textarea>/);
    expect(html).toMatch(/id="settings-issue-improvement-prompt"[^>]*maxLength="8000"/);
    expect(html).toContain("22 / 8,000");
    // The reply format is fixed in code, so the page says so instead of offering it.
    expect(html).toMatch(/JSON reply|reply format/i);
    expect(html).toMatch(/id="settings-issue-improvement-reset"[^>]*>Reset to default/);
    expect(html).not.toMatch(/id="settings-issue-improvement-reset"[^>]*disabled=""/);
  });

  it("disables the prompt's Reset to default when it already is the default", () => {
    const html = render({ ...settings, issue_improvement_prompt: "Default improvement prompt." });
    expect(html).toMatch(/id="settings-issue-improvement-reset"[^>]*disabled=""/);
  });

  it("explains defaults before anything is saved and keeps Save disabled until something changes", () => {
    const html = render({ ...settings, updated_at: null });
    expect(html).toContain("not saved yet — using defaults");
    expect(html).toMatch(/id="settings-save-btn"[^>]*disabled=""/);
  });
});
