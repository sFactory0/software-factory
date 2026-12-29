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
  options: [
    {
      id: "antigravity-helium",
      provider: "antigravity",
      model: "gemini-helium",
      label: "Antigravity · Gemini Helium",
      is_default: true,
      thought_levels: [
        { id: "low", label: "Low" },
        { id: "medium", label: "Medium" },
        { id: "high", label: "High" },
        { id: "xhigh", label: "Extra High" },
      ],
      default_thought_level: "xhigh",
      provider_ready: true,
      provider_detail: "2 Antigravity account(s) configured",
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
      provider_ready: false,
      provider_detail: "Codex profile B: signed out",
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
    expect(html).toContain("Provider readiness for the Writing Model");
    expect(html).toContain("Needs attention");
    expect(html).toContain("Codex profile B: signed out");
    expect(html).toContain("The Writing Model cannot use this model yet: Codex profile B: signed out.");
    expect(html).toContain("Sandbox launches can still use it where the provider is signed in.");
    expect(html).toContain("None — no preselection");
    expect(html).toContain("sFactory0/software-factory");
    expect(html).toContain('id="settings-writing-catalog"');
    expect(html).toContain("Writing Model catalog");
    expect(html).toContain("Apply to running sandboxes");
    expect(html).not.toMatch(/Last saved:[^<]*<span[^>]*>[^<]*not saved yet/);
    expect(html).not.toMatch(/saved by|operator:/i);
    expect(html).not.toContain('id="settings-prompts"');
    expect(html).not.toContain('id="settings-quota-refresher"');
  });

  it("names a removed Writing Model and uses the Built-in Default until the operator saves, never blocking Save", () => {
    const html = render({
      ...settings,
      writing_model: "antigravity-helium",
      writing_model_fallback: {
        removed: "opencode-mimo-free",
        to: "antigravity-helium",
        reason: "removed_from_built_in_catalog",
      },
    });
    expect(html).toContain("opencode-mimo-free");
    expect(html).toContain("was removed from the built-in catalog");
    expect(html).toContain("Save to record this choice");
    expect(html).not.toContain("choose a replacement");
    expect(html).not.toMatch(/id="settings-save-btn"[^>]*disabled=""/);
  });

  it("shows a merged override ready under its merged label, and a fallback target that is not ready as needing attention", () => {
    const [antigravity, codex] = settings.options;
    const html = render({
      ...settings,
      writing_model: "antigravity-helium",
      writing_model_fallback: {
        removed: "opencode-go-deepseek",
        to: "antigravity-helium",
        reason: "removed_from_built_in_catalog",
      },
      options: [
        { ...antigravity, label: "Antigravity · Team", provider_ready: false, provider_detail: "Antigravity signed out" },
        { ...codex, label: "Codex · Mine", provider_ready: true, provider_detail: "Codex sign-in is ready" },
      ],
    });
    const row = (label: string) => html.match(new RegExp(`<li\\b[^>]*>(?:(?!</li>).)*${label}(?:(?!</li>).)*</li>`, "s"))?.[0] ?? "";

    expect(row("Codex · Mine")).toContain(">Ready<");
    expect(row("Codex · Mine")).toContain("Codex sign-in is ready");
    expect(row("Antigravity · Team")).toContain(">Needs attention<");
    expect(html).toContain("The Writing Model cannot use this model yet: Antigravity signed out.");
    expect(html).toContain("Sandbox launches can still use it where the provider is signed in.");
  });

  it("explains defaults before anything is saved and keeps Save disabled until something changes", () => {
    const html = render({ ...settings, updated_at: null });
    expect(html).toContain("not saved yet — using defaults");
    expect(html).toMatch(/id="settings-save-btn"[^>]*disabled=""/);
  });
});
