import { createElement } from "react";
import { describe, expect, it, vi } from "vitest";
import type { HostConfigItem } from "@dashboard/types";

const nav = vi.hoisted(() => ({ search: "section=factory-test-user" }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useSearchParams: () => new URLSearchParams(nav.search),
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

import SettingsPage from "@/app/settings/page";
import { submittedSecret } from "@/components/settings/connection-fields";
import {
  factoryTestUserEmailNote,
  factoryTestUserStatus,
  isLocalTestEmail,
} from "@/components/settings/factory-test-user-model";
import { createDashboard } from "@/lib/dashboard";
import type { HostConfigState } from "@/lib/dashboard/host-config";
import { renderWithDashboard } from "./support/render";

const NOTE = "Not a .test address. Saving is still allowed";

const setting = (key: string, label: string, patch: Partial<HostConfigItem> = {}): HostConfigItem => ({
  key,
  label,
  type: "text",
  secret: false,
  exportable: true,
  section: "workspace",
  configured: false,
  source: null,
  updated_at: null,
  value: null,
  ...patch,
});

/** The view the backend sends: a secret carries no value and no hint while it is hint-less (ADR 0234). */
function hostState({
  enabled = false,
  email = null,
  passwordSaved = false,
}: {
  enabled?: boolean;
  email?: string | null;
  passwordSaved?: boolean;
}): Partial<HostConfigState> {
  return {
    status: "ready",
    settings: [
      setting("factory_test_user_enabled", "Factory Test User enabled", {
        type: "boolean",
        configured: true,
        source: "default",
        value: enabled ? "true" : "false",
      }),
      setting("factory_test_user_email", "Factory Test User email", {
        type: "email",
        configured: email !== null,
        source: email === null ? null : "saved",
        value: email,
        updated_at: email === null ? null : "2026-12-22T10:00:00Z",
      }),
      setting("factory_test_user_name", "Factory Test User name"),
    ],
    credentials: [
      {
        key: "factory_test_user_password",
        label: "Factory Test User password",
        type: "text",
        secret: true,
        exportable: false,
        section: "workspace",
        configured: passwordSaved,
        source: passwordSaved ? "saved" : null,
        updated_at: passwordSaved ? "2026-12-22T10:00:00Z" : null,
      },
    ],
  };
}

function render(hostConfig: Partial<HostConfigState>) {
  nav.search = "section=factory-test-user";
  return renderWithDashboard(createElement(SettingsPage), createDashboard({ initial: { hostConfig } }));
}

/** The markup from the password label onward: the password is the section's last control. */
const passwordBlock = (html: string) => html.slice(html.indexOf('for="settings-factory-test-user-password"'));

describe("Factory Test User section (ADR 0234)", () => {
  it("shows the switch off, with the email, name and password controls, under the Workspace group", () => {
    const html = render(hostState({}));
    expect(html).toContain('id="settings-factory-test-user"');
    expect(html).toMatch(/id="settings-factory-test-user-enabled"[^>]*aria-checked="false"/);
    expect(html).toContain("Off. run-project does not sign in as this user.");
    expect(html).toMatch(/<input[^>]*id="settings-factory-test-user-email"/);
    expect(html).toMatch(/<input[^>]*id="settings-factory-test-user-name"/);
    expect(html).toMatch(/<input[^>]*id="settings-factory-test-user-password"/);
    expect(html).toContain("Workspace</span>");
  });

  it("reads the switch and says what run-project still needs before an enabled identity can sign in", () => {
    const missingPassword = render(hostState({ enabled: true, email: "tester@example.test" }));
    expect(missingPassword).toMatch(/id="settings-factory-test-user-enabled"[^>]*aria-checked="true"/);
    expect(missingPassword).toContain("On, but run-project cannot sign in until you save a password.");

    const missingBoth = render(hostState({ enabled: true }));
    expect(missingBoth).toContain("until you save an email and a password.");

    const ready = render(hostState({ enabled: true, email: "tester@example.test", passwordSaved: true }));
    expect(ready).toContain("On. run-project signs in as this user on local sandboxes.");
  });

  it("never shows a hint for a saved password, and its input never carries a value", () => {
    const html = render(hostState({ passwordSaved: true }));
    const block = passwordBlock(html);
    expect(block).toContain('data-secret-state="saved"');
    expect(block).toContain("Saved");
    expect(block).not.toContain("Saved · Saved");
    expect(block).not.toContain("…");
    const input = html.match(/<input[^>]*id="settings-factory-test-user-password"[^>]*>/)?.[0] ?? "";
    expect(input).toMatch(/type="password"/);
    // An empty controlled input renders value="": the stored password is never sent to the page.
    expect(input).toMatch(/value=""/);
    expect(html).toContain('id="settings-factory-test-user-password-remove"');
  });

  it("says a password is not saved when none is stored", () => {
    const block = passwordBlock(render(hostState({})));
    expect(block).toContain('data-secret-state="missing"');
    expect(block).toContain("Not saved.");
  });

  it("warns about a non-.test email as the value is shown, and shows no warning for a .test email", () => {
    const warned = render(hostState({ email: "tester@example.com" }));
    expect(warned).toContain(NOTE);
    expect(warned).toContain('role="status"');

    const clean = render(hostState({ email: "tester@example.test" }));
    expect(clean).not.toContain(NOTE);
  });

  it("offers a retry, and no controls, when the Factory Backend cannot supply the section", () => {
    const html = render({ status: "unavailable", settings: [], credentials: [] });
    expect(html).toContain("could not be loaded from the Factory Backend");
    expect(html).toContain("Try again");
    expect(html).not.toContain('id="settings-factory-test-user-enabled"');
  });
});

describe("Factory Test User rules", () => {
  it("recognises a .test address, whatever its case, and refuses the other domains", () => {
    expect(isLocalTestEmail("tester@example.test")).toBe(true);
    expect(isLocalTestEmail(" Tester@Example.TEST ")).toBe(true);
    expect(isLocalTestEmail("tester@example.com")).toBe(false);
    expect(isLocalTestEmail("tester@test")).toBe(false);
    expect(isLocalTestEmail("tester@example.test.com")).toBe(false);
  });

  it("notes a non-.test address without blocking it, and stays silent for a .test or an unfinished address", () => {
    expect(factoryTestUserEmailNote("tester@example.com")).toContain(NOTE);
    expect(factoryTestUserEmailNote("tester@example.test")).toBeNull();
    expect(factoryTestUserEmailNote("")).toBeNull();
    expect(factoryTestUserEmailNote("tester")).toBeNull();
  });

  it("states the switch and what is still missing", () => {
    expect(factoryTestUserStatus(false, true, true)).toBe("Off. run-project does not sign in as this user.");
    expect(factoryTestUserStatus(true, false, false)).toBe(
      "On, but run-project cannot sign in until you save an email and a password.",
    );
    expect(factoryTestUserStatus(true, true, false)).toBe(
      "On, but run-project cannot sign in until you save a password.",
    );
    expect(factoryTestUserStatus(true, true, true)).toBe("On. run-project signs in as this user on local sandboxes.");
  });

  it("sends a password exactly as typed, and trims every other secret", () => {
    expect(submittedSecret("  spaced pass  ", true)).toBe("  spaced pass  ");
    expect(submittedSecret("  token  ", false)).toBe("token");
  });
});
