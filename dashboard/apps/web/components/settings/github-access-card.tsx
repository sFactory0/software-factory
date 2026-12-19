"use client";

import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { useGithubConnection } from "@/hooks/use-dashboard";
import { formatDate } from "@/lib/format";

const field =
  "w-full bg-canvas border border-hairline focus:border-primary rounded-lg px-3 py-2.5 sm:py-2 text-base sm:text-sm text-ink focus:outline-none";
const button =
  "inline-flex items-center justify-center gap-2 px-4 py-2.5 sm:py-2 rounded-lg text-sm font-semibold transition-colors disabled:opacity-50";
const quiet = `${button} bg-surface-card border border-hairline text-ink hover:bg-canvas`;
const primary = `${button} bg-primary hover:bg-primary-active text-on-primary`;

const STATE_LABELS: Record<string, string> = {
  not_connected: "Not connected",
  pending_manifest: "GitHub App setup pending",
  pending_install: "Installation pending",
  connected: "Connected",
  error: "Needs attention",
};

const SELECTION_LABELS: Record<string, string> = {
  all: "All repositories",
  selected: "Selected repositories",
};

const PERMISSION_LABELS: Record<string, string> = {
  metadata: "Metadata: Read",
  contents: "Contents: Read and write",
  actions: "Actions: Read and write",
  workflows: "Workflows: Read and write",
  issues: "Issues: Read and write",
  pull_requests: "Pull requests: Read and write",
};

/**
 * GitHub Organization Connection (ADR 0219): one per-Factory GitHub App registered through
 * GitHub's App Manifest flow or imported from existing App credentials, installed on one
 * organization. Runtime repository access uses short-lived installation tokens; the private key
 * stays on the Factory Host and is never returned.
 */
export function GitHubAccessCard() {
  const github = useGithubConnection();
  const { status, view, manifestForm, notice } = github;
  const [accountType, setAccountType] = useState<"organization" | "user">("organization");
  const [organization, setOrganization] = useState("");
  const [busy, setBusy] = useState<"connect" | "verify" | "remove" | "import" | null>(null);
  const [error, setError] = useState("");
  const [redirectNotice, setRedirectNotice] = useState("");
  const [appId, setAppId] = useState("");
  const [installationId, setInstallationId] = useState("");
  const [privateKey, setPrivateKey] = useState("");
  const manifestFormRef = useRef<HTMLFormElement>(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const outcome = params.get("github_app");
    const detail = params.get("github_app_error");
    if (outcome === "connected") setRedirectNotice("GitHub organization connected. The GitHub App installation is verified.");
    else if (outcome === "error") setRedirectNotice(detail || "GitHub App connection failed. Try again.");
  }, []);

  useEffect(() => {
    if (!manifestForm) return;
    const form = manifestFormRef.current;
    if (form && typeof form.submit === "function") form.submit();
  }, [manifestForm]);

  const connection = view?.connection ?? null;
  const connected = connection?.state === "connected";
  const busyAny = busy !== null;

  async function connect() {
    setBusy("connect");
    setError("");
    const outcome = await github.startManifest(accountType, organization);
    if (!outcome.ok) setError(outcome.error);
    setBusy(null);
  }

  async function verify() {
    setBusy("verify");
    setError("");
    const outcome = await github.verify();
    if (!outcome.ok) setError(outcome.error);
    setBusy(null);
  }

  async function remove() {
    setBusy("remove");
    setError("");
    const outcome = await github.remove();
    if (!outcome.ok && outcome.error !== "Cancelled.") setError(outcome.error);
    setBusy(null);
  }

  async function importApp() {
    setBusy("import");
    setError("");
    const outcome = await github.importApp(appId, installationId, privateKey);
    if (outcome.ok) {
      setAppId("");
      setInstallationId("");
      setPrivateKey("");
    } else setError(outcome.error);
    setBusy(null);
  }

  return (
    <section
      id="settings-github-access"
      className="bg-surface-soft border border-hairline rounded-2xl p-4 sm:p-6 shadow-sm space-y-4 scroll-mt-4"
    >
      <div>
        <h4 className="text-base font-semibold text-ink">GitHub Organization Connection</h4>
        <p className="text-xs sm:text-sm text-muted">
          One GitHub App per Factory Host gives the Repository Catalog, Issues, pull requests, clones, and launch
          workflows short-lived installation access to the selected repositories of one organization. The App private
          key stays on the Factory Host and is never shown again. Development Sandboxes receive only a one-repository
          Launch Capability.
        </p>
      </div>

      {status === "idle" && <p className="text-sm text-muted">Loading GitHub Organization Connection…</p>}
      {status === "unavailable" && (
        <div role="alert" className="space-y-2 text-xs sm:text-sm text-error">
          <p>GitHub Organization Connection could not be loaded from the Factory Backend.</p>
          <button type="button" className={quiet} onClick={() => void github.load()}>
            Try again
          </button>
        </div>
      )}

      {status === "ready" && view && connection && (
        <div className="space-y-5">
          <div
            className="rounded-xl border border-hairline bg-canvas p-3 sm:p-4 space-y-2"
            data-github-connection-state={view.state}
          >
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-semibold text-ink">
                {connected ? "Connected organization" : STATE_LABELS[view.state] ?? view.state}
              </span>
              <span className="inline-flex items-center rounded-full border border-hairline px-2 py-0.5 text-[11px] font-medium text-muted">
                {STATE_LABELS[view.state] ?? view.state}
              </span>
            </div>
            {connection.organization && (
              <p className="text-sm text-ink">
                Organization: <span className="font-mono" data-github-connection-org={connection.organization}>{connection.organization}</span>
              </p>
            )}
            {connection.app_slug && (
              <p className="text-xs text-muted">
                GitHub App: <span className="font-mono">{connection.app_slug}</span>
                {connection.app_id ? ` · App ID ${connection.app_id}` : ""}
                {connection.installation_id ? ` · Installation ${connection.installation_id}` : ""}
              </p>
            )}
            {connection.repository_selection && (
              <p className="text-xs text-muted">
                Repository access: {SELECTION_LABELS[connection.repository_selection] ?? connection.repository_selection}
                {connection.repositories_count !== null ? ` (${connection.repositories_count} repositories)` : ""}
              </p>
            )}
            {Object.keys(connection.permissions).length > 0 && (
              <p className="text-xs text-muted">
                Permissions: {Object.entries(connection.permissions)
                  .map(([key, value]) => PERMISSION_LABELS[key] ?? `${key}: ${value}`)
                  .join(" · ")}
              </p>
            )}
            {connection.verified_at && (
              <p className="text-xs text-muted">Verified {formatDate(connection.verified_at)}</p>
            )}
            {(connection.error || view.error) && (
              <p role="alert" className="text-xs text-error break-words">
                {connection.error || view.error}
              </p>
            )}
            {view.pending_flow && (
              <div className="rounded-lg border border-primary/30 bg-primary/10 p-2 text-xs text-ink space-y-1">
                <p>
                  {view.pending_flow.phase === "install"
                    ? `Install the created GitHub App on ${view.pending_flow.organization ?? "your organization"}.`
                    : "A GitHub App setup is pending. Finish it on GitHub or restart the connection."}
                </p>
                {view.pending_flow.install_url && (
                  <a className="text-primary hover:underline" href={view.pending_flow.install_url}>
                    Continue installation on GitHub
                  </a>
                )}
              </div>
            )}
            <div className="flex flex-col sm:flex-row sm:flex-wrap gap-2 pt-1">
              <button
                type="button"
                id="github-connection-verify"
                className={primary}
                disabled={busyAny}
                onClick={() => void verify()}
              >
                {busy === "verify" && <Loader2 className="w-4 h-4 animate-spin" />}
                {busy === "verify" ? "Verifying…" : "Verify connection"}
              </button>
              <button
                type="button"
                id="github-connection-reconnect"
                className={quiet}
                disabled={busyAny}
                onClick={() => {
                  setOrganization(connection.organization ?? organization);
                  setAccountType(connection.organization ? "organization" : "user");
                  void connect();
                }}
              >
                {busy === "connect" && <Loader2 className="w-4 h-4 animate-spin" />}
                {busy === "connect" ? "Starting…" : "Reconnect"}
              </button>
              <button
                type="button"
                id="github-connection-remove"
                className={quiet}
                disabled={busyAny}
                onClick={() => void remove()}
              >
                {busy === "remove" ? "Removing…" : "Remove connection"}
              </button>
            </div>
          </div>

          {view.pending_cleanup.length > 0 && (
            <div id="github-connection-cleanup" className="rounded-xl border border-warning/40 bg-warning/10 p-3 space-y-1">
              <p className="text-xs font-semibold text-ink">Pending launch access cleanup</p>
              {view.pending_cleanup.map((item) => (
                <p key={item.id} className="text-xs text-muted break-words">
                  {item.repository} · sandbox {item.sandbox_id} · pending until GitHub accepts revocation or tokens expire.
                </p>
              ))}
            </div>
          )}

          <div className="space-y-3 rounded-xl border border-hairline bg-canvas p-3 sm:p-4">
            <div>
              <p className="text-sm font-semibold text-ink">Create or replace the GitHub App</p>
              <p className="text-xs text-muted">
                GitHub shows the App Manifest with these permissions: Metadata read; Contents, Actions, Workflows,
                Issues, and Pull requests read and write. Actions write is used only for manual workflow dispatch;
                repository workflows run only by manual dispatch (ADR 0179). Install it on the target organization
                and select its repositories.
              </p>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-2">
                <label htmlFor="github-connection-account-type" className="block text-xs font-semibold text-ink">
                  Create the App under
                </label>
                <select
                  id="github-connection-account-type"
                  className={field}
                  value={accountType}
                  onChange={(e) => setAccountType(e.target.value as "organization" | "user")}
                >
                  <option value="organization">Organization</option>
                  <option value="user">Personal account</option>
                </select>
              </div>
              <div className="space-y-2">
                <label htmlFor="github-connection-organization" className="block text-xs font-semibold text-ink">
                  Target organization
                </label>
                <input
                  id="github-connection-organization"
                  className={field}
                  value={organization}
                  placeholder="acme"
                  spellCheck={false}
                  autoComplete="off"
                  onChange={(e) => setOrganization(e.target.value)}
                />
              </div>
            </div>
            <button
              type="button"
              id="github-connection-connect"
              className={primary}
              disabled={busyAny || (accountType === "organization" && !organization.trim())}
              onClick={() => void connect()}
            >
              {busy === "connect" && <Loader2 className="w-4 h-4 animate-spin" />}
              {busy === "connect" ? "Preparing GitHub…" : "Create GitHub App and continue"}
            </button>
            {manifestForm && (
              <form
                ref={manifestFormRef}
                action={manifestForm.manifest_url}
                method="post"
                className="space-y-2"
              >
                <input type="hidden" name="manifest" value={JSON.stringify(manifestForm.manifest)} />
                <input type="hidden" name="state" value={manifestForm.state} />
                <p className="text-xs text-muted">
                  If GitHub did not open automatically, use{" "}
                  <button type="submit" className="text-primary underline">
                    Continue to GitHub
                  </button>
                  .
                </p>
              </form>
            )}
          </div>

          <details id="github-connection-advanced" className="rounded-xl border border-hairline bg-canvas p-3 sm:p-4">
            <summary className="cursor-pointer text-sm font-semibold text-ink">
              Advanced: import existing GitHub App credentials
            </summary>
            <p className="text-xs text-muted mt-2">
              Recovery or migration path for an App already created with the required permissions and installed on the
              organization. The credentials are verified with GitHub before they are stored.
            </p>
            <div className="grid gap-3 sm:grid-cols-2 mt-3">
              <div className="space-y-2">
                <label htmlFor="settings-github-app-id" className="block text-xs font-semibold text-ink">
                  App ID
                </label>
                <input
                  id="settings-github-app-id"
                  className={field}
                  value={appId}
                  placeholder="123456"
                  inputMode="numeric"
                  spellCheck={false}
                  autoComplete="off"
                  onChange={(e) => setAppId(e.target.value)}
                />
              </div>
              <div className="space-y-2">
                <label htmlFor="settings-github-app-installation" className="block text-xs font-semibold text-ink">
                  Installation ID
                </label>
                <input
                  id="settings-github-app-installation"
                  className={field}
                  value={installationId}
                  placeholder="12345678"
                  inputMode="numeric"
                  spellCheck={false}
                  autoComplete="off"
                  onChange={(e) => setInstallationId(e.target.value)}
                />
              </div>
            </div>
            <label htmlFor="settings-github-app-key" className="block text-xs font-semibold text-ink mt-3">
              Private key
            </label>
            <textarea
              id="settings-github-app-key"
              className={`${field} font-mono min-h-24 mt-1`}
              value={privateKey}
              placeholder="-----BEGIN RSA PRIVATE KEY-----…"
              spellCheck={false}
              autoComplete="new-password"
              onChange={(e) => setPrivateKey(e.target.value)}
            />
            <button
              type="button"
              id="settings-github-app-key-save"
              className={primary}
              disabled={busyAny || !appId.trim() || !installationId.trim() || !privateKey.trim()}
              onClick={() => void importApp()}
            >
              {busy === "import" && <Loader2 className="w-4 h-4 animate-spin" />}
              {busy === "import" ? "Verifying with GitHub…" : "Verify and import"}
            </button>
          </details>

          {redirectNotice && (
            <p role="status" className="text-xs text-muted">
              {redirectNotice}
            </p>
          )}
          {notice && (
            <p role="status" className="text-xs text-muted">
              {notice}
            </p>
          )}
          {error && (
            <p role="alert" className="text-xs text-error break-words">
              {error}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
