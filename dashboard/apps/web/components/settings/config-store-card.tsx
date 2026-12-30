"use client";

import { ConnectionCard, SecretField } from "./connection-fields";

/** Configuration store (ADR 0130, decision 3): the age key that opens the Central Config Store's encrypted files. */
export function ConfigStoreCard() {
  return (
    <ConnectionCard
      id="settings-config-store"
      title="Configuration store"
      description="The age secret key that decrypts the encrypted environment files in your Central Config Store, delivered to new Admin Sandboxes and used for Hosted Apps. It is checked for shape and checksum only and is never shown again."
    >
      <SecretField
        itemKey="age_private_key"
        label="Decryption key"
        help="One line that starts with AGE-SECRET-KEY-1, from the key file you created with age-keygen."
        placeholder="AGE-SECRET-KEY-1…"
        publicKeyLabel="Configuration-store public key"
      />
    </ConnectionCard>
  );
}
