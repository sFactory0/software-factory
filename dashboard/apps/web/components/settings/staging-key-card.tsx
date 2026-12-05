"use client";

import { ConnectionCard, SecretField } from "./connection-fields";

/** Staging Key (ADR 0154): only sandboxes launched for the factory repository receive this age identity. */
export function StagingKeyCard() {
  return (
    <ConnectionCard
      id="settings-staging-key"
      title="Staging key"
      description="The age secret key for staging.env. It is delivered only to new sandboxes launched for the software-factory repository, alongside the configuration-store key."
    >
      <SecretField
        itemKey="staging_age_private_key"
        label="Staging decryption key"
        help="One line that starts with AGE-SECRET-KEY-1, from the separate age key file you created for staging.env."
        placeholder="AGE-SECRET-KEY-1…"
        publicKeyLabel="Staging public key"
      />
    </ConnectionCard>
  );
}
