"use client";

import { useEffect, useState } from "react";
import type { HostConfigItem } from "@dashboard/types";
import { Loader2 } from "lucide-react";
import { useHostConfig } from "@/hooks/use-dashboard";
import { formatDate } from "@/lib/format";
import { hostSettingElementId } from "./host-defaults-model";

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";
const quietButton = `${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`;

/** One-time private-key reveal. The parent removes this component and its state when closed. */
export function PrivateKeyReveal({
  privateKey,
  onClose,
}: {
  privateKey: string;
  onClose: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  async function copy() {
    setError("");
    try {
      await navigator.clipboard.writeText(privateKey);
      setCopied(true);
    } catch {
      setError("Copy failed. Select the key text and copy it manually.");
    }
  }

  function download() {
    const url = URL.createObjectURL(new Blob([privateKey], { type: "application/octet-stream" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "modal-sandbox";
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="settings-host-ssh-private-key-title"
    >
      <div className="w-full max-w-2xl rounded-2xl border border-hairline bg-surface-card p-4 sm:p-6 shadow-xl space-y-4">
        <div className="space-y-1">
          <h3 id="settings-host-ssh-private-key-title" className="text-base font-semibold text-ink">
            Save this private SSH key now
          </h3>
          <p className="text-xs sm:text-sm text-muted">
            This private key is shown only once and cannot be retrieved again. Save it somewhere safe before closing
            this dialog. Existing sandboxes keep the key they started with; new sandboxes accept the new public key.
          </p>
        </div>
        <textarea
          id="settings-host-ssh-private-key"
          className={`${field} font-mono resize-y min-h-44`}
          value={privateKey}
          readOnly
          spellCheck={false}
          autoComplete="off"
          onFocus={(event) => event.currentTarget.select()}
        />
        {error && (
          <p role="alert" className="text-xs text-error">
            {error}
          </p>
        )}
        <div className="flex flex-col sm:flex-row gap-2">
          <button type="button" id="settings-host-ssh-private-key-copy" className={quietButton} onClick={() => void copy()}>
            {copied ? "Copied" : "Copy private key"}
          </button>
          <button type="button" id="settings-host-ssh-private-key-download" className={quietButton} onClick={download}>
            Download private key
          </button>
          <button
            type="button"
            id="settings-host-ssh-private-key-close"
            className={`${button} sm:ml-auto bg-primary hover:bg-primary-active text-on-primary`}
            onClick={onClose}
          >
            I have saved it
          </button>
        </div>
      </div>
    </div>
  );
}

/** Host Defaults row for the Factory-managed sandbox SSH key: display only, with one Rotate action. */
export function SandboxSshKeyRow({ item }: { item: HostConfigItem }) {
  const hostConfig = useHostConfig();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [revealedKey, setRevealedKey] = useState<string | null>(null);
  const id = hostSettingElementId(item.key);
  const configured = item.configured && Boolean(item.value);

  async function rotate() {
    setBusy(true);
    setError("");
    const outcome = await hostConfig.rotateSshKey();
    if (outcome.ok) setRevealedKey(outcome.privateKey);
    else setError(outcome.error);
    setBusy(false);
  }

  return (
    <li className="space-y-2" data-sandbox-ssh-key={configured ? "managed" : "missing"}>
      <label htmlFor={id} className="block text-sm font-semibold text-ink">
        {item.label}
      </label>
      <p className="text-xs text-muted">
        Generated and stored by the Factory Host. New sandboxes accept this public key; the private key is shown only
        once when you rotate the key.
      </p>
      <textarea
        id={id}
        className={`${field} font-mono resize-y min-h-[4.5rem]`}
        value={item.value ?? ""}
        placeholder="No sandbox SSH key has been generated yet."
        readOnly
        spellCheck={false}
        autoComplete="off"
        rows={3}
      />
      <div className="flex flex-col sm:flex-row sm:items-center gap-2">
        <button
          type="button"
          id={`${id}-rotate`}
          className={`${button} bg-primary hover:bg-primary-active text-on-primary`}
          disabled={busy}
          onClick={() => void rotate()}
        >
          {busy && <Loader2 className="w-4 h-4 animate-spin" />}
          {busy ? "Rotating…" : configured ? "Rotate SSH key" : "Generate SSH key"}
        </button>
        <span className="text-xs text-muted sm:ml-auto">
          {configured ? "Stored in Host Defaults" : "Not generated yet"}
          {item.updated_at ? ` · ${formatDate(item.updated_at)}` : ""}
        </span>
      </div>
      {item.fingerprint && (
        <p className="text-xs text-muted">
          Fingerprint: <span className="font-mono text-ink break-all">{item.fingerprint}</span>
        </p>
      )}
      {error && (
        <p role="alert" className="text-xs text-error break-words">
          {error}
        </p>
      )}
      {revealedKey !== null && <PrivateKeyReveal privateKey={revealedKey} onClose={() => setRevealedKey(null)} />}
    </li>
  );
}
