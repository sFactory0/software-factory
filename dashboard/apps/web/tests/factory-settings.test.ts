import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { FactorySettingsView } from "@dashboard/types";

const mocks = vi.hoisted(() => ({
  dashboard: {
    factorySettings: null as FactorySettingsView | null,
    setFactorySettings: vi.fn(),
    repoCatalog: { org: "sFactory0", refreshed_at: null, repos: [] as { full_name: string }[] },
    refreshGithubRepos: vi.fn(),
    showToast: vi.fn(),
  },
}));
vi.mock("@/components/dashboard-provider", () => ({ useDashboard: () => mocks.dashboard }));

import SettingsPage from "@/app/settings/page";

const settings: FactorySettingsView = {
  writing_model: "codex-luna",
  default_repository: "sFactory0/software-factory",
  org: "sFactory0",
  updated_at: "2026-11-30T10:00:00Z",
  options: [
    { id: "antigravity-hydrogen-low", provider: "antigravity", model: "gemini-4-hydrogen-low", label: "Antigravity · Gemini 4 Hydrogen Low", is_default: true, thought_levels: [], issues_ready: true, issues_detail: "2 Antigravity account(s) configured" },
    { id: "codex-luna", provider: "codex", model: "gpt-6-luna", label: "Codex · GPT-6 Luna (low)", is_default: false, thought_levels: [], issues_ready: false, issues_detail: "Codex profile B: signed out" },
  ],
};

describe("Factory Settings page", () => {
  beforeEach(() => {
    mocks.dashboard.factorySettings = null;
    mocks.dashboard.repoCatalog.repos = [];
  });

  it("waits cleanly until settings load", () => {
    const html = renderToStaticMarkup(createElement(SettingsPage));
    expect(html).toContain("Factory Settings");
    expect(html).toContain("Loading settings");
    expect(html).not.toContain("settings-save-btn");
  });

  it("shows the saved Writing Model, per-provider readiness, Default Repository and last-saved time", () => {
    mocks.dashboard.factorySettings = settings;
    mocks.dashboard.repoCatalog.repos = [{ full_name: "sFactory0/software-factory" }, { full_name: "sFactory0/app" }];
    const html = renderToStaticMarkup(createElement(SettingsPage));
    expect(html).toContain("Writing Model");
    expect(html).toContain("One model, no fallback");
    expect(html).toContain("Needs attention");
    expect(html).toContain("Codex profile B: signed out");
    expect(html).toContain("Scratchpad Issues will fail with this model");
    expect(html).toContain("None — no preselection");
    expect(html).toContain("sFactory0/software-factory");
    expect(html).toContain("Apply to running sandboxes");
    expect(html).not.toMatch(/Last saved:[^<]*<span[^>]*>[^<]*not saved yet/);
    // Single shared Basic Auth login: no actor is ever shown.
    expect(html).not.toMatch(/saved by|operator:/i);
  });

  it("explains defaults before anything is saved and keeps Save disabled until something changes", () => {
    mocks.dashboard.factorySettings = { ...settings, updated_at: null };
    const html = renderToStaticMarkup(createElement(SettingsPage));
    expect(html).toContain("not saved yet — using defaults");
    expect(html).toMatch(/id="settings-save-btn"[^>]*disabled/);
  });
});
