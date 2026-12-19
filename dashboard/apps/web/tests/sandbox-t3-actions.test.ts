import { describe, expect, it } from "vitest";
import type { SandboxSummary } from "@dashboard/types";

import { supportsT3ConnectToggle, usesDirectT3Link } from "@/lib/sandbox-t3-actions";

const sandbox = (backend?: string) =>
  ({ id: "sb-1", name: "sb-1", running: true, ...(backend ? { backend } : {}) }) as unknown as SandboxSummary;

describe("the Sandboxes page's per-backend T3 actions", () => {
  it("keeps the direct T3 link for OpenShell alone; Modal and Docker Cloud open the Pairing Links modal", () => {
    expect(usesDirectT3Link(sandbox("openshell"))).toBe(true);
    expect(usesDirectT3Link(sandbox("docker"))).toBe(false);
    expect(usesDirectT3Link(sandbox("modal"))).toBe(false);
    expect(usesDirectT3Link(sandbox())).toBe(false);
  });

  it("shows the T3 Connect toggle on every backend except OpenShell, including legacy records", () => {
    expect(supportsT3ConnectToggle(sandbox("docker"))).toBe(true);
    expect(supportsT3ConnectToggle(sandbox("modal"))).toBe(true);
    expect(supportsT3ConnectToggle(sandbox())).toBe(true);
    expect(supportsT3ConnectToggle(sandbox("openshell"))).toBe(false);
  });
});
