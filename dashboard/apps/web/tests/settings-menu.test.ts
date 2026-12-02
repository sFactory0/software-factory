import { describe, expect, it, vi } from "vitest";
import { settingsPanel, CONNECTION_PANELS, SETTINGS_CATEGORIES } from "@/lib/settings-navigation";
import { applySettingsImport, createSettingsVisit, importFields } from "@/lib/settings-visit";
import type { SettingsTransferSection } from "@dashboard/types";

const section = (id: string, keys: string[]): SettingsTransferSection => ({
  id,
  label: id,
  status: "changed",
  warnings: [],
  skipped: [],
  fields: keys.map((key) => ({ key, label: key, current: "old", incoming: "new", change: "changed" })),
});

describe("Settings destinations", () => {
  it.each([
    ["", "settings-general"],
    ["#unknown", "settings-general"],
    ["#settings-connections", "settings-modal-profiles"],
    ["#settings-host-timezone", "settings-host-defaults"],
    ["#settings-issue-improvement-prompt", "settings-issue-prompts"],
    ["#settings-work-on-issues-template", "settings-issue-prompts"],
    ["#settings-quota-save-btn", "settings-quota-refresher"],
    ["#settings-import", "settings-backup-transfer"],
    ["#settings-credentials-transfer", "settings-backup-transfer"],
    ["#settings-github-org", "settings-github-access"],
    ["#settings-tunnel-domain", "settings-cloudflare-tunnel"],
    ["#settings-age-private-key", "settings-config-store"],
    ["#settings-resource-plane-domain", "settings-resource-plane"],
  ])("opens %s in %s", (hash, expected) => expect(settingsPanel(hash)).toBe(expected));

  it("resolves every menu destination, including the Connections parent", () => {
    for (const { id } of [...SETTINGS_CATEGORIES, ...CONNECTION_PANELS]) {
      expect(settingsPanel(`#${id}`)).toBe(id === "settings-connections" ? "settings-modal-profiles" : id);
    }
  });
});

describe("Settings visit", () => {
  it("serializes operations and unlocks after a failure", async () => {
    const visit = createSettingsVisit();
    let release!: () => void;
    const pending = visit.run(
      () =>
        new Promise<void>((resolve) => {
          release = resolve;
        }),
    );
    const conflicting = vi.fn(async () => {});
    await visit.run(conflicting);
    expect(conflicting).not.toHaveBeenCalled();
    expect(visit.snapshot().busy).toBe(true);
    release();
    await pending;
    await expect(
      visit.run(async () => {
        throw new Error("refused");
      }),
    ).rejects.toThrow("refused");
    expect(visit.snapshot().busy).toBe(false);
  });

  it("cancels an import before it writes and keeps hidden drafts", async () => {
    const visit = createSettingsVisit();
    const reset = vi.fn();
    visit.register("factory_settings.issue_improvement_prompt", { dirty: true, reset });
    const apply = vi.fn(async () => null);
    await applySettingsImport({
      visit,
      sections: [section("factory_settings", ["issue_improvement_prompt"])],
      confirm: async () => false,
      apply,
      refresh: async (sections) => sections,
    });
    expect(apply).not.toHaveBeenCalled();
    expect(reset).not.toHaveBeenCalled();
    expect(visit.dirty(["factory_settings.issue_improvement_prompt"])).toBe(true);
  });

  it("resets only imported and refreshed fields, preserving skipped, failed and unrelated drafts", async () => {
    const visit = createSettingsVisit();
    const reset = Object.fromEntries(["git_name", "timezone", "git_email", "prompt", "quota"].map((k) => [k, vi.fn()]));
    for (const key of ["git_name", "timezone", "git_email"])
      visit.register(`host_settings.${key}`, { dirty: true, reset: reset[key] });
    visit.register("factory_settings.prompt", { dirty: true, reset: reset.prompt });
    visit.register("quota_refresher.quota", { dirty: true, reset: reset.quota });
    const host = {
      ...section("host_settings", ["git_name", "timezone"]),
      skipped: [{ field: "timezone", reason: "invalid" }],
    };
    const factory = section("factory_settings", ["prompt"]);
    const quota = section("quota_refresher", ["quota"]);
    await applySettingsImport({
      visit,
      sections: [host, factory, quota],
      confirm: async () => true,
      apply: async () => ({
        sections: [
          { ...host, outcome: "applied" },
          { ...factory, outcome: "failed" },
          { ...quota, outcome: "applied" },
        ],
      }),
      refresh: async (sections) => sections.filter((s) => s.id !== "quota_refresher"),
    });
    expect(reset.git_name).toHaveBeenCalledOnce();
    for (const key of ["timezone", "git_email", "prompt", "quota"]) expect(reset[key]).not.toHaveBeenCalled();
  });

  it("excludes invalid quota groups and accepts unchanged imported fields", () => {
    const quota = section("quota_refresher", ["ping.codex", "interval_minutes"]);
    quota.skipped.push({ field: "Ping Settings", reason: "not an object" });
    quota.fields[1].change = "unchanged";
    expect(importFields([quota])).toEqual(["quota_refresher.interval_minutes"]);
  });

  it("awaits draft rebasing before allowing another operation", async () => {
    const visit = createSettingsVisit();
    let release!: () => void;
    visit.register("host_settings.timezone", {
      dirty: true,
      reset: () =>
        new Promise<void>((resolve) => {
          release = resolve;
        }),
    });
    const pending = visit.run(() => visit.clear(["host_settings.timezone"]));
    expect(visit.snapshot().busy).toBe(true);
    release();
    await pending;
    expect(visit.snapshot().busy).toBe(false);
  });
});
