"use client";

import { useState } from "react";
import { callApi, describeError } from "@/lib/client-api";
import type { PendingKey } from "@/lib/types";

/**
 * Generate, show once, confirm, then activate (first key) or rotate (every record re-encrypted).
 * The private key lives only in this component's memory: it is not stored, logged or sent back.
 */
export function KeyPanel({ activeKey }: { activeKey: boolean }) {
  const [pending, setPending] = useState<PendingKey | null>(null);
  const [copied, setCopied] = useState(false);
  const [acknowledged, setAcknowledged] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  async function generate() {
    setMessage(null);
    setAcknowledged(false);
    setCopied(false);
    try {
      setPending(await callApi<PendingKey>("/api/keys/pending", "POST"));
    } catch (error) {
      setMessage(describeError(error));
    }
  }

  async function copy() {
    if (!pending) return;
    await navigator.clipboard.writeText(pending.private_key);
    setCopied(true);
  }

  async function confirm() {
    if (!pending) return;
    setMessage(null);
    try {
      const path = activeKey ? "/api/keys/rotate" : "/api/keys/activate";
      await callApi(path, "POST", { recipient: pending.recipient });
      setPending(null);
      setMessage(activeKey ? "The key was rotated. Every record is now encrypted under the new key." : "The key is active.");
      window.location.reload();
    } catch (error) {
      setMessage(describeError(error));
    }
  }

  return (
    <section aria-label="Age key">
      <p>
        {activeKey
          ? "An age key is active. Rotating it re-encrypts every record. A backup from the last 30 minutes is required."
          : "No age key is active. Generate one, copy it, then activate it."}
      </p>
      {message ? <p role="status" className="notice">{message}</p> : null}
      {pending ? (
        <div className="key">
          <p>
            Copy this key now. It is shown once and is not kept anywhere by this dashboard. Without it, a
            backup taken after activation cannot be restored.
          </p>
          <textarea readOnly value={pending.private_key} rows={2} aria-label="Generated private key" />
          <div className="row">
            <button type="button" onClick={copy}>Copy key</button>
            {copied ? <span className="meta">Copied.</span> : null}
          </div>
          <label className="check">
            <input type="checkbox" checked={acknowledged} onChange={(event) => setAcknowledged(event.target.checked)} />
            I have copied this key to a safe place.
          </label>
          <button type="button" onClick={confirm} disabled={!acknowledged}>
            {activeKey ? "Rotate to this key" : "Activate this key"}
          </button>
        </div>
      ) : (
        <button type="button" onClick={generate}>Generate a new key</button>
      )}
    </section>
  );
}
