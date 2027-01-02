"use client";

import { useState, type ReactNode } from "react";
import type { ModalLoginAttempt, StoredModalProfile } from "@dashboard/types";
import { Loader2 } from "lucide-react";
import { useConnections } from "@/hooks/use-dashboard";
import { formatDate } from "@/lib/format";

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";
const quiet = `${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`;
const primary = `${button} bg-primary hover:bg-primary-active text-on-primary`;
const ACTIVE_LOGIN = new Set(["starting", "waiting", "saving"]);

/** Open modal.com in a new tab. The waiting banner always repeats the link, so a blocked popup is recoverable. */
function openSignIn(url: string) {
  try {
    window.open(url, "_blank", "noopener,noreferrer");
  } catch {
    // The banner's link is the fallback.
  }
}

/** The token ID and secret inputs. Values live only in this form and are cleared once saved. */
function TokenFields({
  idPrefix,
  tokenId,
  tokenSecret,
  onChange,
}: {
  idPrefix: string;
  tokenId: string;
  tokenSecret: string;
  onChange: (patch: { tokenId?: string; tokenSecret?: string }) => void;
}) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
      <div className="space-y-1">
        <label htmlFor={`${idPrefix}-token-id`} className="block text-xs font-semibold text-ink">
          Token ID
        </label>
        <input
          id={`${idPrefix}-token-id`}
          className={`${field} font-mono`}
          value={tokenId}
          placeholder="ak-…"
          spellCheck={false}
          autoComplete="off"
          onChange={(e) => onChange({ tokenId: e.target.value })}
        />
      </div>
      <div className="space-y-1">
        <label htmlFor={`${idPrefix}-token-secret`} className="block text-xs font-semibold text-ink">
          Token secret
        </label>
        <input
          id={`${idPrefix}-token-secret`}
          type="password"
          className={`${field} font-mono`}
          value={tokenSecret}
          placeholder="as-…"
          spellCheck={false}
          autoComplete="new-password"
          onChange={(e) => onChange({ tokenSecret: e.target.value })}
        />
      </div>
    </div>
  );
}

/** The one live sign-in attempt: the modal.com link, its fixed status, and Cancel or Dismiss. */
function LoginBanner({
  login,
  busy,
  onCancel,
  onDismiss,
}: {
  login: ModalLoginAttempt;
  busy: boolean;
  onCancel: (id: string) => Promise<void>;
  onDismiss: () => void;
}) {
  const active = ACTIVE_LOGIN.has(login.status);
  const action = login.mode === "replace" ? "Reconnect" : "Connect";
  const status = login.status === "saving" ? "Saving the verified token…" : "Waiting for you to finish signing in at modal.com.";
  return (
    <div data-modal-login={login.status} className="rounded-xl border border-hairline bg-canvas p-3 sm:p-4 space-y-2">
      <p className="text-sm text-ink">
        {active ? `${action} “${login.name}” · ${status}` : login.error ?? `${action} “${login.name}” did not complete.`}
      </p>
      {active && login.user_code && (
        <div className="space-y-1">
          <p className="text-xs text-muted">Enter this code on modal.com:</p>
          <code id="modal-login-code" className="inline-block rounded-lg border border-hairline bg-surface-card px-3 py-2 font-mono text-base font-semibold tracking-widest text-ink select-all">{login.user_code}</code>
        </div>
      )}
      {active && login.url && (
        <a
          id="modal-login-url"
          href={login.url}
          target="_blank"
          rel="noreferrer"
          className="text-sm font-semibold text-primary hover:underline break-all"
        >
          Open modal.com to sign in
        </a>
      )}
      <div className="flex flex-wrap gap-2">
        {active && (
          <button type="button" id="modal-login-cancel" className={quiet} disabled={busy} onClick={() => void onCancel(login.id)}>
            {busy ? "Cancelling…" : "Cancel sign-in"}
          </button>
        )}
        {!active && (
          <button type="button" id="modal-login-dismiss" className={quiet} onClick={onDismiss}>
            Dismiss
          </button>
        )}
      </div>
    </div>
  );
}

function ProfileRow({
  profile,
  loginActive,
  loginBanner,
}: {
  profile: StoredModalProfile;
  loginActive: boolean;
  loginBanner: ReactNode;
}) {
  const connections = useConnections();
  const [busy, setBusy] = useState<"default" | "remove" | "token" | "reconnect" | null>(null);
  const [credentials, setCredentials] = useState({ tokenId: "", tokenSecret: "" });
  const [error, setError] = useState("");
  const id = `modal-profile-${profile.name}`;

  async function run(action: "default" | "remove" | "token") {
    setBusy(action);
    setError("");
    const outcome =
      action === "default"
        ? await connections.setDefault(profile.name)
        : action === "remove"
          ? await connections.remove(profile.name)
          : await connections.replaceToken(profile.name, credentials);
    if (outcome.ok && action === "token") {
      setCredentials({ tokenId: "", tokenSecret: "" });
    } else if (!outcome.ok && outcome.error !== "Cancelled.") {
      setError(outcome.error);
    }
    setBusy(null);
  }

  async function reconnect() {
    setBusy("reconnect");
    setError("");
    const outcome = await connections.startLogin(profile.name, "", "replace");
    if (outcome.ok) {
      if (outcome.attempt.url) openSignIn(outcome.attempt.url);
    } else {
      setError(outcome.error);
    }
    setBusy(null);
  }

  return (
    <li className="py-3 first:pt-0 last:pb-0 space-y-2" data-modal-profile={profile.name}>
      <div className="flex flex-col sm:flex-row sm:items-baseline gap-1 sm:gap-3">
        <p className="text-sm font-semibold text-ink font-mono break-all">{profile.name}</p>
        {profile.default && (
          <span className="self-start px-2 py-0.5 rounded-full border border-primary/40 bg-primary/10 text-[11px] text-ink">
            Default
          </span>
        )}
        <span className="text-xs text-muted sm:ml-auto">
          {profile.source === "imported" ? "Imported from the environment" : "Saved"} · {formatDate(profile.updated_at)}
        </span>
      </div>
      <p className="text-xs text-muted break-words">
        Environment <span className="text-ink">{profile.environment}</span> · Token ID{" "}
        <span className="font-mono text-ink">{profile.token_id_hint}</span> · Secret{" "}
        <span className="font-mono text-ink">{profile.token_secret_hint}</span>
      </p>
      <div className="flex flex-col sm:flex-row sm:items-start gap-2">
        {!profile.default && (
          <button
            type="button"
            id={`${id}-default`}
            className={quiet}
            disabled={busy !== null || loginActive}
            onClick={() => void run("default")}
          >
            {busy === "default" ? "Setting…" : "Set as default"}
          </button>
        )}
        <button
          type="button"
          id={`${id}-reconnect`}
          className={primary}
          disabled={busy !== null || loginActive}
          onClick={() => void reconnect()}
        >
          {busy === "reconnect" && <Loader2 className="w-4 h-4 animate-spin" />}
          {busy === "reconnect" ? "Opening modal.com…" : "Reconnect"}
        </button>
        <details className="min-w-0">
          <summary id={`${id}-replace`} className={`${quiet} cursor-pointer list-none`}>
            Advanced: replace token
          </summary>
          <div className="space-y-2 pt-2">
            <TokenFields
              idPrefix={id}
              {...credentials}
              onChange={(patch) => setCredentials((current) => ({ ...current, ...patch }))}
            />
            <button
              type="button"
              id={`${id}-replace-save`}
              className={primary}
              disabled={busy !== null || loginActive || !credentials.tokenId.trim() || !credentials.tokenSecret.trim()}
              onClick={() => void run("token")}
            >
              {busy === "token" && <Loader2 className="w-4 h-4 animate-spin" />}
              {busy === "token" ? "Verifying with Modal…" : "Verify and replace"}
            </button>
          </div>
        </details>
        <button
          type="button"
          id={`${id}-remove`}
          className={`${quiet} sm:ml-auto`}
          disabled={busy !== null || loginActive}
          onClick={() => void run("remove")}
        >
          {busy === "remove" ? "Removing…" : "Remove"}
        </button>
      </div>
      {loginBanner}
      {error && (
        <p role="alert" className="text-xs text-error break-words">
          {error}
        </p>
      )}
    </li>
  );
}

function AddProfileForm({ loginActive, loginBanner }: { loginActive: boolean; loginBanner: ReactNode }) {
  const connections = useConnections();
  const [name, setName] = useState("");
  const [environment, setEnvironment] = useState("");
  const [credentials, setCredentials] = useState({ tokenId: "", tokenSecret: "" });
  const [busy, setBusy] = useState<"connect" | "token" | null>(null);
  const [error, setError] = useState("");
  const ready = !!name.trim() && !!credentials.tokenId.trim() && !!credentials.tokenSecret.trim();

  async function connect() {
    setBusy("connect");
    setError("");
    const outcome = await connections.startLogin(name, environment, "add");
    if (outcome.ok) {
      setName("");
      setEnvironment("");
      if (outcome.attempt.url) openSignIn(outcome.attempt.url);
    } else {
      setError(outcome.error);
    }
    setBusy(null);
  }

  async function add() {
    setBusy("token");
    setError("");
    const outcome = await connections.add(name, credentials, environment);
    if (outcome.ok) {
      setName("");
      setEnvironment("");
      setCredentials({ tokenId: "", tokenSecret: "" });
    } else {
      setError(outcome.error);
    }
    setBusy(null);
  }

  return (
    <div className="space-y-2 pt-4 border-t border-hairline">
      <h5 className="text-sm font-semibold text-ink">Connect a Modal Profile</h5>
      <p className="text-xs text-muted">
        Sign in at modal.com to create a token for a workspace. Factory verifies it first, at no cost, and nothing is
        saved if Modal refuses it. The name cannot be changed later.
      </p>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <div className="space-y-1">
          <label htmlFor="modal-profile-new-name" className="block text-xs font-semibold text-ink">
            Name
          </label>
          <input
            id="modal-profile-new-name"
            className={field}
            value={name}
            placeholder="work"
            spellCheck={false}
            autoComplete="off"
            onChange={(e) => setName(e.target.value)}
          />
        </div>
        <div className="space-y-1">
          <label htmlFor="modal-profile-new-environment" className="block text-xs font-semibold text-ink">
            Environment (optional)
          </label>
          <input
            id="modal-profile-new-environment"
            className={field}
            value={environment}
            placeholder="main"
            spellCheck={false}
            autoComplete="off"
            onChange={(e) => setEnvironment(e.target.value)}
          />
        </div>
      </div>
      <button
        type="button"
        id="modal-profile-connect"
        className={primary}
        disabled={busy !== null || loginActive || !name.trim()}
        onClick={() => void connect()}
      >
        {busy === "connect" && <Loader2 className="w-4 h-4 animate-spin" />}
        {busy === "connect" ? "Opening modal.com…" : "Connect Modal"}
      </button>
      {loginBanner}
      <details className="pt-1">
        <summary className="text-xs font-semibold text-muted cursor-pointer">Advanced: paste a token instead</summary>
        <div className="space-y-2 pt-2">
          <TokenFields
            idPrefix="modal-profile-new"
            {...credentials}
            onChange={(patch) => setCredentials((current) => ({ ...current, ...patch }))}
          />
          <button
            type="button"
            id="modal-profile-new-save"
            className={primary}
            disabled={busy !== null || loginActive || !ready}
            onClick={() => void add()}
          >
            {busy === "token" && <Loader2 className="w-4 h-4 animate-spin" />}
            {busy === "token" ? "Verifying with Modal…" : "Verify and add"}
          </button>
        </div>
      </details>
      {error && (
        <p role="alert" className="text-xs text-error break-words">
          {error}
        </p>
      )}
    </div>
  );
}

/** The Modal Profiles of the Modal section: connect with modal.com or paste a token, set default, and remove (ADR 0130, decision 15; ADR 0173). */
export function ModalProfilesCard() {
  const { profiles, status, login, load, cancelLogin, dismissLogin } = useConnections();
  const [cancelling, setCancelling] = useState(false);
  const loginActive = login !== null && ACTIVE_LOGIN.has(login.status);

  async function cancel() {
    if (!login) return;
    setCancelling(true);
    await cancelLogin(login.id);
    setCancelling(false);
  }

  const banner = login ? (
    <LoginBanner login={login} busy={cancelling} onCancel={cancel} onDismiss={dismissLogin} />
  ) : null;
  const matchingReplaceLogin =
    status === "ready" && login !== null && login.mode === "replace" && profiles.some((p) => p.name === login.name)
      ? login
      : null;
  const addFormLogin = status === "ready" && login !== null && login.mode === "add" ? login : null;
  const fallbackBanner = matchingReplaceLogin === null && addFormLogin === null ? banner : null;

  return (
    <section
      id="settings-modal-profiles"
      className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 scroll-mt-4"
    >
      <div>
        <h4 className="text-base font-semibold text-ink">Modal Profiles</h4>
        <p className="text-xs sm:text-sm text-muted">
          The Modal workspaces sandboxes run in. Connect with modal.com, or paste a token under Advanced. One profile is
          the default. Tokens are never shown again after saving.
        </p>
      </div>
      {fallbackBanner}
      {status === "idle" && <p className="text-sm text-muted">Loading Modal Profiles…</p>}
      {status === "unavailable" && (
        <div role="alert" className="space-y-2 text-xs sm:text-sm text-error">
          <p>Modal Profiles could not be loaded from the Factory Backend.</p>
          <button type="button" className={quiet} onClick={() => void load()}>
            Try again
          </button>
        </div>
      )}
      {status === "ready" && (
        <>
          {profiles.length === 0 ? (
            <p className="text-sm text-muted">No Modal Profile yet. Connect one below to launch sandboxes.</p>
          ) : (
            <ul className="divide-y divide-hairline" aria-label="Modal Profiles">
              {profiles.map((profile) => (
                <ProfileRow
                  key={profile.name}
                  profile={profile}
                  loginActive={loginActive}
                  loginBanner={matchingReplaceLogin?.name === profile.name ? banner : null}
                />
              ))}
            </ul>
          )}
          <AddProfileForm loginActive={loginActive} loginBanner={addFormLogin !== null ? banner : null} />
        </>
      )}
    </section>
  );
}
