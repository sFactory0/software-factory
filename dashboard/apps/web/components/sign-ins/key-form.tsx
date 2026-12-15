"use client";

import { useState, type FormEvent } from "react";
import { OPENCODE_CONSOLE_URL } from "@/lib/provider-links";
import type { SignIn } from "@/lib/sign-ins/types";
import { primaryButton, textField } from "./disclosures";

/**
 * The key Sign-in of a Provider that takes a pasted key (OpenCode Go). The backend verifies the key before it saves it
 * and returns only the key's last characters, so the saved key is never shown again.
 */
export function KeyForm({
  sign,
  busy,
  onSave,
}: {
  sign: SignIn;
  busy: boolean;
  onSave: (key: string) => Promise<boolean>;
}) {
  const [key, setKey] = useState("");
  const hint = sign.account_hint ?? null;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = key.trim();
    if (!value) return;
    if (await onSave(value)) setKey("");
  }

  return (
    <form onSubmit={submit} className="space-y-2">
      <label htmlFor={`key-${sign.id}`} className="block text-sm">
        OpenCode Go API key
      </label>
      <input
        id={`key-${sign.id}`}
        className={textField}
        type="password"
        value={key}
        maxLength={512}
        autoComplete="off"
        spellCheck={false}
        required
        onChange={(event) => setKey(event.target.value)}
      />
      <div className="flex flex-wrap items-center gap-3">
        <button type="submit" disabled={busy || !key.trim()} className={primaryButton}>
          {hint ? "Replace key" : "Save key"}
        </button>
        {hint && (
          <span className="text-xs text-muted">
            Saved key ends in <code className="font-mono">…{hint}</code>
          </span>
        )}
      </div>
      <p className="text-xs text-muted">The key is verified with OpenCode before it is saved and is never shown again.</p>
      <a href={OPENCODE_CONSOLE_URL} target="_blank" rel="noreferrer" className="inline-block text-xs text-primary-active underline">
        Get an API key from the OpenCode console
      </a>
    </form>
  );
}
