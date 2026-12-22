"use client";

import { useState } from "react";
import { useHostConfig } from "@/hooks/use-dashboard";
import { SecretField, SettingField, quietButton } from "./connection-fields";
import { factoryTestUserEmailNote, factoryTestUserStatus } from "./factory-test-user-model";
import { SettingsSection } from "./section-nav";
import { settingsSectionMeta } from "./sections";

export const FACTORY_TEST_USER_SECTION_ID = "settings-factory-test-user";

/** The on/off switch. It saves at once, as the Quota Refresher switches do. */
function EnabledSwitch() {
  const hostConfig = useHostConfig();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const enabled = hostConfig.item("factory_test_user_enabled")?.value === "true";
  const emailSaved = hostConfig.item("factory_test_user_email")?.configured ?? false;
  const passwordSaved = hostConfig.item("factory_test_user_password")?.configured ?? false;

  async function toggle() {
    setBusy(true);
    setError("");
    const outcome = await hostConfig.save("factory_test_user_enabled", enabled ? "false" : "true");
    if (!outcome.ok) setError(outcome.error);
    setBusy(false);
  }

  return (
    <div className="space-y-2">
      <button
        id="settings-factory-test-user-enabled"
        type="button"
        role="switch"
        aria-label="Factory Test User enabled"
        aria-checked={enabled}
        disabled={busy}
        onClick={() => void toggle()}
        className="inline-flex min-h-[44px] w-full items-center gap-3 rounded-lg border border-hairline bg-surface-card px-3 py-2 text-sm font-medium text-ink transition-colors hover:bg-canvas disabled:opacity-50"
      >
        <span
          aria-hidden="true"
          className={`relative inline-flex h-6 w-10 shrink-0 items-center rounded-full transition-colors ${enabled ? "bg-primary" : "bg-muted-soft"}`}
        >
          <span className={`h-4 w-4 rounded-full bg-white shadow-sm transition-transform ${enabled ? "translate-x-5" : "translate-x-1"}`} />
        </span>
        <span>Enabled</span>
        <span className="ml-auto text-xs text-muted">{busy ? "Saving…" : enabled ? "On" : "Off"}</span>
      </button>
      <p className="text-xs text-muted">{factoryTestUserStatus(enabled, emailSaved, passwordSaved)}</p>
      {error && (
        <p role="alert" className="text-xs text-error break-words">
          {error}
        </p>
      )}
    </div>
  );
}

/** Factory Settings → Workspace → Factory Test User (ADR 0234): the global identity run-project signs in with. */
export function FactoryTestUserSection() {
  const { status, load } = useHostConfig();
  const meta = settingsSectionMeta("factory-test-user");
  return (
    <SettingsSection id={FACTORY_TEST_USER_SECTION_ID} title={meta.label} groupLabel="Workspace" description={meta.description}>
      <div className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-5">
        {status === "idle" && <p className="text-sm text-muted">Loading the Factory Test User…</p>}
        {status === "unavailable" && (
          <div role="alert" className="space-y-2 text-xs sm:text-sm text-error">
            <p>The Factory Test User could not be loaded from the Factory Backend.</p>
            <button type="button" className={quietButton} onClick={() => void load()}>
              Try again
            </button>
          </div>
        )}
        {status === "ready" && (
          <>
            <EnabledSwitch />
            <SettingField
              itemKey="factory_test_user_email"
              label="Email"
              help="The address the Factory Test User signs in with. Any address is accepted; a non-.test address shows a warning."
              placeholder="tester@example.test"
              note={factoryTestUserEmailNote}
            />
            <SettingField
              itemKey="factory_test_user_name"
              label="Name"
              help="The name shown for the Factory Test User. Optional."
              placeholder="Factory Tester"
            />
            <SecretField
              itemKey="factory_test_user_password"
              label="Password"
              help="Write-only. 8 to 128 characters, with spaces kept. run-project reads it each time it starts. A saved password is never shown again."
              placeholder="8 to 128 characters"
              verbatim
            />
          </>
        )}
      </div>
    </SettingsSection>
  );
}
