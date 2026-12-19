import {describe, expect, it} from "vitest";
import {MODEL, REASONING, defaultSelection, normalizeSelection, parseOptions} from "../scripts/automation-e2e/config.mjs";
import {evaluateEvidence} from "../scripts/automation-e2e/evidence.mjs";

const repo = "org/fixture";
const session = {
  id: "session-1",
  repo,
  number: 3,
  state: "completed",
  model: {provider: "opencode", sign_in_id: "opencode", model: MODEL, options: {variant: REASONING}},
  findings: {recommendation: "valid", evidence: [{file: "calculator.py"}]},
};
const run = {
  id: "run-1",
  status: "completed",
  issue_authorized: true,
  source_session_id: "session-1",
  branch: "factory/automation-run-1",
  orchestrator: session.model,
  subagent: session.model,
  verification: [{command: ["python", "-m", "unittest", "-q"], exit_code: 0, source: "repository"}],
  comment_state: "commented",
  pr_url: `https://github.com/${repo}/pull/7`,
  comment_url: `https://github.com/${repo}/issues/3#issuecomment-9`,
  orchestration: {
    subtasks: [
      {status: "done", provider: "opencode", model: MODEL, thread_id: "thread-1", title: "Fix add()"},
    ],
  },
};
const evidence = {
  repo,
  issueNumber: 3,
  mainShaBefore: "main-before",
  mainShaAfter: "main-before",
  session,
  run,
  pullRequests: [{state: "open", head: {ref: run.branch}}],
  pullRequest: {state: "open", base: {ref: "main"}, head: {ref: run.branch}},
  pullRequestFiles: [
    {filename: "calculator.py", patch: "@@\n-    return left - right\n+    return left + right"},
  ],
  comments: [{
    body: `<!-- software-factory-completion:issue=${repo}#3;run=${run.id} -->\n` +
      `Pull request: ${run.pr_url}\nRefs #3\n- \`python -m unittest -q\` — passed`,
  }],
  subagentSelections: [{
    providerInstanceId: "opencode",
    modelSelection: {model: MODEL, options: [{id: "variant", value: REASONING}]},
  }],
  independent: {baseExit: 1, headExit: 0, headCalculator: "def add(left, right):\n    return left + right\n"},
  reload: {completed: true, pullRequestLink: true, commentLink: true},
  requiredCheck: ["python", "-m", "unittest", "-q"],
};

function clone() {
  return structuredClone(evidence);
}

describe("automation e2e options", () => {
  it("provides and normalizes the default and backend-shaped selections", () => {
    expect(defaultSelection()).toEqual({model: MODEL, thoughtLevel: REASONING});
    expect(normalizeSelection({model: "opencode-go/other-model", thoughtLevel: "high"})).toEqual({model: "opencode-go/other-model", thoughtLevel: "high"});
    expect(normalizeSelection({model: "opencode-go/other-model", thought_level: "high"})).toEqual({model: "opencode-go/other-model", thoughtLevel: "high"});
  });

  it("rejects missing, empty, and malformed selection values", () => {
    for (const value of [undefined, {}, {model: "", thoughtLevel: "max"}, {model: "bad model", thoughtLevel: "max"}]) {
      expect(() => normalizeSelection(value)).toThrow(/Selection model/);
    }
    for (const value of [{model: "model", thoughtLevel: ""}, {model: "model", thoughtLevel: "Max"}, {model: "model"}]) {
      expect(() => normalizeSelection(value)).toThrow(/Selection thoughtLevel/);
    }
  });

  it("defaults the fixture repository to the configured GitHub organization", () => {
    const options = parseOptions([], {GH_ORG_NAME: "acme", PATH: "/bin"});
    expect(options.repo).toBe("acme/automation-e2e-fixture");
    expect(options.timeoutMinutes).toBe(45);
    expect(options.browser).toBe("chromium");
    expect(options.dataDir).toContain("factory-automation-e2e-");
  });

  it("requires a repository when the organization is not configured", () => {
    expect(() => parseOptions([], {})).toThrow(/GH_ORG_NAME/);
  });

  it("rejects the retired GH_ORG alias as the configured organization", () => {
    expect(() => parseOptions([], {GH_ORG: "acme"})).toThrow(/GH_ORG_NAME/);
  });

  it("accepts the separator pnpm passes to npm scripts", () => {
    const options = parseOptions(["--", "--timeout-minutes", "12"], {GH_ORG_NAME: "acme"});
    expect(options.timeoutMinutes).toBe(12);
  });

  it("accepts model and thought-level CLI overrides", () => {
    const options = parseOptions(["--repo", "acme/fixture", "--model", "opencode-go/other-model", "--thought-level", "high"], {});
    expect(options.selection).toEqual({model: "opencode-go/other-model", thoughtLevel: "high"});
  });

  it("rejects malformed repository, issue, and timeout values", () => {
    expect(() => parseOptions(["--repo", "not-a-repo"], {})).toThrow(/owner\/name/);
    expect(() => parseOptions(["--issue", "0"], {})).toThrow(/positive number/);
    expect(() => parseOptions(["--timeout-minutes", "181"], {})).toThrow(/between 1 and 180/);
    expect(() => parseOptions(["--unknown"], {})).toThrow(/Unknown option/);
  });
});

describe("automation e2e pass criteria", () => {
  it("accepts one completed live journey with one fixed pull request and comment", () => {
    expect(evaluateEvidence(clone())).toEqual({ok: true, failures: []});
  });

  it("checks the delegated child and run against the supplied selection", () => {
    const value = clone();
    const selected = {model: "opencode-go/other-model", thoughtLevel: "high"};
    value.session.model.model = selected.model;
    value.session.model.options.variant = selected.thoughtLevel;
    value.run.orchestrator.model = selected.model;
    value.run.orchestrator.options.variant = selected.thoughtLevel;
    value.run.subagent.model = selected.model;
    value.run.subagent.options.variant = selected.thoughtLevel;
    value.run.orchestration.subtasks[0].model = selected.model;
    value.subagentSelections[0].modelSelection.model = selected.model;
    value.subagentSelections[0].modelSelection.options[0].value = selected.thoughtLevel;
    expect(evaluateEvidence(value, selected)).toEqual({ok: true, failures: []});

    value.run.orchestration.subtasks[0].model = MODEL;
    const failed = evaluateEvidence(value, selected);
    expect(failed.ok).toBe(false);
    expect(failed.failures).toContain("No real T3 subagent completed with the selected model");
  });

  it("rejects a run without a completed delegated subagent", () => {
    const value = clone();
    value.run.orchestration.subtasks = [];
    expect(evaluateEvidence(value).failures).toContain("No real T3 subagent completed with the selected model");
  });

  it("rejects a delegated child that did not record the max variant", () => {
    const value = clone();
    value.subagentSelections[0].modelSelection.options = [{id: "variant", value: "high"}];
    expect(evaluateEvidence(value).failures).toContain(
      "A delegated T3 child did not record opencode-go/deepseek-v4.1-flash at max in T3 state",
    );
  });

  it("rejects a pull request that contains Python bytecode", () => {
    const value = clone();
    value.pullRequestFiles.push({filename: "__pycache__/calculator.cpython-312.pyc", patch: ""});
    expect(evaluateEvidence(value).failures).toContain(
      "The pull request should change only calculator.py; changed __pycache__/calculator.cpython-312.pyc, calculator.py",
    );
    expect(evaluateEvidence(value).failures).toContain("The pull request contains Python bytecode");
  });

  it("rejects an agent-reported check instead of the repository declaration", () => {
    const value = clone();
    value.run.verification[0].source = "agent";
    expect(evaluateEvidence(value).failures).toContain(
      "A required check was not sourced from repository settings",
    );
  });

  it("rejects a changed fixture main branch", () => {
    const value = clone();
    value.mainShaAfter = "main-after";
    expect(evaluateEvidence(value).failures).toContain("The fixture main branch changed during the run");
  });

  it("rejects a reload that loses the publication links", () => {
    const value = clone();
    value.reload.commentLink = false;
    expect(evaluateEvidence(value).failures).toContain(
      "Reloading the Issue page did not restore the completed publication",
    );
  });

  it("rejects a base branch that already passes the independent check", () => {
    const value = clone();
    value.independent.baseExit = 0;
    expect(evaluateEvidence(value).failures).toContain(
      "The fixture main branch did not fail the independent unittest check",
    );
  });
});
