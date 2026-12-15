"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Check, Copy } from "lucide-react";
import { copyToClipboard, formatDate } from "@/lib/format";
import { attemptExpiresIso } from "@/lib/sign-ins/labels";
import { isActiveLogin, type SignInLoginAttempt } from "@/lib/sign-ins/types";
import { primaryButton, secondaryButton, textField } from "./disclosures";

const OUTCOME: Record<string, string> = {
  success: "saved",
  failed: "failed",
  cancelled: "cancelled",
  expired: "expired",
};

/** What the operator pastes back: Claude's code#state, or Antigravity's code or final browser URL. */
const CODE_LABEL: Record<string, string> = {
  claude: "Authorization code (code#state)",
  antigravity: "Authorization code or final browser URL",
};

/**
 * One login attempt: its progress while it holds the Sign-in, and its outcome afterwards. Codex shows the device code
 * for the operator to enter; Claude and Antigravity take the code the provider's page returns. The attempt's secrets
 * never reach this view, only its public fields.
 */
export function LoginProgress({
  provider,
  title,
  attempt,
  busy,
  onCancel,
  onSendCode,
}: {
  provider: string;
  title: string;
  attempt: SignInLoginAttempt;
  busy: boolean;
  onCancel: () => void;
  onSendCode: (code: string) => Promise<boolean>;
}) {
  // Each line is one string: React's server output separates adjacent text expressions with comments.
  if (!isActiveLogin(attempt)) {
    const outcome = OUTCOME[attempt.status] ?? attempt.status;
    const detail = attempt.status !== "success" && attempt.detail ? ` · ${attempt.detail}` : "";
    return (
      <div className="space-y-1 text-xs text-muted">
        <p role="status">{`Last sign-in: ${outcome}${detail}`}</p>
        {attempt.error && <p role="alert" className="break-words text-error">{attempt.error}</p>}
      </div>
    );
  }

  const saving = attempt.status === "saving";
  const deviceCode = provider === "codex" && attempt.verification_url && attempt.user_code;
  const pasteCode = provider !== "codex" && attempt.status === "pending" && attempt.authorization_url;
  const expires = attemptExpiresIso(attempt);
  const openLabel = `Open ${title} sign-in ↗`;
  const message = saving
    ? `Verifying and saving the ${title} sign-in…`
    : deviceCode
      ? "Enter this code on the provider's page."
      : pasteCode
        ? `Open the ${title} sign-in page, then paste the code it returns.`
        : `Preparing ${title} sign-in…`;

  return (
    <div className="space-y-3 rounded-lg border border-hairline p-3">
      <p role="status" className="text-sm font-medium">{message}</p>
      {expires && <p className="text-xs text-muted">{`Finish by ${formatDate(expires)}.`}</p>}
      {deviceCode && (
        <>
          <a
            href={attempt.verification_url ?? undefined}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex text-sm text-primary-active underline underline-offset-4"
          >
            {openLabel}
          </a>
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-hairline bg-canvas p-3">
            <code className="select-all font-mono text-lg tracking-wider">{attempt.user_code}</code>
            <CopyCodeButton text={attempt.user_code ?? ""} />
          </div>
        </>
      )}
      {pasteCode && (
        <>
          <a
            href={attempt.authorization_url ?? undefined}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex text-sm text-primary-active underline underline-offset-4"
          >
            {openLabel}
          </a>
          <PasteCodeForm
            id={`sign-in-code-${attempt.id}`}
            label={CODE_LABEL[provider] ?? "Authorization code"}
            busy={busy}
            onSend={onSendCode}
          />
        </>
      )}
      {!saving && (
        <button type="button" disabled={busy} onClick={onCancel} className={secondaryButton}>
          Cancel sign-in
        </button>
      )}
    </div>
  );
}

function PasteCodeForm({
  id,
  label,
  busy,
  onSend,
}: {
  id: string;
  label: string;
  busy: boolean;
  onSend: (code: string) => Promise<boolean>;
}) {
  const [code, setCode] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = code.trim();
    if (!value) return;
    if (await onSend(value)) setCode("");
  }

  return (
    <form onSubmit={submit} className="space-y-2">
      <label htmlFor={id} className="block text-sm">
        {label}
      </label>
      <input
        id={id}
        className={textField}
        type="password"
        value={code}
        maxLength={8192}
        autoComplete="off"
        spellCheck={false}
        required
        onChange={(event) => setCode(event.target.value)}
      />
      <button type="submit" disabled={busy || !code.trim()} className={primaryButton}>
        Complete sign-in
      </button>
    </form>
  );
}

function CopyCodeButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1500);
    return () => clearTimeout(timer);
  }, [copied]);

  return (
    <button
      type="button"
      onClick={async () => {
        if (await copyToClipboard(text)) setCopied(true);
      }}
      className="inline-flex items-center gap-1.5 rounded-md border border-hairline bg-surface-soft px-2.5 py-1.5 text-xs font-medium text-ink hover:bg-surface-card"
    >
      {copied ? (
        <>
          <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" />
          <span>Copied</span>
        </>
      ) : (
        <>
          <Copy className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Copy code</span>
        </>
      )}
    </button>
  );
}
