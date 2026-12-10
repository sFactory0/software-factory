#!/usr/bin/env node
// Live end-to-end check for the Factory Dashboard Issue automation journey.
import {spawnSync} from "node:child_process";
import {randomUUID} from "node:crypto";
import {mkdir, rm, writeFile} from "node:fs/promises";
import {existsSync} from "node:fs";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
import {CHECK_COMMAND, MODEL, REASONING, SIGN_IN, usage, parseOptions, OptionError} from "./automation-e2e/config.mjs";
import {
  apiClient,
  ensureLogsDirectory,
  freePort,
  startBackend,
  startDashboard,
  startWorker,
  stopProcess,
  waitFor,
  waitForHttp,
} from "./automation-e2e/factory.mjs";
import {githubClient, independentVerification, issueBody} from "./automation-e2e/github.mjs";
import {evaluateEvidence} from "./automation-e2e/evidence.mjs";
import {runJourney} from "./automation-e2e/journey.mjs";
import {readSubagentSelections} from "./automation-e2e/t3-state.mjs";

const repoRoot = fileURLToPath(new URL("../../../../", import.meta.url)).replace(/\/$/, "");
const stamp = () => new Date().toISOString().replace(/\D/g, "").slice(0, 14);

function say(message) {
  process.stdout.write(`[automation-e2e ${new Date().toISOString().slice(11, 19)}] ${message}\n`);
}

function prNumber(url) {
  const match = String(url || "").match(/\/pull\/(\d+)$/);
  if (!match) throw new Error(`No pull request number in ${url}`);
  return Number(match[1]);
}

function dockerImagePresent(image, env) {
  const result = spawnSync("docker", ["image", "inspect", "--format", "{{.Id}}", image], {
    env,
    encoding: "utf8",
    timeout: 30_000,
  });
  return result.status === 0;
}

function automationContainerIds() {
  const listed = spawnSync("docker", ["ps", "-aq", "--filter", "label=software-factory.automation-run"], {
    encoding: "utf8",
    timeout: 30_000,
  });
  return String(listed.stdout || "")
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

function containerStateSources(ids) {
  if (!ids.length) return [];
  const inspected = spawnSync("docker", ["inspect", "--format", "{{json .Mounts}}", ...ids], {
    encoding: "utf8",
    timeout: 30_000,
  });
  return String(inspected.stdout || "")
    .split("\n")
    .map((line) => {
      try {
        const mounts = JSON.parse(line);
        return mounts.find((mount) => mount.Destination === "/state")?.Source || "";
      } catch {
        return "";
      }
    });
}

function removeAutomationContainers(predicate) {
  const ids = automationContainerIds();
  const sources = containerStateSources(ids);
  const doomed = ids.filter((_, index) => predicate(sources[index], index));
  if (doomed.length) spawnSync("docker", ["rm", "-f", ...doomed], {encoding: "utf8", timeout: 60_000});
}

function removeStaleE2EContainers(dataDir) {
  const temporaryPrefix = path.join(os.tmpdir(), "factory-automation-e2e-");
  const staleRoot = (source) => {
    if (!source.startsWith(temporaryPrefix)) return null;
    const suffix = source.slice(temporaryPrefix.length).split(path.sep)[0];
    const root = `${temporaryPrefix}${suffix}`;
    return root !== dataDir && !existsSync(root) ? root : null;
  };
  removeAutomationContainers(
    (source) =>
      Boolean(source) &&
      (source.startsWith(`${dataDir}${path.sep}`) || Boolean(staleRoot(source))),
  );
}

async function run() {
  let options;
  try {
    options = parseOptions(process.argv.slice(2));
  } catch (error) {
    if (error instanceof OptionError) {
      process.stderr.write(`${error.message}\n\n${usage()}\n`);
      return 2;
    }
    throw error;
  }
  if (options.help) {
    process.stdout.write(`${usage()}\n`);
    return 0;
  }
  const env = process.env;
  const token = env.GH_TOKEN || env.GITHUB_TOKEN;
  if (!token) throw new Error("GH_TOKEN or GITHUB_TOKEN is required for the live fixture repository.");
  if (!env.OPENCODE_GO_API_KEY) throw new Error("OPENCODE_GO_API_KEY is required for live OpenCode Go inference.");
  if (!existsSync(path.join(repoRoot, ".venv", "bin", "python"))) {
    throw new Error("The Python environment is missing. Run `pnpm run dev` once from the repository root.");
  }
  if (!existsSync(path.join(repoRoot, "dashboard", "apps", "web", "node_modules", "next"))) {
    throw new Error("Dashboard dependencies are missing. Run `pnpm install` from the repository root.");
  }
  const baseImage = env.FACTORY_AUTOMATION_BASE_IMAGE || "factory-automation-runtime:local";
  if (!dockerImagePresent(baseImage, env)) {
    throw new Error(
      `Docker image ${baseImage} is missing. Build it with ` +
        "`docker build --target runtime -t factory-automation-runtime:local -f sandboxes/automation-runtime/Dockerfile .`.",
    );
  }

  const auth = {username: "factory-e2e", password: randomUUID()};
  const dataDir = path.resolve(options.dataDir);
  await mkdir(dataDir, {recursive: true, mode: 0o700});
  removeStaleE2EContainers(dataDir);
  const logsDir = await ensureLogsDirectory(path.join(dataDir, "e2e-logs"));
  const screenshotsDir = options.screenshots || path.join(dataDir, "screenshots");
  const timeoutMs = options.timeoutMinutes * 60_000;
  const github = githubClient(token);
  const processes = [];
  let backend;
  let worker;
  let dashboard;
  let implementation = null;
  let issueNumber = options.issue;
  let issueTitle = null;
  let issueUrl = null;
  let prUrl = null;
  let failure = null;

  try {
    say(`Preparing ${options.repo}`);
    const fixture = await github.ensureFixture(options.repo, {
      create: options.createFixture,
      reset: options.resetFixture,
    });
    const mainShaBefore = fixture.mainSha;
    say(`Fixture main is ${mainShaBefore.slice(0, 12)}`);

    if (issueNumber) {
      const existing = await github.getIssue(options.repo, issueNumber);
      if (!existing || existing.state !== "open") throw new Error(`Issue #${issueNumber} is not an open Issue in ${options.repo}`);
      issueTitle = existing.title;
      issueUrl = existing.html_url;
    } else {
      const created = await github.createIssue(options.repo, {
        title: `[automation-e2e ${stamp()} ${randomUUID().slice(0, 4)}] Fix add() to return the sum`,
        body: issueBody(),
      });
      issueNumber = created.number;
      issueTitle = created.title;
      issueUrl = created.html_url;
    }
    say(`Issue #${issueNumber}: ${issueTitle}`);

    const backendPort = options.backendPort || (await freePort());
    const backendUrl = `http://127.0.0.1:${backendPort}`;
    backend = startBackend({repoRoot, port: backendPort, dataDir, env, auth, logsDir});
    processes.push(backend);
    await waitForHttp(`${backendUrl}/health`, {timeoutMs: 180_000, watch: processes});
    const api = apiClient(backendUrl, auth);

    const openCode = await api.post("/api/opencode-admin/check");
    if (openCode?.sign_in?.status !== "signed_in") {
      throw new Error(`OpenCode Go is not signed in (${openCode?.sign_in?.status || "unknown"}).`);
    }
    const catalog = await api.post("/api/github/repos/refresh");
    if (!(catalog.repos || []).some((row) => row.full_name?.toLowerCase() === options.repo.toLowerCase())) {
      throw new Error(`${options.repo} is not in the Repository Catalog for ${catalog.org}.`);
    }

    const selection = {
      provider: "opencode",
      sign_in_id: SIGN_IN,
      model: MODEL,
      options: {variant: REASONING},
    };
    await api.put("/api/automation-repository-settings", {
      repo: options.repo,
      branch: "main",
      dockerfile: "",
      required_tools: [{name: "python", command: ["python", "--version"], expected: "Python"}],
      required_checks: [CHECK_COMMAND],
      deadline_minutes: Math.max(30, options.timeoutMinutes),
      models: [selection],
      orchestrator: selection,
      subagent: selection,
    });
    await api.post("/api/automation-repository-settings/check", {repo: options.repo});
    worker = startWorker({repoRoot, dataDir, env, auth, logsDir});
    processes.push(worker);
    const ready = await waitFor(
      async () => {
        const current = await api.get(`/api/automation-repository-settings?repo=${encodeURIComponent(options.repo)}`);
        return current?.settings?.readiness?.ready ? current : null;
      },
      "the repository runtime to build and pass preflight",
      {timeoutMs: 15 * 60_000, intervalMs: 2_000, watch: processes},
    );
    say(`Runtime ready: ${ready.settings.readiness.detail}`);

    const dashboardPort = options.dashboardPort || (await freePort());
    const dashboardUrl = `http://127.0.0.1:${dashboardPort}`;
    dashboard = startDashboard({repoRoot, port: dashboardPort, backendPort, dataDir, env, auth, logsDir});
    processes.push(dashboard);
    await waitForHttp(`${dashboardUrl}/api/health`, {timeoutMs: 240_000, watch: processes});
    say(`Local Factory is running at ${dashboardUrl}`);

    const journey = await runJourney({
      baseUrl: dashboardUrl,
      auth,
      repo: options.repo,
      issueNumber,
      issueTitle,
      browserPath: options.browser,
      screenshotsDir,
      timeoutMs,
      api,
      log: (message) => say(message),
    });
    const session = journey.session;
    implementation = journey.implementation;
    prUrl = implementation.pr_url;
    say(`Implementation ${implementation.status}; pull request ${prUrl}`);

    const subagentSelections = await readSubagentSelections({
      repoRoot,
      dataDir,
      runId: implementation.id,
    });
    const comments = await github.listComments(options.repo, issueNumber);
    const pullRequests = await github.listOpenPulls(options.repo);
    const pull = await github.getPull(options.repo, prNumber(prUrl));
    const pullRequestFiles = await github.getPullFiles(options.repo, prNumber(prUrl));
    const independent = await independentVerification(github, options.repo, pull.head.ref);
    const mainShaAfter = (await github.getRef(options.repo))?.object?.sha;
    if (mainShaAfter !== mainShaBefore) {
      throw new Error(`The fixture main branch changed from ${mainShaBefore} to ${mainShaAfter}.`);
    }

    const evidence = evaluateEvidence({
      repo: options.repo,
      issueNumber,
      mainShaBefore,
      mainShaAfter,
      session,
      run: implementation,
      pullRequests,
      pullRequest: pull,
      pullRequestFiles,
      comments,
      subagentSelections,
      independent,
      reload: journey.reload,
      requiredCheck: CHECK_COMMAND,
    });
    const report = {
      result: evidence.ok ? "passed" : "failed",
      repo: options.repo,
      issue: {number: issueNumber, url: issueUrl, title: issueTitle},
      fixtureMain: mainShaBefore,
      review: {
        model: session.model,
        recommendation: session.findings?.recommendation,
        rounds: session.rounds?.length ?? 0,
        browser_selection: journey.reviewSelection,
      },
      implementation: {
        id: implementation.id,
        status: implementation.status,
        orchestrator: implementation.orchestrator,
        subagent: implementation.subagent,
        branch: implementation.branch,
        pr_url: implementation.pr_url,
        pr_number: prNumber(implementation.pr_url),
        comment_url: implementation.comment_url,
        verification: implementation.verification,
        browser_selection: journey.implementationSelection,
        subagent_threads: (implementation.orchestration?.subtasks || [])
          .filter((row) => row.status === "done")
          .map((row) => ({thread_id: row.thread_id, provider: row.provider, model: row.model})),
        t3_child_selections: subagentSelections.map((row) => ({
          providerInstanceId: row.providerInstanceId,
          modelSelection: row.modelSelection,
        })),
      },
      independent_verification: {
        command: independent.command,
        base_exit: independent.baseExit,
        head_exit: independent.headExit,
      },
      reload: journey.reload,
      screenshots: journey.screenshots,
      data_dir: dataDir,
      logs: logsDir,
    };
    await writeFile(path.join(dataDir, "report.json"), `${JSON.stringify(report, null, 2)}\n`, "utf8");
    if (!evidence.ok) {
      failure = new Error(`Pass criteria were not met:\n- ${evidence.failures.join("\n- ")}`);
      report.failures = evidence.failures;
      process.stderr.write(`${JSON.stringify(report, null, 2)}\n`);
      return 1;
    }
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`);

    if (!options.keepArtifacts) {
      await github.closePull(options.repo, report.implementation.pr_number).catch((error) => say(`Could not close the pull request: ${error.message}`));
      await github.deleteBranch(options.repo, implementation.branch).catch((error) => say(`Could not delete the branch: ${error.message}`));
      await github.closeIssue(options.repo, issueNumber).catch((error) => say(`Could not close the Issue: ${error.message}`));
      say("Closed the test pull request, deleted its branch, and closed the test Issue");
    } else {
      say(`Kept the test Issue ${issueUrl} and pull request ${prUrl}`);
    }
    return 0;
  } catch (error) {
    failure = error;
    process.stderr.write(`Automation E2E failed: ${error.stack || error.message}\n`);
    if (issueUrl) process.stderr.write(`Issue: ${issueUrl}\n`);
    if (prUrl) process.stderr.write(`Pull request: ${prUrl}\n`);
    process.stderr.write(`Data: ${dataDir}\nLogs: ${logsDir}\nScreenshots: ${screenshotsDir}\n`);
    process.stderr.write("The retained state may contain staged Provider credentials; delete it after inspection.\n");
    return 1;
  } finally {
    await stopProcess(dashboard).catch(() => {});
    await stopProcess(worker).catch(() => {});
    await stopProcess(backend).catch(() => {});
    removeAutomationContainers((source) => Boolean(source) && source.startsWith(`${dataDir}${path.sep}`));
    if (!options.keepData && !failure) {
      await rm(dataDir, {recursive: true, force: true, maxRetries: 3, retryDelay: 100});
    } else {
      say(`Kept the Local Factory state at ${dataDir}`);
    }
  }
}

run()
  .then((code) => { process.exitCode = code; })
  .catch((error) => {
    process.stderr.write(`Automation E2E failed before setup completed: ${error.stack || error.message}\n`);
    process.exitCode = 1;
  });
