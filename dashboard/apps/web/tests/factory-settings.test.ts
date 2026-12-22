import { createElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { FactorySettingsView } from "@dashboard/types";

const nav = vi.hoisted(() => ({ search: "" }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

import SettingsPage from "@/app/settings/page";
import { createDashboard } from "@/lib/dashboard";
import { renderWithDashboard } from "./support/render";

const settings: FactorySettingsView = {
  writing_model: "codex-luna",
  writing_effort: "low",
  default_repository: "sFactory0/software-factory",
  org: "sFactory0",
  updated_at: "2026-11-30T10:00:00Z",
  work_on_issues_template: "Work on these:\n{{issues}}",
  work_on_issues_default: "Default:\n{{issues}}",
  issue_improvement_prompt: "Be terse and specific.",
  issue_improvement_default: "Default improvement prompt.",
  options: [
    {
      id: "antigravity-hydrogen",
      provider: "antigravity",
      model: "gemini-4-hydrogen",
      label: "Antigravity · Gemini 4 Hydrogen",
      is_default: true,
      thought_levels: [
        { id: "low", label: "Low" },
        { id: "medium", label: "Medium" },
        { id: "high", label: "High" },
        { id: "xhigh", label: "Extra High" },
      ],
      default_thought_level: "xhigh",
      issues_ready: true,
      issues_detail: "2 Antigravity account(s) configured",
    },
    {
      id: "codex-luna",
      provider: "codex",
      model: "gpt-6-luna",
      label: "Codex · GPT-6 Luna",
      is_default: false,
      thought_levels: [
        { id: "low", label: "Low" },
        { id: "medium", label: "Medium" },
        { id: "high", label: "High" },
        { id: "xhigh", label: "Extra High" },
        { id: "max", label: "Max" },
      ],
      default_thought_level: "medium",
      issues_ready: false,
      issues_detail: "Codex profile B: signed out",
    },
  ],
};

const repo = (full_name: string) => ({ full_name, name: full_name.split("/")[1], owner: "sFactory0" });

function render(
  saved: FactorySettingsView | null,
  repos: { full_name: string }[] = [],
  section = "general",
): string {
  nav.search = section ? `section=${section}` : "";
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

beforeEach(() => {
  nav.search = "";
});

describe("Factory Settings General section", () => {
  it("waits cleanly until settings load", () => {
    const html = render(null);
    expect(html).toContain("Factory Settings");
    expect(html).toContain("Loading settings");
    expect(html).not.toContain("settings-save-btn");
  });

  it("shows the saved Writing Model, per-provider readiness, Default Repository and last-saved time without other sections", () => {
    const html = render(settings, [
      { full_name: "sFactory0/software-factory" },
      { full_name: "sFactory0/app" },
    ]);
    expect(html).toContain("Writing Model");
    expect(html).not.toContain("Default Subagent Model");
    expect(html).toContain('id="settings-writing-model-select"');
    expect(html).toContain('id="settings-writing-effort-select"');
    expect(html).not.toContain('id="settings-subagent-model-select"');
    expect(html).toContain("Thinking Effort");
    expect(html).toContain("One model, no fallback");
    expect(html).toContain("Needs attention");
    expect(html).toContain("Codex profile B: signed out");
    expect(html).toContain("Scratchpad Issues will fail with this model");
    expect(html).toContain("None — no preselection");
    expect(html).toContain("sFactory0/software-factory");
    expect(html).toContain("Apply to running sandboxes");
    expect(html).not.toMatch(/Last saved:[^<]*<span[^>]*>[^<]*not saved yet/);
    expect(html).not.toMatch(/saved by|operator:/i);
    expect(html).not.toContain('id="settings-prompts"');
    expect(html).not.toContain('id="settings-quota-refresher"');
  });

  it("names a removed Writing Model and uses the Built-in Default until the operator saves, never blocking Save", () => {
    const html = render({
      ...settings,
      writing_model: "antigravity-hydrogen",
      writing_model_fallback: {
        removed: "opencode-mimo-free",
        to: "antigravity-hydrogen",
        reason: "removed_from_built_in_catalog",
      },
    });
    expect(html).toContain("opencode-mimo-free");
    expect(html).toContain("was removed from the built-in catalog");
    expect(html).toContain("Save to record this choice");
    expect(html).not.toContain("choose a replacement");
    expect(html).not.toMatch(/id="settings-save-btn"[^>]*disabled=""/);
  });

  it("explains defaults before anything is saved and keeps Save disabled until something changes", () => {
    const html = render({ ...settings, updated_at: null });
    expect(html).toContain("not saved yet — using defaults");
    expect(html).toMatch(/id="settings-save-btn"[^>]*disabled=""/);
  });
});

describe("Factory Settings Prompts section", () => {
  it("shows only Prompts controls when ?section=prompts is selected", () => {
    const html = render(settings, [], "prompts");
    expect(html).toContain('id="settings-prompts"');
    expect(html).toContain('id="settings-prompts-save-btn"');
    expect(html).toMatch(/id="settings-prompts-save-btn"[^>]*disabled=""/);
    expect(html).not.toContain('id="settings-writing-model"');
    expect(html).not.toContain('id="settings-host-defaults"');
  });

  it("shows the shared Work on Issues Template with its placeholder and Reset to default", () => {
    const html = render(settings, [], "prompts");
    expect(html).toContain("Work on Issues");
    expect(html).toMatch(/id="settings-work-on-issues-template"[^>]*>Work on these:\n\{\{issues\}\}<\/textarea>/);
    expect(html).toContain("Open in Builder");
    expect(html).toMatch(/id="settings-work-on-issues-reset"[^>]*>Reset to default/);
    expect(html).not.toMatch(/id="settings-work-on-issues-reset"[^>]*disabled=""/);
    expect(html).not.toContain("cannot be empty");
  });

  it("disables Reset to default when the template already is the default", () => {
    const html = render({ ...settings, work_on_issues_template: "Default:\n{{issues}}" }, [], "prompts");
    expect(html).toMatch(/id="settings-work-on-issues-reset"[^>]*disabled=""/);
  });

  it("shows the shared Issue Improvement Prompt with its limit and Reset to default", () => {
    const html = render(settings, [], "prompts");
    expect(html).toContain("Issue Improvement Prompt");
    expect(html).toMatch(/id="settings-issue-improvement-prompt"[^>]*>Be terse and specific\.<\/textarea>/);
    expect(html).toMatch(/id="settings-issue-improvement-prompt"[^>]*maxLength="8000"/);
    expect(html).toContain("22 / 8,000");
    expect(html).toMatch(/JSON reply|reply format/i);
    expect(html).toMatch(/id="settings-issue-improvement-reset"[^>]*>Reset to default/);
    expect(html).not.toMatch(/id="settings-issue-improvement-reset"[^>]*disabled=""/);
  });

  it("disables the prompt's Reset to default when it already is the default", () => {
    const html = render({ ...settings, issue_improvement_prompt: "Default improvement prompt." }, [], "prompts");
    expect(html).toMatch(/id="settings-issue-improvement-reset"[^>]*disabled=""/);
  });
});
