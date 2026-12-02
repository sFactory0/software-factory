"use client";

import { useSettingsDraft, useSettingsOperation } from "./settings-visit";

import { useState } from "react";
import type { StoredModalProfile } from "@dashboard/types";
import { Loader2 } from "lucide-react";
import { useConnections } from "@/hooks/use-dashboard";
import { formatDate } from "@/lib/format";

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";
const quiet = `${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`;
const primary = `${button} bg-primary hover:bg-primary-active text-on-primary`;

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

function ProfileRow({ profile }: { profile: StoredModalProfile }) {
  const operation = useSettingsOperation();
  const connections = useConnections();
  const [busy, setBusy] = useState<"default" | "remove" | "token" | null>(null);
  const [replacing, setReplacing] = useState(false);
  const [credentials, setCredentials] = useState({ tokenId: "", tokenSecret: "" });
  const [error, setError] = useState("");
  useSettingsDraft(`modal_profiles.${profile.name}`, !!credentials.tokenId || !!credentials.tokenSecret, () => {
    setCredentials({ tokenId: "", tokenSecret: "" });
    setReplacing(false);
  });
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
      setReplacing(false);
    } else if (!outcome.ok && outcome.error !== "Cancelled.") {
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
      <div className="flex flex-col sm:flex-row gap-2">
        {!profile.default && (
          <button
            type="button"
            id={`${id}-default`}
            className={quiet}
            disabled={busy !== null}
            onClick={() => void operation(() => run("default"))}
          >
            {busy === "default" ? "Setting…" : "Set as default"}
          </button>
        )}
        <button
          type="button"
          id={`${id}-replace`}
          className={quiet}
          disabled={busy !== null}
          onClick={() => setReplacing((open) => !open)}
        >
          {replacing ? "Cancel replace" : "Replace token"}
        </button>
        <button
          type="button"
          id={`${id}-remove`}
          className={quiet}
          disabled={busy !== null}
          onClick={() => void operation(() => run("remove"))}
        >
          {busy === "remove" ? "Removing…" : "Remove"}
        </button>
      </div>
      {replacing && (
        <div className="space-y-2">
          <TokenFields
            idPrefix={id}
            {...credentials}
            onChange={(patch) => setCredentials((c) => ({ ...c, ...patch }))}
          />
          <button
            type="button"
            id={`${id}-replace-save`}
            className={primary}
            disabled={busy !== null || !credentials.tokenId.trim() || !credentials.tokenSecret.trim()}
            onClick={() => void operation(() => run("token"))}
          >
            {busy === "token" && <Loader2 className="w-4 h-4 animate-spin" />}
            {busy === "token" ? "Verifying with Modal…" : "Verify and replace"}
          </button>
        </div>
      )}
      {error && (
        <p role="alert" className="text-xs text-error break-words">
          {error}
        </p>
      )}
    </li>
  );
}

function AddProfileForm() {
  const operation = useSettingsOperation();
  const connections = useConnections();
  const [name, setName] = useState("");
  const [environment, setEnvironment] = useState("");
  const [credentials, setCredentials] = useState({ tokenId: "", tokenSecret: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useSettingsDraft(
    `modal_new.${name.trim() || "new"}`,
    !!name || !!environment || !!credentials.tokenId || !!credentials.tokenSecret,
    () => {
      setName("");
      setEnvironment("");
      setCredentials({ tokenId: "", tokenSecret: "" });
    },
  );
  const ready = !!name.trim() && !!credentials.tokenId.trim() && !!credentials.tokenSecret.trim();

  async function add() {
    setBusy(true);
    setError("");
    const outcome = await connections.add(name, credentials, environment);
    if (outcome.ok) {
      setName("");
      setEnvironment("");
      setCredentials({ tokenId: "", tokenSecret: "" });
    } else {
      setError(outcome.error);
    }
    setBusy(false);
  }

  return (
    <div className="space-y-2 pt-4 border-t border-hairline">
      <h5 className="text-sm font-semibold text-ink">Add a Modal Profile</h5>
      <p className="text-xs text-muted">
        The credentials are checked with Modal first, at no cost, and nothing is saved if Modal refuses them. The name
        cannot be changed later.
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
      <TokenFields
        idPrefix="modal-profile-new"
        {...credentials}
        onChange={(patch) => setCredentials((c) => ({ ...c, ...patch }))}
      />
      <button
        type="button"
        id="modal-profile-new-save"
        className={primary}
        disabled={busy || !ready}
        onClick={() => void operation(() => add())}
      >
        {busy && <Loader2 className="w-4 h-4 animate-spin" />}
        {busy ? "Verifying with Modal…" : "Verify and add"}
      </button>
      {error && (
        <p role="alert" className="text-xs text-error break-words">
          {error}
        </p>
      )}
    </div>
  );
}

/** The Modal Profiles of Connections: list, add and verify, set default, replace token, remove (ADR 0130, decision 15). */
export function ModalProfilesCard() {
  const operation = useSettingsOperation();
  const { profiles, status, load } = useConnections();
  return (
    <section
      id="settings-modal-profiles"
      className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 scroll-mt-4"
    >
      <div>
        <h4 className="text-base font-semibold text-ink">Modal Profiles</h4>
        <p className="text-xs sm:text-sm text-muted">
          The Modal workspaces sandboxes run in. One profile is the default. Tokens are never shown again after saving.
        </p>
      </div>
      {status === "idle" && <p className="text-sm text-muted">Loading Modal Profiles…</p>}
      {status === "unavailable" && (
        <div role="alert" className="space-y-2 text-xs sm:text-sm text-error">
          <p>Modal Profiles could not be loaded from the Factory Backend.</p>
          <button type="button" className={quiet} onClick={() => void operation(() => load())}>
            Try again
          </button>
        </div>
      )}
      <div hidden={status !== "ready"}>
        {profiles.length === 0 ? (
          <p className="text-sm text-muted">No Modal Profile yet. Add one below to launch sandboxes.</p>
        ) : (
          <ul className="divide-y divide-hairline" aria-label="Modal Profiles">
            {profiles.map((profile) => (
              <ProfileRow key={profile.name} profile={profile} />
            ))}
          </ul>
        )}
        <AddProfileForm />
      </div>
    </section>
  );
}
