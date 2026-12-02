"use client";

import { useRef, useState, type FormEvent } from "react";
import type { CredentialsTransferResult } from "@dashboard/types";
import { useSettingsOperation, useSettingsVisit } from "./settings-visit";
import { useConfirm, useDashboardModules } from "@/hooks/use-dashboard";
import { downloadCredentials, exportCredentials, importCredentials } from "@/lib/dashboard/credentials-transfer";

const field = "block w-full rounded-lg border border-hairline bg-canvas px-3 py-2 text-ink";
const button = "rounded-lg bg-primary px-4 py-2 text-on-primary font-semibold disabled:opacity-50";

export function CredentialsTransferCard() {
  const operation = useSettingsOperation();
  const visit = useSettingsVisit();
  const modules = useDashboardModules();
  const confirm = useConfirm();
  const [mode, setMode] = useState<"export" | "import">("export");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [result, setResult] = useState<CredentialsTransferResult | null>(null);
  const form = useRef<HTMLFormElement>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const data = new FormData(event.currentTarget);
    const password = String(data.get("password") ?? "");
    const passphrase = String(data.get("passphrase") ?? "");
    if (mode === "export" && passphrase !== data.get("confirm")) {
      setError("The passphrases do not match.");
      return;
    }
    if (mode === "import") {
      const keys = visit?.keys().filter((key) => key.startsWith("host_credentials.") || key.startsWith("modal_")) ?? [];
      if (
        visit?.dirty(keys) &&
        !(await confirm({
          title: "Import over unsaved Connection edits?",
          message:
            "The encrypted file cannot be previewed. Successfully imported Connections will discard their unsaved edits; skipped and failed items keep their drafts.",
          confirmLabel: "Import credentials",
        }))
      )
        return;
    }
    setBusy(true);
    setError("");
    setMessage("");
    setResult(null);
    try {
      if (mode === "export") {
        downloadCredentials(await exportCredentials(password, passphrase));
        setMessage("Credentials Transfer downloaded. Keep the file private and send its passphrase separately.");
      } else {
        const file = data.get("file");
        if (!(file instanceof File) || !file.size) throw new Error("Choose a Credentials Transfer file.");
        if (file.size > 900_000) throw new Error("The file is too large to be a Credentials Transfer.");
        const imported = await importCredentials(password, passphrase, await file.text());
        setResult(imported);
        const items = imported.items.filter((item) => ["added", "replaced", "unchanged"].includes(item.outcome));
        const keys = items.flatMap((item) => {
          if (item.kind === "Modal Profile") return [`modal_profiles.${item.label}`, `modal_new.${item.label}`];
          const key = modules.hostConfig
            .snapshot()
            .credentials.find((credential) => credential.label === item.label)?.key;
          return item.kind === "Connection" && key ? [`host_credentials.${key}`] : [];
        });
        const hostLoaded = await modules.hostConfig.load();
        await modules.connections.load();
        const modalLoaded = modules.connections.snapshot().status === "ready";
        await modules.modalProfile.load();
        await visit?.clear(keys.filter((key) => (key.startsWith("host_credentials.") ? hostLoaded : modalLoaded)));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Credentials Transfer failed. Try again.");
    } finally {
      form.current?.reset(); // Clear both passwords and the selected file after every request.
      setBusy(false);
    }
  }

  return (
    <div
      id="settings-credentials-transfer"
      className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-3 text-sm"
    >
      <h4 className="text-base font-semibold text-ink">Credentials Transfer</h4>
      <p className="text-muted">
        Move Connections, Antigravity Sign-ins and the OpenCode Sign-in in a passphrase-encrypted file. Codex and Claude
        Sign-ins stay in Modal Volumes; the same Modal Profile can access them.
      </p>
      <p className="text-muted">
        Antigravity Sign-ins are moved, not copied. After a successful import, remove them from Providers on the source
        Factory to avoid conflicting refresh tokens.
      </p>
      <div className="flex gap-3" aria-label="Credentials Transfer action">
        {(["export", "import"] as const).map((action) => (
          <button
            key={action}
            type="button"
            disabled={busy}
            aria-pressed={mode === action}
            className="underline text-ink"
            onClick={() => {
              setMode(action);
              setError("");
              setMessage("");
              setResult(null);
              form.current?.reset();
            }}
          >
            {action === "export" ? "Export credentials" : "Import credentials"}
          </button>
        ))}
      </div>
      <form
        key={mode}
        ref={form}
        onSubmit={(event) => {
          event.preventDefault();
          void operation(() => submit(event));
        }}
        className="space-y-3"
      >
        <fieldset disabled={busy} className="space-y-3">
          <label className="block text-ink">
            Re-enter dashboard password
            <input name="password" type="password" required autoComplete="off" className={field} />
          </label>
          <label className="block text-ink">
            {mode === "export" ? "Choose a passphrase (at least 12 characters)" : "File passphrase"}
            <input
              name="passphrase"
              type="password"
              required
              minLength={mode === "export" ? 12 : 1}
              maxLength={1024}
              autoComplete="off"
              className={field}
            />
          </label>
          {mode === "export" ? (
            <label className="block text-ink">
              Repeat passphrase
              <input name="confirm" type="password" required autoComplete="off" className={field} />
            </label>
          ) : (
            <label className="block text-ink">
              Credentials Transfer file
              <input name="file" type="file" accept=".age,text/plain" required className={field} />
            </label>
          )}
          <button type="submit" className={button}>
            {busy ? "Working…" : mode === "export" ? "Download encrypted credentials" : "Import and verify credentials"}
          </button>
        </fieldset>
      </form>
      {error && (
        <p role="alert" className="text-error">
          {error}
        </p>
      )}
      {message && (
        <p role="status" className="text-ink">
          {message}
        </p>
      )}
      {result && (
        <div className="space-y-3" role="status">
          <ul className="space-y-2">
            {result.items.map((item) => (
              <li key={item.id} className="text-ink break-words">
                <strong>
                  {item.kind}: {item.label}
                </strong>{" "}
                — {item.outcome}
                {item.detail ? `. ${item.detail}` : ""}
              </li>
            ))}
          </ul>
          {result.warnings.map((warning) => (
            <p key={warning} className="text-ink">
              {warning}
            </p>
          ))}
          <button type="button" className={button} onClick={() => window.location.reload()}>
            Reload Factory to use imported credentials
          </button>
        </div>
      )}
    </div>
  );
}
