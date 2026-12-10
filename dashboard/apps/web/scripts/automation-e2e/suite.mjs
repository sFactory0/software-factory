import {spawnSync} from "node:child_process";
import {randomUUID} from "node:crypto";
import {existsSync} from "node:fs";
import {mkdir, rm, stat, writeFile, copyFile} from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {CHECK_COMMAND, defaultSelection, SIGN_IN} from "./config.mjs";
import {apiClient, ensureLogsDirectory, freePort, startBackend, startDashboard, startWorker, stopProcess, waitFor, waitForHttp} from "./factory.mjs";
import {githubClient, independentVerification, issueBody} from "./github.mjs";
import {evaluateEvidence} from "./evidence.mjs";
import {runJourney} from "./journey.mjs";
import {readSubagentSelections} from "./t3-state.mjs";
import {startScreencastRecording} from "./recording.mjs";
import {removeAutomationContainersUnder} from "./containers.mjs";

const UNWIND_GRACE_MS = 90_000;

/**
 * Waits until a dashboard route answers 200 for the run's own login. `next dev` compiles a route on its first request,
 * which can take longer than the browser adapter's call timeout, so the first navigation must not race that compile.
 */
export async function warmRoute(url, {username, password}, timeoutMs = 240_000) {
  const authorization = `Basic ${Buffer.from(`${username}:${password}`).toString("base64")}`;
  const response = await fetch(url, {headers: {Authorization: authorization}, signal: AbortSignal.timeout(timeoutMs)});
  if (!response.ok) throw new Error(`The dashboard route ${new URL(url).pathname} answered ${response.status}`);
  await response.arrayBuffer();
}
const STAGE_IDS = ["prepare-fixture", "create-issue", "start-services", "runtime-ready", "local-factory-ready", "browser-journey", "subagent-evidence", "publication-evidence", "independent-check", "reload-evidence", "cleanup"];
const now = () => new Date().toISOString();
const prNumber = (url) => { const m = String(url || "").match(/\/pull\/(\d+)$/); if (!m) throw new Error(`No pull request number in ${url}`); return Number(m[1]); };
export function appendEvidenceFailures(report, failures, recording) {
  for (const reason of failures) report.failures.push({stage: "reload-evidence", reason, kind: "behavior"});
  if (recording?.status !== "recorded") report.failures.push({stage: "reload-evidence", reason: "recording was not finalized", kind: "behavior"});
}
export function outcomeFor({timedOut, aborted, evidenceFailed}) {
  if (timedOut) return "timed_out";
  if (aborted) return "cancelled";
  if (evidenceFailed) return "failed";
  return "error";
}

/** @param {{repoRoot: string, env?: NodeJS.ProcessEnv, options: any, reporter: any, signal?: AbortSignal, log?: (message: string) => void}} args */
export async function runAutomationSuite({repoRoot, env = process.env, options, reporter, signal, log = () => {}}) {
  const selection = options.selection || defaultSelection();
  const started = Date.now();
  const dataDir = path.resolve(options.dataDir || path.join(os.tmpdir(), `factory-automation-e2e-${process.pid}-${Date.now()}`));
  const reportDir = path.resolve(options.reportDir || path.join(dataDir, "report"));
  const stages = STAGE_IDS.map((id) => ({id, label: id.replaceAll("-", " "), status: "pending", started_at: null, finished_at: null, message: ""}));
  const report = {outcome: "running", repo: options.repo, component: "automations", suite: "live-issues", started_at: now(), finished_at: null, duration_ms: null, revision: null, runtime: {mode: "next-dev", dashboard: "next dev"}, selection: {provider: "opencode", model: selection.model, thought_level: selection.thoughtLevel}, stages, failures: [], fixture: null, issue: null, review: null, implementation: null, independent_verification: null, reload: null, recording: {status: "not_recorded", reason: "browser has not started"}, artifacts: [], cleanup: {status: "partial", items: []}, service_logs: {status: "not_archived", reason: "may contain runtime output that can include staged Provider credentials"}};
  let stageIndex = -1;
  let failure = null;
  let timedOut = false;
  let recording = null;
  let unwound = true;
  let processes = [];
  let backend; let worker; let dashboard; let github; let issueNumber = options.issue; let issueUrl = null; let issueTitle = null; let implementation = null; let mainShaBefore = null;
  const logFile = path.join(reportDir, "logs", "harness.log");
  let finalized = false;
  const writeReport = async (final = false) => {
    if (finalized && !final) return;
    await mkdir(reportDir, {recursive: true, mode: 0o700});
    const file = path.join(reportDir, "report.json");
    let bytes = 0;
    for (let attempt = 0; attempt < 3; attempt += 1) {
      report.artifacts = report.artifacts.filter((item) => item.name !== "report.json");
      report.artifacts.push({name: "report.json", bytes});
      const serialized = `${JSON.stringify(report, null, 2)}\n`;
      await writeFile(file, serialized);
      bytes = Buffer.byteLength(serialized);
    }
    report.artifacts = report.artifacts.filter((item) => item.name !== "report.json");
    report.artifacts.push({name: "report.json", bytes});
    await reporter.write(structuredClone(report));
    await reporter.artifact("report.json", file);
    if (final) finalized = true;
  };
  const say = async (message) => { log(message); await mkdir(path.dirname(logFile), {recursive: true, mode: 0o700}); await writeFile(logFile, `[${now()}] ${message}\n`, {flag: "a"}); };
  const begin = async (id, message = "") => { if (finalized) return; if (id !== "cleanup") { if (timedOut) throw failure; if (signal?.aborted) throw signal.reason || new Error("Run cancelled"); } const row = stages.find((item) => item.id === id); row.status = "running"; row.started_at = now(); row.message = message; stageIndex = STAGE_IDS.indexOf(id); await reporter.stage(id, "running", message); await writeReport(); await say(`${id}: ${message}`); };
  const finish = async (id, status, message = "") => { if (finalized) return; const row = stages.find((item) => item.id === id); row.status = status; row.finished_at = now(); row.message = message; await reporter.stage(id, status, message); await writeReport(); await say(`${id}: ${status}${message ? ` — ${message}` : ""}`); };
  const addFailure = (stage, reason, kind) => report.failures.push({stage, reason, kind});
  const artifact = async (name, source) => { if (finalized) return; await reporter.artifact(name, source); report.artifacts = report.artifacts.filter((a) => a.name !== name); report.artifacts.push({name, bytes: (await stat(source)).size}); await writeReport(); };
  let rejectInterrupt;
  const interruptPromise = new Promise((_, reject) => { rejectInterrupt = reject; });
  const onAbort = () => { failure = signal?.reason || new Error("Run cancelled"); rejectInterrupt(failure); };
  const timer = setTimeout(() => { timedOut = true; failure = new Error(`Suite exceeded ${options.timeoutMinutes} minutes`); rejectInterrupt(failure); }, options.timeoutMinutes * 60_000);
  signal?.addEventListener("abort", onAbort, {once: true});
  await writeReport();
  const inner = (async () => {
    if (signal?.aborted) throw signal.reason || new Error("Run cancelled");
    const rev = spawnSync("git", ["rev-parse", "HEAD"], {cwd: repoRoot, encoding: "utf8"}); report.revision = rev.status === 0 ? rev.stdout.trim() : (env.FACTORY_REVISION || null);
    const token = env.GH_TOKEN || env.GITHUB_TOKEN;
    if (!token) throw new Error("GH_TOKEN or GITHUB_TOKEN is required for the live fixture repository.");
    if (!env.OPENCODE_GO_API_KEY) throw new Error("The OpenCode Go sign-in is not available to this run. The Factory Backend supplies it to the Testing Worker; the CLI needs OPENCODE_GO_API_KEY.");
    if (!existsSync(path.join(repoRoot, ".venv", "bin", "python"))) throw new Error("The Python environment is missing. Run `pnpm run dev` once from the repository root.");
    if (!existsSync(path.join(repoRoot, "dashboard/apps/web/node_modules/next"))) throw new Error("Dashboard dependencies are missing. Run `pnpm install` from the repository root.");
    const baseImage = env.FACTORY_AUTOMATION_BASE_IMAGE || "factory-automation-runtime:local";
    const image = spawnSync("docker", ["image", "inspect", "--format", "{{.Id}}", baseImage], {env, encoding: "utf8", timeout: 30_000});
    if (image.status !== 0) throw new Error(`Docker image ${baseImage} is missing. Build it with docker build --target runtime -t factory-automation-runtime:local -f sandboxes/automation-runtime/Dockerfile .`);
    const auth = {username: "factory-e2e", password: randomUUID()};
    await mkdir(dataDir, {recursive: true, mode: 0o700});
    const logsDir = await ensureLogsDirectory(path.join(dataDir, "e2e-logs"));
    const screenshotsDir = options.screenshots || path.join(dataDir, "screenshots");
    github = githubClient(token);
    await begin("prepare-fixture", `Preparing ${options.repo}`);
    const fixture = await github.ensureFixture(options.repo, {create: options.createFixture, reset: options.resetFixture}); mainShaBefore = fixture.mainSha;
    report.fixture = {repository: options.repo, main_before: mainShaBefore, created: Boolean(fixture.created)};
    await finish("prepare-fixture", "passed", `Fixture main ${mainShaBefore}`);
    await begin("create-issue", "Preparing live Issue");
    if (issueNumber) { const existing = await github.getIssue(options.repo, issueNumber); if (!existing || existing.state !== "open") throw new Error(`Issue #${issueNumber} is not an open Issue in ${options.repo}`); issueTitle = existing.title; issueUrl = existing.html_url; }
    else { const created = await github.createIssue(options.repo, {title: `[automation-e2e ${new Date().toISOString().replace(/\D/g, "").slice(0, 14)} ${randomUUID().slice(0, 4)}] Fix add() to return the sum`, body: issueBody()}); issueNumber = created.number; issueTitle = created.title; issueUrl = created.html_url; }
    report.issue = {number: issueNumber, url: issueUrl, title: issueTitle}; await finish("create-issue", "passed", `Issue #${issueNumber}`);
    await begin("start-services", "Starting isolated Factory services");
    const backendPort = options.backendPort || await freePort(); const backendUrl = `http://127.0.0.1:${backendPort}`;
    backend = startBackend({repoRoot, port: backendPort, dataDir, env, auth, logsDir}); processes.push(backend); await waitForHttp(`${backendUrl}/health`, {timeoutMs: 180_000, watch: processes}); const api = apiClient(backendUrl, auth);
    const openCode = await api.post("/api/opencode-admin/check"); if (openCode?.sign_in?.status !== "signed_in") throw new Error(`OpenCode Go is not signed in (${openCode?.sign_in?.status || "unknown"}).`);
    const catalog = await api.post("/api/github/repos/refresh"); if (!(catalog.repos || []).some((row) => row.full_name?.toLowerCase() === options.repo.toLowerCase())) throw new Error(`${options.repo} is not in the Repository Catalog for ${catalog.org}.`);
    const modelSelection = {provider: "opencode", sign_in_id: SIGN_IN, model: selection.model, options: {variant: selection.thoughtLevel}};
    await api.put("/api/automation-repository-settings", {repo: options.repo, branch: "main", dockerfile: "", required_tools: [{name: "python", command: ["python", "--version"], expected: "Python"}], required_checks: [CHECK_COMMAND], deadline_minutes: Math.max(30, options.timeoutMinutes), models: [modelSelection], orchestrator: modelSelection, subagent: modelSelection});
    await api.post("/api/automation-repository-settings/check", {repo: options.repo}); worker = startWorker({repoRoot, dataDir, env, auth, logsDir}); processes.push(worker); await finish("start-services", "passed", "Backend and worker started");
    await begin("runtime-ready", "Waiting for repository runtime preflight");
    const ready = await waitFor(async () => { const current = await api.get(`/api/automation-repository-settings?repo=${encodeURIComponent(options.repo)}`); return current?.settings?.readiness?.ready ? current : null; }, "the repository runtime to build and pass preflight", {timeoutMs: 15 * 60_000, intervalMs: 2_000, watch: processes});
    await finish("runtime-ready", "passed", ready.settings.readiness.detail);
    await begin("local-factory-ready", "Starting dashboard");
    const dashboardPort = options.dashboardPort || await freePort(); const dashboardUrl = `http://127.0.0.1:${dashboardPort}`; dashboard = startDashboard({repoRoot, port: dashboardPort, backendPort, dataDir, env, auth, logsDir}); processes.push(dashboard); await waitForHttp(`${dashboardUrl}/api/health`, {timeoutMs: 240_000, watch: processes}); await warmRoute(`${dashboardUrl}/automations?repo=${encodeURIComponent(options.repo)}`, auth); await warmRoute(`${dashboardUrl}/automations/issues/${issueNumber}?repo=${encodeURIComponent(options.repo)}`, auth); await finish("local-factory-ready", "passed", dashboardUrl);
    await begin("browser-journey", "Running Issues journey");
    const journey = await runJourney({baseUrl: dashboardUrl, auth, repo: options.repo, issueNumber, issueTitle, browserPath: options.browser, screenshotsDir, timeoutMs: options.timeoutMinutes * 60_000, api, selection, log: (m) => { void say(m); }, onBrowser: async (session) => { recording = await startScreencastRecording({session, outputPath: path.join(reportDir, "video.mp4"), ffmpegPath: options.ffmpeg || "ffmpeg", log}); return recording; }});
    report.review = {model: journey.session.model, recommendation: journey.session.findings?.recommendation, rounds: journey.session.rounds?.length ?? 0, browser_selection: journey.reviewSelection};
    implementation = journey.implementation; report.implementation = {id: implementation.id, status: implementation.status, orchestrator: implementation.orchestrator, subagent: implementation.subagent, branch: implementation.branch, pr_url: implementation.pr_url, pr_number: prNumber(implementation.pr_url), comment_url: implementation.comment_url, verification: implementation.verification, browser_selection: journey.implementationSelection, subagent_threads: (implementation.orchestration?.subtasks || []).filter((x) => x.status === "done").map((x) => ({thread_id: x.thread_id, provider: x.provider, model: x.model}))};
    await finish("browser-journey", "passed", "Issue review and implementation journey completed");
    report.recording = recording ? await recording.stop() : {status: "not_recorded", reason: "browser never started"};
    if (report.recording.status === "recorded") await artifact("video.mp4", path.join(reportDir, "video.mp4"));
    await begin("subagent-evidence", "Reading delegated-child evidence"); const selections = await readSubagentSelections({repoRoot, dataDir, runId: implementation.id}); report.implementation.t3_child_selections = selections.map((x) => ({providerInstanceId: x.providerInstanceId, modelSelection: x.modelSelection})); await finish("subagent-evidence", "passed", `${selections.length} child records`);
    await begin("publication-evidence", "Reading GitHub publication"); const comments = await github.listComments(options.repo, issueNumber); const pulls = await github.listOpenPulls(options.repo); const pull = await github.getPull(options.repo, prNumber(implementation.pr_url)); const files = await github.getPullFiles(options.repo, prNumber(implementation.pr_url)); await finish("publication-evidence", "passed", "Issue comment and pull request read");
    await begin("independent-check", "Verifying fixture and pull request contents"); const independent = await independentVerification(github, options.repo, pull.head.ref); report.independent_verification = {command: independent.command, base_exit: independent.baseExit, head_exit: independent.headExit}; const mainAfter = (await github.getRef(options.repo))?.object?.sha; report.fixture.main_after = mainAfter; await finish("independent-check", "passed", "Independent check completed");
    await begin("reload-evidence", "Evaluating browser and publication evidence"); report.reload = journey.reload; const evidence = evaluateEvidence({repo: options.repo, issueNumber, mainShaBefore, mainShaAfter: mainAfter, session: journey.session, run: implementation, pullRequests: pulls, pullRequest: pull, pullRequestFiles: files, comments, subagentSelections: selections, independent, reload: journey.reload, requiredCheck: CHECK_COMMAND}, selection);
    appendEvidenceFailures(report, evidence.failures, report.recording);
    await finish("reload-evidence", report.failures.length ? "failed" : "passed", report.failures.map((x) => x.reason).join("; ") || "All evidence criteria passed");
    for (const file of journey.screenshots) { const name = path.basename(file) === "issue-mobile.png" ? "screenshots/mobile.png" : (path.basename(file).includes("refreshed") ? "screenshots/desktop.png" : null); if (name) { const target = path.join(reportDir, name); await mkdir(path.dirname(target), {recursive: true}); await copyFile(file, target); await artifact(name, target); } }
    if (report.failures.length) { report.outcome = "failed"; throw new Error("Evidence assertions failed"); }
    report.outcome = "passed";
  })();
  inner.catch(() => {});
  try {
    await Promise.race([inner, interruptPromise]);
  } catch (error) {
    failure ||= error;
    // A setup check that fails before the first stage starts is still attributed to that stage as a failure.
    if (stageIndex < 0 && !signal?.aborted && !timedOut) {
      stageIndex = 0;
      stages[0].status = "running";
      stages[0].started_at = now();
    }
    const current = stages[stageIndex];
    if (current?.status === "running") await finish(current.id, "failed", error.message).catch(() => {});
    const reason = error.message || String(error);
    if (report.outcome !== "failed" && !report.failures.some((item) => item.reason === reason)) addFailure(current?.id || "prepare-fixture", reason, current?.id === "reload-evidence" ? "behavior" : "infrastructure");
    report.outcome = outcomeFor({timedOut, aborted: signal?.aborted, evidenceFailed: report.outcome === "failed"});
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
    // Stopping the services makes the in-flight waits fail fast; then wait, bounded, for the work to unwind.
    await stopProcess(dashboard).catch(() => {});
    await stopProcess(worker).catch(() => {});
    await stopProcess(backend).catch(() => {});
    if (backend || worker || dashboard) removeAutomationContainersUnder(dataDir);
    unwound = await Promise.race([
      inner.then(() => true, () => true),
      new Promise((resolve) => setTimeout(() => resolve(false), UNWIND_GRACE_MS)),
    ]);
    if (!unwound) {
      addFailure(stages[stageIndex]?.id || "prepare-fixture", `Suite work did not stop within ${UNWIND_GRACE_MS / 1000} seconds after its services were stopped`, "infrastructure");
    }
    if (recording) report.recording = await recording.stop();
    if (stageIndex < STAGE_IDS.indexOf("cleanup")) for (const row of stages.slice(stageIndex + 1, -1)) if (row.status === "pending") { row.status = "skipped"; row.finished_at = now(); row.message = "Stopped after an earlier failure"; await Promise.resolve(reporter.stage(row.id, "skipped", row.message)).catch(() => {}); }
    await begin("cleanup", "Stopping services and recording fixture cleanup").catch(() => {});
    if (report.outcome === "passed" && !options.keepArtifacts && github && issueNumber && implementation) {
      for (const [name, action] of [["pull_request", () => github.closePull(options.repo, prNumber(implementation.pr_url))], ["branch", () => github.deleteBranch(options.repo, implementation.branch)], ["issue", () => github.closeIssue(options.repo, issueNumber)]]) {
        try { await action(); report.cleanup.items.push({name, status: "completed"}); } catch (error) { report.cleanup.items.push({name, status: "failed", reason: error.message}); }
      }
      report.cleanup.status = report.cleanup.items.every((x) => x.status === "completed") ? "completed" : "partial";
    } else { report.cleanup.status = "retained"; report.cleanup.items = [{name: "fixture", status: "retained", issue_url: issueUrl, pull_request_url: implementation?.pr_url || null}]; }
    // The CLI keeps failed state for inspection (as before); the worker opts out and always removes temp state.
    // State is also kept when work might still be running, so nothing is deleted under a live process.
    const keep = options.keepData || (unwound && options.retainStateOnFailure !== false && report.outcome !== "passed");
    if (!keep && unwound) await rm(dataDir, {recursive: true, force: true, maxRetries: 3, retryDelay: 100}).catch(() => {});
    await finish("cleanup", report.cleanup.status === "completed" || report.cleanup.status === "retained" ? "passed" : "failed", report.cleanup.status).catch(() => {});
    report.finished_at = now(); report.duration_ms = Date.now() - started;
    report.artifacts = [];
    for (const name of ["video.mp4", "screenshots/desktop.png", "screenshots/mobile.png", "logs/harness.log"]) { const file = path.join(reportDir, name); try { report.artifacts.push({name, bytes: (await stat(file)).size}); } catch {} }
    await writeReport(true).catch((err) => log(`Could not write final report: ${err.message}`));
  }
  return {outcome: report.outcome, report, unwound};
}
