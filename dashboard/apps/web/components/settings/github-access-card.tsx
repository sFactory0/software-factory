"use client";

import { useSettingsDraft, useSettingsOperation } from "./settings-visit";

import { useState } from "react";
import { Loader2 } from "lucide-react";
import { useHostConfig } from "@/hooks/use-dashboard";
import { githubAccess } from "@/lib/dashboard/connections";
import { formatDate } from "@/lib/format";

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
  const operation = useSettingsOperation();
  const hostConfig = useHostConfig();
  const { status, load } = hostConfig;
  const { token, organization } = githubAccess(hostConfig);
  const [tokenDraft, setTokenDraft] = useState("");
  const [orgDraft, setOrgDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState<"token" | "remove-token" | "org" | null>(null);
  const [errors, setErrors] = useState<{ token?: string; org?: string }>({});
  const orgShown = orgDraft ?? organization?.value ?? "";
  useSettingsDraft("host_settings.gh_org_name", orgDraft !== null && orgShown !== (organization?.value ?? ""), () =>
    setOrgDraft(null),
  );
  useSettingsDraft("host_credentials.gh_token", !!tokenDraft, () => setTokenDraft(""));
  const orgDirty = orgShown.trim() !== "" && orgShown.trim() !== (organization?.value ?? "");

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

  return (
    <section
      id="settings-github-access"
      className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 scroll-mt-4"
    >
      <div>
        <h4 className="text-base font-semibold text-ink">GitHub access</h4>
        <p className="text-xs sm:text-sm text-muted">
          Used by the Repository Catalog, the Scratchpad, Issues, repository clones, and the Central Config Store. The
          token is checked with GitHub before it is saved and is never shown again. Deployments use their own copy in{" "}
          <code>.env</code>.
        </p>
      </div>
      {status === "idle" && <p className="text-sm text-muted">Loading GitHub access…</p>}
      {status === "unavailable" && (
        <div role="alert" className="space-y-2 text-xs sm:text-sm text-error">
          <p>GitHub access could not be loaded from the Factory Backend.</p>
          <button type="button" className={quiet} onClick={() => void operation(() => load())}>
            Try again
          </button>
        </div>
      )}
      <div hidden={status !== "ready"} className="space-y-5">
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
              onClick={() => void operation(() => saveToken())}
            >
              {busy === "token" && <Loader2 className="w-4 h-4 animate-spin" />}
              {busy === "token"
                ? "Verifying with GitHub…"
                : token?.configured
                  ? "Verify and replace"
                  : "Verify and save"}
            </button>
            {token?.configured && (
              <button
                type="button"
                id="settings-github-token-remove"
                className={quiet}
                disabled={busy !== null}
                onClick={() => void operation(() => removeToken())}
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
              onClick={() => void operation(() => saveOrg())}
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
      </div>
    </section>
  );
}
