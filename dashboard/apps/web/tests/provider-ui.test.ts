import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { ProviderManifestSchema } from "@dashboard/types";
import { PROVIDER_TABS } from "@/components/provider-tabs";
import {
  PROVIDER_LABELS,
  PROVIDER_UI_DATA,
  PROVIDER_UI_LIST,
  providerLabel,
  providerLabelsFor,
  providerSharing,
  providersFor,
} from "@/lib/provider-ui";

// The fixture is the backend's GET /api/providers (a Python test pins it to the route), so these checks hold the
// dashboard's table to the Provider Registry (ADR 0149, decision 4).
const manifest = ProviderManifestSchema.parse(JSON.parse(readFileSync(new URL("./fixtures/provider-manifest.json", import.meta.url), "utf8")));

describe("PROVIDER_UI_DATA agrees with the Provider manifest", () => {
  it("declares one row per manifest id, in dashboard order, with matching titles, sharing modes and capabilities", () => {
    const manifestIds = manifest.map((entry) => entry.id);
    expect(Object.keys(PROVIDER_UI_DATA)).toEqual(manifestIds);
    expect(PROVIDER_UI_LIST.map((entry) => entry.id)).toEqual(manifestIds);

    for (const entry of manifest) {
      const data = PROVIDER_UI_DATA[entry.id as keyof typeof PROVIDER_UI_DATA];
      expect(data.id).toBe(entry.id);
      expect(data.tabLabel).toBe(entry.title);
      expect(data.sharing).toBe(entry.sharing);
      expect(data.quota).toBe(entry.quota);
      expect(providerSharing(entry.id)).toBe(entry.sharing);
    }
  });

  it("derives capability subsets and safe fallback labels from PROVIDER_UI_DATA", () => {
    expect(providersFor("quota")).toEqual(manifest.filter((entry) => entry.quota).map((entry) => entry.id));
    expect(PROVIDER_LABELS).toEqual(Object.fromEntries(manifest.map((entry) => [entry.id, entry.title])));
    expect(providerLabelsFor(providersFor("quota"))).toEqual(
      Object.fromEntries(manifest.filter((entry) => entry.quota).map((entry) => [entry.id, entry.title])),
    );

    for (const entry of manifest) {
      expect(providerLabel(entry.id)).toBe(entry.title);
    }
    for (const fallback of ["custom", "toString", "valueOf", "constructor", "__proto__"]) {
      expect(providerLabel(fallback)).toBe(fallback);
      expect(providerSharing(fallback)).toBe("exclusive");
    }
  });
});

describe("Provider tabs follow the manifest", () => {
  it("has one tab per manifest Provider, in order, and no Factory Host tab", () => {
    expect(PROVIDER_TABS.map((tab) => tab.id)).toEqual(manifest.map((entry) => entry.id));
    expect(PROVIDER_TABS.map((tab) => tab.label)).toEqual(manifest.map((entry) => entry.title));
  });
});
