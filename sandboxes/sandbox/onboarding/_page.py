"""The local Official Release onboarding page, served before any Factory Dashboard exists."""

from __future__ import annotations

ONBOARDING_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Software Factory — Official Release Setup</title>
<style>
:root { color-scheme: light dark; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif; }
body { margin: 0; background: #0f172a; color: #e2e8f0; }
main { max-width: 780px; margin: 0 auto; padding: 32px 20px 56px; }
h1 { font-size: 1.7rem; margin: 0 0 8px; }
p.lead { color: #94a3b8; margin: 0 0 24px; }
section { background: #172033; border: 1px solid #2b3a55; border-radius: 14px; padding: 18px; margin: 0 0 18px; }
h2 { font-size: 1.05rem; margin: 0 0 12px; }
label { display: block; font-size: .82rem; font-weight: 600; margin: 10px 0 4px; }
input, select { width: 100%; box-sizing: border-box; padding: 9px 10px; border-radius: 8px; border: 1px solid #334155; background: #0b1220; color: #e2e8f0; font-size: .92rem; }
.grid { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); }
.help { font-size: .76rem; color: #94a3b8; margin: 4px 0 0; }
.actions { display: flex; flex-wrap: wrap; gap: 10px; margin-top: 16px; }
button { padding: 10px 14px; border-radius: 8px; border: 1px solid #334155; background: #1e293b; color: #e2e8f0; font-weight: 600; cursor: pointer; }
button.primary { background: #2563eb; border-color: #2563eb; color: white; }
button:disabled { opacity: .5; cursor: not-allowed; }
#onboarding-error { color: #fca5a5; white-space: pre-wrap; margin-top: 10px; }
ol.steps { list-style: none; padding: 0; margin: 0; }
ol.steps li { display: flex; justify-content: space-between; gap: 12px; padding: 8px 0; border-bottom: 1px solid #26344d; font-size: .88rem; }
ol.steps li:last-child { border-bottom: 0; }
[data-status="succeeded"] .badge { color: #86efac; }
[data-status="failed"] .badge { color: #fca5a5; }
[data-status="running"] .badge { color: #93c5fd; }
.badge { font-weight: 700; text-transform: uppercase; font-size: .72rem; }
.small { font-size: .8rem; color: #94a3b8; }
</style>
</head>
<body>
<main>
  <h1>Software Factory — Official Release Setup</h1>
  <p class="lead">Choose a published Official Release and bootstrap your Factory Host from its verified public images and checksummed source. No GitHub token, organization, GHCR credential, or GitHub App installation is required.</p>
  <div id="onboarding-error" role="alert"></div>
  <form id="onboarding-form" autocomplete="off">
    <section>
      <h2>1. Official Release</h2>
      <label for="onboarding-release">Release</label>
      <select id="onboarding-release" name="release_version"><option value="">Latest Official Release</option></select>
      <p class="help" id="onboarding-release-help">Loading published Official Releases…</p>
    </section>
    <section>
      <h2>2. Factory Host and SSH</h2>
      <div class="grid">
        <div><label for="onboarding-ssh-host">Host</label><input id="onboarding-ssh-host" name="ssh_host" placeholder="203.0.113.10"></div>
        <div><label for="onboarding-ssh-user">SSH user</label><input id="onboarding-ssh-user" name="ssh_user" value="root"></div>
        <div><label for="onboarding-ssh-port">SSH port</label><input id="onboarding-ssh-port" name="ssh_port" type="number" min="1" max="65535" value="22"></div>
      </div>
      <label for="onboarding-ssh-key-path">SSH private key path on this computer</label>
      <input id="onboarding-ssh-key-path" name="ssh_key_path" placeholder="/home/you/.ssh/factory-host">
      <p class="help">The key stays on this computer and is used by the existing deployment CLI over SSH.</p>
      <p class="help">The Factory Host must already have Docker Engine, Docker Compose V2, and Python 3.10 or newer installed and usable by the SSH user. Python runs the standalone Factory Reservation ledger.</p>
    </section>
    <section>
      <h2>3. Domain, Dashboard Login, and DNS</h2>
      <label for="onboarding-apps-base-domain">App Base Domain</label>
      <input id="onboarding-apps-base-domain" name="apps_base_domain" placeholder="apps.example.com">
      <div class="grid">
        <div><label for="onboarding-dashboard-username">Dashboard username</label><input id="onboarding-dashboard-username" name="dashboard_username"></div>
        <div><label for="onboarding-dashboard-password">Dashboard password</label><input id="onboarding-dashboard-password" name="dashboard_password" type="password" autocomplete="new-password"></div>
      </div>
      <label for="onboarding-cloudflare-token">Cloudflare DNS API token (optional)</label>
      <input id="onboarding-cloudflare-token" name="cloudflare_dns_api_token" type="password" autocomplete="new-password">
      <p class="help" id="onboarding-secret-help">Secrets stay in this local process and are never returned by the API or written to logs.</p>
    </section>
    <div class="actions">
      <button type="button" id="onboarding-save">Save draft</button>
      <button type="button" id="onboarding-install" class="primary">Install Official Release</button>
      <button type="button" id="onboarding-reset">Reset</button>
    </div>
  </form>
  <section aria-labelledby="onboarding-progress-title">
    <h2 id="onboarding-progress-title">Install progress</h2>
    <p class="small" id="onboarding-summary">No installation has started.</p>
    <ol class="steps" id="onboarding-steps"></ol>
    <p class="small" id="onboarding-host" hidden></p>
  </section>
</main>
<script>
const $ = (id) => document.getElementById(id);
const fieldIds = ["release_version","ssh_host","ssh_user","ssh_port","ssh_key_path","apps_base_domain","dashboard_username"];
let state = null;
let busy = false;

function showError(message) { $("onboarding-error").textContent = message || ""; }
function numberOrNull(value) { const n = Number(value); return Number.isFinite(n) && value !== "" ? Math.trunc(n) : null; }
function payload() {
  const out = {
    release_version: $("onboarding-release").value || null,
    ssh_host: $("onboarding-ssh-host").value,
    ssh_user: $("onboarding-ssh-user").value,
    ssh_port: numberOrNull($("onboarding-ssh-port").value),
    ssh_key_path: $("onboarding-ssh-key-path").value,
    apps_base_domain: $("onboarding-apps-base-domain").value,
    dashboard_username: $("onboarding-dashboard-username").value,
  };
  if ($("onboarding-dashboard-password").value) out.dashboard_password = $("onboarding-dashboard-password").value;
  if ($("onboarding-cloudflare-token").value) out.cloudflare_dns_api_token = $("onboarding-cloudflare-token").value;
  return out;
}
async function api(path, options = {}) {
  const res = await fetch(path, { cache: "no-store", headers: { "Content-Type": "application/json" }, ...options });
  let body = {};
  try { body = await res.json(); } catch (_) {}
  if (!res.ok) throw new Error(body.detail || ("Request failed (HTTP " + res.status + ")"));
  return body;
}
function applyDraft(draft) {
  if (!draft) return;
  if (draft.release_version) $("onboarding-release").value = draft.release_version;
  if (draft.ssh_host) $("onboarding-ssh-host").value = draft.ssh_host;
  if (draft.ssh_user) $("onboarding-ssh-user").value = draft.ssh_user;
  if (draft.ssh_port) $("onboarding-ssh-port").value = draft.ssh_port;
  if (draft.ssh_key_path) $("onboarding-ssh-key-path").value = draft.ssh_key_path;
  if (draft.apps_base_domain) $("onboarding-apps-base-domain").value = draft.apps_base_domain;
  if (draft.dashboard_username) $("onboarding-dashboard-username").value = draft.dashboard_username;
  $("onboarding-dashboard-password").placeholder = draft.dashboard_password_set ? "Saved for this session; leave blank to keep" : "";
  $("onboarding-cloudflare-token").placeholder = draft.cloudflare_dns_set ? "Saved for this session; leave blank to keep" : "";
}
function render(s) {
  state = s;
  const installing = s.state === "installing";
  for (const id of ["onboarding-save","onboarding-install","onboarding-reset"]) $(id).disabled = installing || busy;
  $("onboarding-save").disabled = installing || busy;
  $("onboarding-install").disabled = installing || busy;
  $("onboarding-reset").disabled = installing || busy;
  const steps = $("onboarding-steps");
  steps.innerHTML = "";
  for (const step of s.steps || []) {
    const li = document.createElement("li");
    li.dataset.status = step.status;
    const label = document.createElement("span");
    label.textContent = step.label + (step.detail ? " — " + step.detail : "");
    const badge = document.createElement("span");
    badge.className = "badge";
    badge.textContent = step.status;
    li.append(label, badge);
    steps.append(li);
  }
  const summary = $("onboarding-summary");
  if (s.state === "succeeded") summary.textContent = "Official Release " + (s.release_version || "") + " installed at " + (s.commit || "").slice(0, 7) + ".";
  else if (s.state === "failed") summary.textContent = "Installation failed: " + (s.error || "see steps above.");
  else if (s.state === "installing") summary.textContent = "Installing the Official Release…";
  else summary.textContent = "No installation has started.";
  const host = $("onboarding-host");
  if (s.host_url) { host.hidden = false; host.textContent = "Open the Factory Dashboard: " + s.host_url; }
  else host.hidden = true;
  if (s.draft) applyDraft(s.draft);
}
let pollTimer = null;
async function refresh(silent = false) {
  try {
    const s = await api("/api/onboarding/state");
    render(s);
    if (s.state === "installing") {
      clearTimeout(pollTimer);
      pollTimer = setTimeout(() => refresh(true), 1000);
    } else if (!silent) showError("");
  } catch (err) { if (!silent) showError(err.message); }
}
async function saveDraft(silent = false) {
  try {
    const s = await api("/api/onboarding/draft", { method: "PUT", body: JSON.stringify(payload()) });
    render(s);
    if (!silent) showError("");
    return true;
  } catch (err) { showError(err.message); return false; }
}
async function loadReleases() {
  try {
    const data = await api("/api/onboarding/releases");
    const select = $("onboarding-release");
    const current = select.value;
    select.innerHTML = '<option value="">Latest Official Release</option>';
    for (const release of data.releases || []) {
      const option = document.createElement("option");
      option.value = release.version;
      option.textContent = release.version + " — " + release.commit.slice(0, 7);
      select.append(option);
    }
    if (current) select.value = current;
    $("onboarding-release-help").textContent = (data.releases || []).length ? "Choose a published release or use the latest." : "No published releases were returned by the Official Release Channel.";
  } catch (err) {
    $("onboarding-release-help").textContent = "Official Releases could not be listed: " + err.message;
  }
}
$("onboarding-save").addEventListener("click", () => void saveDraft(false));
$("onboarding-reset").addEventListener("click", async () => {
  try { render(await api("/api/onboarding/reset", { method: "POST" })); showError(""); } catch (err) { showError(err.message); }
});
$("onboarding-install").addEventListener("click", async () => {
  busy = true; showError("");
  try {
    if (!(await saveDraft(true))) return;
    const s = await api("/api/onboarding/install", { method: "POST" });
    render(s);
    pollTimer = setTimeout(() => refresh(true), 700);
  } catch (err) { showError(err.message); }
  finally { busy = false; render(state || { state: "idle", steps: [] }); }
});
void loadReleases();
void refresh(false);
</script>
</body>
</html>
"""
