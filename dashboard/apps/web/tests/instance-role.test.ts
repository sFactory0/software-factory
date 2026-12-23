import { isValidElement, type ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import RootLayout from "@/app/layout";
import { InstanceRoleProvider } from "@/components/instance-role";
import { resolveInstanceRole } from "@/lib/instance-role";

afterEach(() => vi.unstubAllEnvs());

/** The role the root layout hands to its InstanceRoleProvider, found in the returned element tree. */
function providedRole(node: ReactNode): string | undefined {
  if (Array.isArray(node)) {
    for (const child of node) {
      const found = providedRole(child);
      if (found) return found;
    }
    return undefined;
  }
  if (!isValidElement<{ children?: ReactNode; role?: string }>(node)) return undefined;
  if (node.type === InstanceRoleProvider) return node.props.role;
  return providedRole(node.props.children);
}

describe("resolveInstanceRole", () => {
  it.each([
    ["live", "live"],
    ["  LIVE ", "live"],
    ["staging", "staging"],
  ])("resolves FACTORY_INSTANCE_ROLE %j to %s", (raw, expected) => {
    expect(resolveInstanceRole({ FACTORY_INSTANCE_ROLE: raw } as unknown as NodeJS.ProcessEnv)).toBe(expected);
  });

  it.each(["", "   ", "prod", "stagingg"])("resolves an unrecognized value %j to null, never live", (raw) => {
    expect(resolveInstanceRole({ FACTORY_INSTANCE_ROLE: raw } as unknown as NodeJS.ProcessEnv)).toBeNull();
  });

  it("resolves an absent variable to null", () => {
    expect(resolveInstanceRole({} as unknown as NodeJS.ProcessEnv)).toBeNull();
  });
});

describe("root layout instance role", () => {
  it("refuses to render when FACTORY_INSTANCE_ROLE is unset", () => {
    vi.stubEnv("FACTORY_INSTANCE_ROLE", "");

    expect(() => RootLayout({ children: null })).toThrow(/FACTORY_INSTANCE_ROLE must be set to live or staging/);
  });

  it("hands the explicitly declared role to the instance role provider", () => {
    vi.stubEnv("FACTORY_INSTANCE_ROLE", "staging");

    expect(providedRole(RootLayout({ children: null }))).toBe("staging");
  });
});
