// Arguments and shared constants for the live automation end-to-end check.
import os from "node:os";
import path from "node:path";

export const MODEL = "opencode-go/deepseek-v4.1-flash";
export const REASONING = "max";
export const SIGN_IN = "opencode";
export const CHECK_COMMAND = ["python", "-m", "unittest", "-q"];
export const DEFAULT_TIMEOUT_MINUTES = 45;

export function defaultSelection() {
  return {model: MODEL, thoughtLevel: REASONING};
}

export function normalizeSelection(input) {
  const model = input?.model;
  const thoughtLevel = input?.thoughtLevel ?? input?.thought_level;
  if (typeof model !== "string" || !model.trim() || !/^[\w.\/-]+$/.test(model)) {
    throw new OptionError("Selection model must be a non-empty model id containing only letters, numbers, _, ., /, or -.");
  }
  if (typeof thoughtLevel !== "string" || !thoughtLevel.trim() || !/^[a-z]+$/.test(thoughtLevel)) {
    throw new OptionError("Selection thoughtLevel must be a non-empty lowercase alphabetic id.");
  }
  return {model, thoughtLevel};
}

const REPO = /^[\w.-]+\/[\w.-]+$/;

export class OptionError extends Error {}

function valueAfter(argv, index, flag) {
  const value = argv[index + 1];
  if (!value || value.startsWith("--")) throw new OptionError(`${flag} needs a value`);
  return value;
}

/**
 * @param {string[]} argv
 * @param {Record<string, string | undefined>} env
 */
export function parseOptions(argv, env = process.env) {
  const options = {
    browser: env.CHROME_PATH || "chromium",
    repo: env.AUTOMATION_E2E_REPO || "",
    issue: null,
    screenshots: null,
    dataDir: null,
    reportDir: null,
    timeoutMinutes: DEFAULT_TIMEOUT_MINUTES,
    keepData: false,
    keepArtifacts: false,
    createFixture: false,
    resetFixture: false,
    backendPort: null,
    dashboardPort: null,
    model: MODEL,
    thoughtLevel: REASONING,
    selection: defaultSelection(),
    help: false,
  };
  for (let index = 0; index < argv.length; index += 1) {
    const flag = argv[index];
    if (flag === "--") continue;
    if (flag === "--help" || flag === "-h") options.help = true;
    else if (flag === "--keep-data") options.keepData = true;
    else if (flag === "--keep-artifacts") options.keepArtifacts = true;
    else if (flag === "--create-fixture") options.createFixture = true;
    else if (flag === "--reset-fixture") options.resetFixture = true;
    else if (flag === "--browser") options.browser = valueAfter(argv, index++, flag);
    else if (flag === "--repo") options.repo = valueAfter(argv, index++, flag);
    else if (flag === "--model") options.model = valueAfter(argv, index++, flag);
    else if (flag === "--thought-level") options.thoughtLevel = valueAfter(argv, index++, flag);
    else if (flag === "--screenshots") options.screenshots = path.resolve(valueAfter(argv, index++, flag));
    else if (flag === "--data-dir") options.dataDir = path.resolve(valueAfter(argv, index++, flag));
    else if (flag === "--report-dir") options.reportDir = path.resolve(valueAfter(argv, index++, flag));
    else if (flag === "--issue") {
      const raw = valueAfter(argv, index++, flag);
      if (!/^\d+$/.test(raw) || Number(raw) < 1) throw new OptionError("--issue must be a positive number");
      options.issue = Number(raw);
    } else if (flag === "--timeout-minutes") {
      const raw = valueAfter(argv, index++, flag);
      if (!/^\d+$/.test(raw) || Number(raw) < 1 || Number(raw) > 180) {
        throw new OptionError("--timeout-minutes must be between 1 and 180");
      }
      options.timeoutMinutes = Number(raw);
    } else if (flag === "--backend-port" || flag === "--dashboard-port") {
      const raw = valueAfter(argv, index++, flag);
      if (!/^\d+$/.test(raw) || Number(raw) < 1 || Number(raw) > 65535) {
        throw new OptionError(`${flag} must be a TCP port`);
      }
      options[flag === "--backend-port" ? "backendPort" : "dashboardPort"] = Number(raw);
    } else {
      throw new OptionError(`Unknown option ${flag}. Use --help.`);
    }
  }
  if (!options.repo) {
    const org = env.GH_ORG_NAME || env.GH_ORG;
    if (!org) throw new OptionError("Set --repo owner/name or GH_ORG_NAME for the fixture repository.");
    options.repo = `${org}/automation-e2e-fixture`;
  }
  if (!REPO.test(options.repo)) throw new OptionError("--repo must be owner/name");
  options.selection = normalizeSelection({model: options.model, thoughtLevel: options.thoughtLevel});
  if (!options.dataDir) {
    options.dataDir = path.join(os.tmpdir(), `factory-automation-e2e-${process.pid}-${Date.now()}`);
  }
  if (!options.reportDir) options.reportDir = path.join(options.dataDir, "report");
  return options;
}

export function usage() {
  return `Usage: pnpm --dir dashboard/apps/web verify:automation-e2e -- [options]

Runs one live Issue journey through an isolated Local Factory:
refresh Issues, review the Issue with OpenCode Go · DeepSeek V4.1 Flash · max,
answer questions, implement with the same model for both roles, and require one
pull request, one completion comment, and passing repository checks.

Options:
  --browser <path>          Chromium executable (default: $CHROME_PATH or chromium)
  --repo <owner/name>       Reusable fixture repository
                            (default: $GH_ORG_NAME/automation-e2e-fixture)
  --issue <number>          Reuse an open Issue instead of creating one
  --model <id>              OpenCode model id (default: ${MODEL})
  --thought-level <id>      Thought level (default: ${REASONING})
  --screenshots <dir>       Keep desktop/mobile screenshots
  --data-dir <dir>          Keep factory state at this path (default: temporary)
  --report-dir <dir>        Write the persistent test report and artifacts here
  --timeout-minutes <n>     Overall journey deadline (default: ${DEFAULT_TIMEOUT_MINUTES})
  --backend-port <port>     Backend port (default: a free port)
  --dashboard-port <port>   Dashboard port (default: a free port)
  --create-fixture          Create and seed the fixture repository if it is missing
  --reset-fixture           Restore the fixture's canonical main branch
  --keep-data               Keep the isolated Local Factory state
  --keep-artifacts          Leave the Issue, pull request, and branch on GitHub
  --help                    Show this help

Required environment:
  GH_TOKEN or GITHUB_TOKEN  GitHub access for the fixture repository
  OPENCODE_GO_API_KEY       Verified OpenCode Go sign-in for live inference

Prerequisites: Docker, the factory automation base image, a Chromium executable,
and dependencies installed from the repository root.`;
}
