"use client";

import { useState } from "react";
import { Loader2 } from "lucide-react";
import { useHostConfig } from "@/hooks/use-dashboard";
import { githubAccess } from "@/lib/dashboard/connections";
import { formatDate } from "@/lib/format";
import { useOptionalSettingsDrafts } from "./settings-drafts";

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";
const quiet = `${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`;
const primary = `${button} bg-primary hover:bg-primary-active text-on-primary`;

const SOURCE = { imported: "Imported from the environment", saved: "Saved", default: "Built-in default" } as const;

/**
 * GitHub access (ADR 0130, decision 6): the runtime token, verified with GitHub before it is stored and
 * never shown again, and the organization. The deployment copies in `.env` are separate.
 */
export function GitHubAccessCard() {
  const hostConfig = useHostConfig();
  const drafts = useOptionalSettingsDrafts();
  const { status, load } = hostConfig;
  const { token, organization, appId, installationId, privateKey } = githubAccess(hostConfig);
  const [localTokenDraft, setLocalTokenDraft] = useState("");
  const [localOrgDraft, setLocalOrgDraft] = useState<string | null>(null);
  const [localAppIdDraft, setLocalAppIdDraft] = useState("");
  const [localInstallationDraft, setLocalInstallationDraft] = useState("");
  const [localAppKeyDraft, setLocalAppKeyDraft] = useState("");
  const [busy, setBusy] = useState<"token" | "remove-token" | "org" | "app-id" | "app-installation" | "app-key" | "remove-key" | null>(null);
  const [errors, setErrors] = useState<{ token?: string; org?: string; appId?: string; installation?: string; key?: string }>({});
  const tokenDraft = drafts ? (drafts.secretValues.gh_token ?? "") : localTokenDraft;
  const setTokenDraft = (value: string) =>
    drafts ? drafts.setSecretValue("gh_token", value) : setLocalTokenDraft(value);
  const orgDraft = drafts ? ("gh_org_name" in drafts.hostValues ? drafts.hostValues.gh_org_name : null) : localOrgDraft;
  const setOrgDraft = (value: string | null) =>
    drafts ? drafts.setHostValue("gh_org_name", value) : setLocalOrgDraft(value);
  const orgShown = orgDraft ?? organization?.value ?? "";
  const orgDirty = orgShown.trim() !== "" && orgShown.trim() !== (organization?.value ?? "");
  const appIdDraft = drafts
    ? (drafts.hostValues.github_app_id ?? appId?.value ?? "")
    : localAppIdDraft;
  const setAppIdDraft = (value: string | null) =>
    drafts ? drafts.setHostValue("github_app_id", value) : setLocalAppIdDraft(value ?? "");
  const installationDraft = drafts
    ? (drafts.hostValues.github_app_installation_id ?? installationId?.value ?? "")
    : localInstallationDraft;
  const setInstallationDraft = (value: string | null) =>
    drafts
      ? drafts.setHostValue("github_app_installation_id", value)
      : setLocalInstallationDraft(value ?? "");
  const appKeyDraft = drafts ? (drafts.secretValues.github_app_private_key ?? "") : localAppKeyDraft;
  const setAppKeyDraft = (value: string) => {
    if (drafts) drafts.setSecretValue("github_app_private_key", value);
    else setLocalAppKeyDraft(value);
  };
  const appIdDirty = appIdDraft.trim() !== (appId?.value ?? "");
  const installationDirty = installationDraft.trim() !== (installationId?.value ?? "");

  async function saveToken() {
    setBusy("token");
    setErrors((e) => ({ ...e, token: undefined }));
    const outcome = await hostConfig.save("gh_token", tokenDraft.trim());
    if (outcome.ok) setTokenDraft("");
    else setErrors((e) => ({ ...e, token: outcome.error }));
    setBusy(null);
  }

  async function removeToken() {
    setBusy("remove-token");
    setErrors((e) => ({ ...e, token: undefined }));
    const outcome = await hostConfig.remove("gh_token");
    if (!outcome.ok) setErrors((e) => ({ ...e, token: outcome.error }));
    setBusy(null);
  }

  async function saveOrg() {
    setBusy("org");
    setErrors((e) => ({ ...e, org: undefined }));
    const outcome = await hostConfig.save("gh_org_name", orgShown.trim());
    if (outcome.ok) setOrgDraft(null);
    else setErrors((e) => ({ ...e, org: outcome.error }));
    setBusy(null);
  }

  async function saveAppId() {
    setBusy("app-id");
    setErrors((e) => ({ ...e, appId: undefined }));
    const outcome = await hostConfig.save("github_app_id", appIdDraft.trim());
    if (outcome.ok) setAppIdDraft(null);
    else setErrors((e) => ({ ...e, appId: outcome.error }));
    setBusy(null);
  }

  async function saveInstallation() {
    setBusy("app-installation");
    setErrors((e) => ({ ...e, installation: undefined }));
    const outcome = await hostConfig.save("github_app_installation_id", installationDraft.trim());
    if (outcome.ok) setInstallationDraft(null);
    else setErrors((e) => ({ ...e, installation: outcome.error }));
    setBusy(null);
  }

  async function saveAppKey() {
    setBusy("app-key");
    setErrors((e) => ({ ...e, key: undefined }));
    const outcome = await hostConfig.save("github_app_private_key", appKeyDraft.trim());
    if (outcome.ok) setAppKeyDraft("");
    else setErrors((e) => ({ ...e, key: outcome.error }));
    setBusy(null);
  }

  async function removeAppKey() {
    setBusy("remove-key");
    setErrors((e) => ({ ...e, key: undefined }));
    const outcome = await hostConfig.remove("github_app_private_key");
    if (!outcome.ok) setErrors((e) => ({ ...e, key: outcome.error }));
    setBusy(null);
  }

  return (
    <section
      id="settings-github-access"
      className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 scroll-mt-4"
    >
      <div>
        <h4 className="text-base font-semibold text-ink">GitHub access</h4>
        <p className="text-xs sm:text-sm text-muted">
          Used by the Repository Catalog, Issues, repository clones, and the Caddy backup in the Central Config Store. The
          token is checked with GitHub before it is saved and is never shown again. Deployments use their own copy in{" "}
          <code>.env</code>.
        </p>
      </div>
      {status === "idle" && <p className="text-sm text-muted">Loading GitHub access…</p>}
      {status === "unavailable" && (
        <div role="alert" className="space-y-2 text-xs sm:text-sm text-error">
          <p>GitHub access could not be loaded from the Factory Backend.</p>
          <button type="button" className={quiet} onClick={() => void load()}>
            Try again
          </button>
        </div>
      )}
      {status === "ready" && (
        <div className="space-y-5">
          <div className="space-y-2">
            <label htmlFor="settings-github-token" className="block text-sm font-semibold text-ink">
              GitHub token
            </label>
            <p className="text-xs text-muted" data-github-token-state={token?.configured ? "saved" : "missing"}>
              {token?.configured ? (
                <>
                  Saved token <span className="font-mono text-ink">{token.hint}</span>
                  {token.source ? ` · ${SOURCE[token.source]}` : ""}
                  {token.updated_at ? ` · ${formatDate(token.updated_at)}` : ""}. Paste a new one to replace it.
                </>
              ) : (
                "No token saved."
              )}
            </p>
            <input
              id="settings-github-token"
              type="password"
              className={`${field} font-mono`}
              value={tokenDraft}
              placeholder="ghp_… or github_pat_…"
              spellCheck={false}
              autoComplete="new-password"
              onChange={(e) => setTokenDraft(e.target.value)}
            />
            <div className="flex flex-col sm:flex-row gap-2">
              <button
                type="button"
                id="settings-github-token-save"
                className={primary}
                disabled={busy !== null || !tokenDraft.trim()}
                onClick={() => void saveToken()}
              >
                {busy === "token" && <Loader2 className="w-4 h-4 animate-spin" />}
                {busy === "token" ? "Verifying with GitHub…" : token?.configured ? "Verify and replace" : "Verify and save"}
              </button>
              {token?.configured && (
                <button
                  type="button"
                  id="settings-github-token-remove"
                  className={quiet}
                  disabled={busy !== null}
                  onClick={() => void removeToken()}
                >
                  {busy === "remove-token" ? "Removing…" : "Remove token"}
                </button>
              )}
            </div>
            {errors.token && (
              <p role="alert" className="text-xs text-error break-words">
                {errors.token}
              </p>
            )}
          </div>
          <div className="space-y-2">
            <label htmlFor="settings-github-org" className="block text-sm font-semibold text-ink">
              GitHub organization
            </label>
            <p className="text-xs text-muted">
              The organization or user whose repositories the factory lists, and the owner of a bare repository name.
            </p>
            <input
              id="settings-github-org"
              className={field}
              value={orgShown}
              placeholder="acme"
              spellCheck={false}
              autoComplete="off"
              onChange={(e) => setOrgDraft(e.target.value)}
            />
            <div className="flex flex-col sm:flex-row sm:items-center gap-2">
              <button
                type="button"
                id="settings-github-org-save"
                className={primary}
                disabled={busy !== null || !orgDirty}
                onClick={() => void saveOrg()}
              >
                {busy === "org" && <Loader2 className="w-4 h-4 animate-spin" />}
                {busy === "org" ? "Saving…" : "Save"}
              </button>
              <span className="text-xs text-muted sm:ml-auto">
                {organization?.source ? SOURCE[organization.source] : "Not set"}
                {organization?.updated_at ? ` · ${formatDate(organization.updated_at)}` : ""}
              </span>
            </div>
            {errors.org && (
              <p role="alert" className="text-xs text-error break-words">
                {errors.org}
              </p>
            )}
          </div>
          <div className="space-y-3 rounded-xl border border-hairline bg-canvas p-3 sm:p-4">
            <div>
              <h5 className="text-sm font-semibold text-ink">Sandbox repository access</h5>
              <p className="text-xs text-muted">
                A Factory-owned GitHub App gives an OpenShell sandbox read and write access to exactly one repository.
                Create an App with <strong>Contents: Read and write</strong> and <strong>Metadata: Read-only</strong>,
                install it on the organization, then save its App ID, installation ID, and private key here. Pushes
                still follow the repository&apos;s branch protection. The key stays on the Factory Host and is never
                given to a sandbox.
              </p>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-2">
                <label htmlFor="settings-github-app-id" className="block text-xs font-semibold text-ink">
                  App ID
                </label>
                <input
                  id="settings-github-app-id"
                  className={field}
                  value={appIdDraft}
                  placeholder="123456"
                  inputMode="numeric"
                  spellCheck={false}
                  autoComplete="off"
                  onChange={(e) => setAppIdDraft(e.target.value)}
                />
                <button
                  type="button"
                  id="settings-github-app-id-save"
                  className={quiet}
                  disabled={busy !== null || !appIdDirty}
                  onClick={() => void saveAppId()}
                >
                  {busy === "app-id" ? "Saving…" : appId?.configured ? "Replace App ID" : "Save App ID"}
                </button>
                {errors.appId && (
                  <p role="alert" className="text-xs text-error break-words">
                    {errors.appId}
                  </p>
                )}
              </div>
              <div className="space-y-2">
                <label htmlFor="settings-github-app-installation" className="block text-xs font-semibold text-ink">
                  Installation ID
                </label>
                <input
                  id="settings-github-app-installation"
                  className={field}
                  value={installationDraft}
                  placeholder="12345678"
                  inputMode="numeric"
                  spellCheck={false}
                  autoComplete="off"
                  onChange={(e) => setInstallationDraft(e.target.value)}
                />
                <button
                  type="button"
                  id="settings-github-app-installation-save"
                  className={quiet}
                  disabled={busy !== null || !installationDirty}
                  onClick={() => void saveInstallation()}
                >
                  {busy === "app-installation"
                    ? "Saving…"
                    : installationId?.configured
                      ? "Replace installation ID"
                      : "Save installation ID"}
                </button>
                {errors.installation && (
                  <p role="alert" className="text-xs text-error break-words">
                    {errors.installation}
                  </p>
                )}
              </div>
            </div>
            <div className="space-y-2">
              <label htmlFor="settings-github-app-key" className="block text-xs font-semibold text-ink">
                Private key
              </label>
              <p className="text-xs text-muted" data-github-app-key-state={privateKey?.configured ? "saved" : "missing"}>
                {privateKey?.configured
                  ? `Saved key ${privateKey.hint ?? ""}${privateKey.updated_at ? ` · ${formatDate(privateKey.updated_at)}` : ""}.`
                  : "No private key saved. Save the App ID and installation ID first."}
              </p>
              <textarea
                id="settings-github-app-key"
                className={`${field} font-mono min-h-24`}
                value={appKeyDraft}
                placeholder="-----BEGIN RSA PRIVATE KEY-----…"
                spellCheck={false}
                autoComplete="new-password"
                onChange={(e) => setAppKeyDraft(e.target.value)}
              />
              <div className="flex flex-col sm:flex-row gap-2">
                <button
                  type="button"
                  id="settings-github-app-key-save"
                  className={primary}
                  disabled={busy !== null || !appKeyDraft.trim()}
                  onClick={() => void saveAppKey()}
                >
                  {busy === "app-key" && <Loader2 className="w-4 h-4 animate-spin" />}
                  {busy === "app-key" ? "Verifying with GitHub…" : privateKey?.configured ? "Verify and replace" : "Verify and save"}
                </button>
                {privateKey?.configured && (
                  <button
                    type="button"
                    id="settings-github-app-key-remove"
                    className={quiet}
                    disabled={busy !== null}
                    onClick={() => void removeAppKey()}
                  >
                    {busy === "remove-key" ? "Removing…" : "Remove key"}
                  </button>
                )}
              </div>
              {errors.key && (
                <p role="alert" className="text-xs text-error break-words">
                  {errors.key}
                </p>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
