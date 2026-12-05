import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  CreateAppPayloadSchema,
  FEATURE_FLAGS,
  FreshSandboxLaunchPayloadSchema,
  LAUNCH_OPTIONS,
  LaunchOptionValuesSchema,
  LaunchOptionsManifestSchema,
  SandboxFeaturesSchema,
  SnapshotLaunchPayloadSchema,
} from "@dashboard/types";
import { initialDraft } from "@/lib/dashboard/builder/draft";
import { launchRequestBody } from "@/lib/dashboard/builder/launch-request";

// The fixture is the backend's GET /api/launch-options (a Python test pins it to the route), so these
// checks hold every dashboard launch-option list to the one manifest (ADR 0149 pattern, ADR 0150).
const fixture = JSON.parse(
  readFileSync(new URL("../../../packages/types/src/launch-options.json", import.meta.url), "utf8"),
);

const optionNames = LAUNCH_OPTIONS.map((option) => option.name);

describe("the dashboard's Launch Options manifest", () => {
  it("is the shape GET /api/launch-options serves, in command-line order", () => {
    expect(LaunchOptionsManifestSchema.parse(fixture)).toEqual(LAUNCH_OPTIONS);
    expect(new Set(optionNames).size).toBe(optionNames.length);
  });

  it("derives the Builder's feature flags in backend match order", () => {
    expect(FEATURE_FLAGS).toEqual(["vm", "react_native", "xfce", "modal", "sops"]);
  });

  it("gives every launch option a field in the draft and the launch request", () => {
    const draft = initialDraft();
    const body = launchRequestBody(draft, "all");
    for (const name of optionNames) {
      expect(draft).toHaveProperty(name);
      expect(body).toHaveProperty(name);
    }
  });

  it("builds every request schema from the same option fields", () => {
    for (const schema of [
      LaunchOptionValuesSchema,
      CreateAppPayloadSchema,
      FreshSandboxLaunchPayloadSchema,
      SnapshotLaunchPayloadSchema,
    ]) {
      for (const name of optionNames) expect(Object.keys(schema.shape)).toContain(name);
    }
  });

  it("records a Sandbox Feature for every matched option", () => {
    for (const flag of FEATURE_FLAGS) expect(Object.keys(SandboxFeaturesSchema.shape)).toContain(flag);
  });
});
