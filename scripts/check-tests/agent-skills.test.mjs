// Tests for the lightweight agent-skill check (ADR 0187 amendment "Agent-instruction Markdown").
import {test} from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
import {validateAgentSkills} from "../checks/agent-skills.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");

// The other inputs the check reads, empty, so a case states only the files it is about.
const BASE_FILES = {
  "app-template/skills.json": JSON.stringify({skills: [], factorySkills: [], agentDocs: []}),
  "app-template/skills-starter/AGENTS.md": "# Agents\n",
  "sandboxes/shared/skills/contract.json": "{}\n",
};

function withRepo(files, run) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "agent-skills-"));
  try {
    for (const [file, text] of Object.entries({...BASE_FILES, ...files})) {
      const absolute = path.join(root, file);
      fs.mkdirSync(path.dirname(absolute), {recursive: true});
      fs.writeFileSync(absolute, text);
    }
    return run(root);
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
  }
}

test("valid skill frontmatter and relative links pass, including block descriptions and support files", () => {
  withRepo(
    {
      ".agents/skills/example/SKILL.md": "---\nname: example\ndescription: >\n  A valid example.\ndisable-model-invocation: true\n---\n\nSee [guide](guide.md) and [outside](../other/SKILL.md#part).\n",
      ".agents/skills/example/agents/openai.yaml": "policy:\n  allow_implicit_invocation: false\n",
      ".agents/skills/example/guide.md": "# Guide\n\nBack to [skill](SKILL.md).\n",
      ".agents/skills/other/SKILL.md": "---\nname: other\ndescription: Other skill.\n---\n\nBody.\n",
    },
    (root) => {
      const result = validateAgentSkills(root);
      assert.deepEqual(result.errors, []);
      assert.equal(result.skills, 2);
      assert.equal(result.files, 3);
    },
  );
});

test("missing frontmatter, mismatched names, empty descriptions and broken links are named", () => {
  withRepo(
    {
      ".agents/skills/broken/SKILL.md": "---\nname: wrong\ndescription:\ndisable-model-invocation: maybe\n---\n\n[missing](nope.md) [outside](../../../../escape.md)\n",
      ".agents/skills/no-frontmatter/SKILL.md": "# No frontmatter\n",
      ".agents/skills/no-skill/guide.md": "# No SKILL.md\n",
    },
    (root) => {
      const {errors} = validateAgentSkills(root);
      assert.ok(errors.some((line) => line.includes("frontmatter name must be broken")));
      assert.ok(errors.some((line) => line.includes("description is missing or empty")));
      assert.ok(errors.some((line) => line.includes("disable-model-invocation must be true or false")));
      assert.ok(errors.some((line) => line.includes("broken relative link: nope.md")));
      assert.ok(errors.some((line) => line.includes("link escapes the repository: ../../../../escape.md")));
      assert.ok(errors.some((line) => line.includes("missing YAML frontmatter")));
      assert.ok(errors.some((line) => line.includes("missing SKILL.md for skill directory no-skill")));
    },
  );
});

test("fenced examples and third-party reference files are not checked as links", () => {
  withRepo(
    {
      ".agents/skills/example/SKILL.md": "---\nname: example\ndescription: Example.\n---\n\n```markdown\n[template](not-a-real-link)\n```\n\n[real](guide.md)\n",
      ".agents/skills/example/guide.md": "# Guide\n",
      ".agents/skills/example/references/api.md": "[external](/docs/sdk/py/latest/App)\n",
    },
    (root) => {
      assert.deepEqual(validateAgentSkills(root).errors, []);
    },
  );
});

const skill = (name, body = "Body.\n", extra = "") => `---\nname: ${name}\ndescription: ${name} skill.\n${extra}---\n\n${body}`;
const USER_ONLY = "disable-model-invocation: true\n";
const CODEX_USER_ONLY = "interface:\n  display_name: \"Ship\"\npolicy:\n  allow_implicit_invocation: false\n";

test("Claude and Codex invocation settings that agree pass, in both skill roots", () => {
  withRepo(
    {
      ".agents/skills/ship/SKILL.md": skill("ship", "Body.\n", USER_ONLY),
      ".agents/skills/ship/agents/openai.yaml": CODEX_USER_ONLY,
      ".agents/skills/open/SKILL.md": skill("open"),
      ".agents/skills/open/agents/openai.yaml": "policy:\n  allow_implicit_invocation: true\n",
      "sandboxes/shared/skills/boot/SKILL.md": skill("boot", "Body.\n", USER_ONLY),
      "sandboxes/shared/skills/boot/agents/openai.yaml": CODEX_USER_ONLY,
    },
    (root) => {
      const result = validateAgentSkills(root);
      assert.deepEqual(result.errors, []);
      assert.deepEqual(result.userOnly, ["boot", "ship"]);
    },
  );
});

test("Claude and Codex invocation settings that disagree are named", () => {
  withRepo(
    {
      ".agents/skills/claude-only/SKILL.md": skill("claude-only", "Body.\n", USER_ONLY),
      ".agents/skills/codex-only/SKILL.md": skill("codex-only"),
      ".agents/skills/codex-only/agents/openai.yaml": CODEX_USER_ONLY,
      ".agents/skills/misplaced/SKILL.md": skill("misplaced"),
      ".agents/skills/misplaced/agents/openai.yaml": "interface:\n  allow_implicit_invocation: false\n",
      "sandboxes/shared/skills/boot/SKILL.md": skill("boot", "Body.\n", USER_ONLY),
    },
    (root) => {
      const {errors} = validateAgentSkills(root);
      assert.equal(errors.length, 4, errors.join("\n"));
      assert.ok(errors.some((line) => line.startsWith(".agents/skills/claude-only/SKILL.md: disable-model-invocation: true needs")));
      assert.ok(errors.some((line) => line.startsWith(".agents/skills/codex-only/SKILL.md: agents/openai.yaml forbids")));
      assert.ok(errors.some((line) => line.startsWith(".agents/skills/misplaced/agents/openai.yaml: declare")));
      assert.ok(errors.some((line) => line.startsWith("sandboxes/shared/skills/boot/SKILL.md: disable-model-invocation")));
    },
  );
});

const shipIsUserOnly = (body) => ({
  ".agents/skills/ship/SKILL.md": skill("ship", "Invoke `ship` as `$ship`.\n", USER_ONLY),
  ".agents/skills/ship/agents/openai.yaml": CODEX_USER_ONLY,
  ".agents/skills/plan-it/SKILL.md": skill("plan-it", body),
});

test("an instruction to invoke a user-only skill is named with its line", () => {
  for (const body of [
    "Invoke `ship` with the branch.\n",
    "Then use the `ship` skill.\n",
    "Run $ship when the checks pass.\n",
    "Call [`ship`](../ship/SKILL.md) after review.\n",
    "When done, invoke [the delivery skill](../ship/SKILL.md).\n",
    "Finish by using\n[ship](../ship/SKILL.md) steps 1-4.\n",
    "Call the Skill tool once, for \"ship\".\n",
    "Ask the operator, then run `ship`.\n",
  ]) {
    withRepo(shipIsUserOnly(body), (root) => {
      const {errors} = validateAgentSkills(root);
      assert.equal(errors.length, 1, `${body} -> ${errors.join("\n")}`);
      assert.match(errors[0], /^\.agents\/skills\/plan-it\/SKILL\.md:\d+: tells the agent to invoke the user-only skill ship;/);
    });
  }
});

test("naming a user-only skill, following its file and the operator running it pass", () => {
  for (const body of [
    "Read and follow [`ship`](../ship/SKILL.md).\n",
    "The operator runs `ship`; the `ship` skill merges.\n",
    "The operator can run `ship` later.\n",
    "Never invoke `ship` on your own.\n",
    "Use `ship-status` to look, and use the shipment.\n",
    "```bash\nrun ship\n```\n",
  ]) {
    withRepo(shipIsUserOnly(body), (root) => {
      assert.deepEqual(validateAgentSkills(root).errors, [], body);
    });
  }
});

const shippedApp = (link) => ({
  "app-template/skills.json": JSON.stringify({skills: ["copied"], factorySkills: ["owned"], agentDocs: ["labels.md"]}),
  "app-template/skills-starter/AGENTS.md": "[labels](docs/agents/labels.md) and [skills](.agents/skills/)\n",
  "docs/agents/labels.md": `[link](${link})\n`,
  "docs/agents/unshipped.md": "# Not in the bundle\n",
  ".agents/skills/copied/SKILL.md": skill("copied", "[owned](../owned/SKILL.md)\n"),
  ".agents/skills/owned/SKILL.md": skill("owned", "[labels](../../../docs/agents/labels.md)\n"),
  ".agents/skills/local/SKILL.md": skill("local"),
});

test("links that stay inside the generated-app bundle pass", () => {
  for (const link of ["../../.agents/skills/owned/SKILL.md", "labels.md#part", "https://example.com/x"]) {
    withRepo(shippedApp(link), (root) => {
      const result = validateAgentSkills(root);
      assert.deepEqual(result.errors, []);
      assert.equal(result.bundleFiles, 4);
    });
  }
});

test("links to files the generated-app bundle does not carry are named, although the repository has them", () => {
  for (const link of ["unshipped.md", "../../.agents/skills/local/SKILL.md", "../../../outside.md"]) {
    withRepo(shippedApp(link), (root) => {
      const {errors} = validateAgentSkills(root);
      assert.ok(errors.includes(`docs/agents/labels.md: link does not resolve in the generated-app skill bundle: ${link}`), errors.join("\n"));
    });
  }
});

test("a manifest entry with nothing to copy is named", () => {
  withRepo({
    "app-template/skills.json": JSON.stringify({skills: ["gone"], agentDocs: ["gone.md"]}),
    ".agents/skills/here/SKILL.md": skill("here"),
  }, (root) => {
    assert.deepEqual(validateAgentSkills(root).errors, [
      "app-template/skills.json: .agents/skills/gone is missing",
      "app-template/skills.json: docs/agents/gone.md is missing",
    ]);
  });
});

test("sandbox skills link within their own directory or by URL", () => {
  const files = (link) => ({
    ".agents/skills/here/SKILL.md": skill("here"),
    "docs/guide.md": "# Guide\n",
    "sandboxes/shared/skills/a/SKILL.md": skill("a", `[x](${link})\n`),
    "sandboxes/shared/skills/b/SKILL.md": skill("b"),
  });
  for (const link of ["../b/SKILL.md", "https://github.com/example/repo/blob/main/docs/guide.md"]) {
    withRepo(files(link), (root) => assert.deepEqual(validateAgentSkills(root).errors, []));
  }
  withRepo(files("../../../../docs/guide.md"), (root) => {
    assert.deepEqual(validateAgentSkills(root).errors, [
      "sandboxes/shared/skills/a/SKILL.md: link does not resolve in sandboxes/shared/skills/: ../../../../docs/guide.md",
    ]);
  });
});

test("the repository's agent skills pass the check", () => {
  const result = validateAgentSkills(repoRoot);
  assert.deepEqual(result.errors, []);
  assert.ok(result.skills > 0);
  assert.ok(result.files > result.skills);
  assert.ok(result.userOnly.includes("save-changes"));
  assert.ok(result.bundleFiles > 0);
});

// save-changes owns the commit procedure's identity preflight and its stop rule (ADR 0066 decision 3, ADR 0243
// decision 3; issue #885). Each assertion pins one sentence the procedure must keep.
const IDENTITY_MESSAGE = "Git identity not set: save Git name and email in Factory Settings > Workspace > Host Defaults, then relaunch.";
// The explicit check: Git configuration (`user.name` and `user.email` both print a value) or the four GIT_* variables,
// each non-empty. It never uses `git var`, which accepts an identity git auto-detects from the host.
const EXPLICIT_IDENTITY_CHECK = '{ [ -n "$(git config --get user.name)" ] && [ -n "$(git config --get user.email)" ]; } || { [ -n "$GIT_AUTHOR_NAME" ] && [ -n "$GIT_AUTHOR_EMAIL" ] && [ -n "$GIT_COMMITTER_NAME" ] && [ -n "$GIT_COMMITTER_EMAIL" ]; }';

/** The Markdown of one numbered save-changes step, from its `N. **` line up to the next step's line. */
function saveChangesStep(text, number) {
  const start = text.indexOf(`\n${number}. **`);
  assert.notEqual(start, -1, `save-changes has no step ${number}`);
  const next = text.indexOf(`\n${number + 1}. **`, start + 1);
  return text.slice(start, next === -1 ? undefined : next);
}

test("save-changes requires an explicit Git identity before each commit and stops the chain after a failed commit", () => {
  const text = fs.readFileSync(path.join(repoRoot, ".agents", "skills", "save-changes", "SKILL.md"), "utf8");
  const commit = saveChangesStep(text, 1);
  assert.ok(commit.includes(EXPLICIT_IDENTITY_CHECK), "step 1 runs the explicit identity check");
  assert.ok(!commit.includes("git var"), "step 1 does not accept an identity git auto-detects");
  assert.ok(commit.includes("git auto-detects from the host never passes"), "step 1 says an auto-detected identity never passes");
  assert.ok(commit.includes("If it fails, report exactly this message and stop"), "step 1 reports the message and stops");
  assert.ok(commit.includes(`\`${IDENTITY_MESSAGE}\``), "step 1 names the exact identity message");
  assert.ok(commit.includes("Do not continue to any later step"), "step 1 stops at a failed preflight");
  assert.ok(commit.includes("A failed commit stops the procedure"), "step 1 stops at a failed commit");
  assert.ok(commit.includes("Never add `-c` or `GIT_*` overrides"), "step 1 forbids commit overrides");
  assert.ok(commit.includes("never invent an identity"), "step 1 forbids inventing an identity");
  assert.match(saveChangesStep(text, 2), /identity preflight/, "step 2's merge commit runs the preflight");
  assert.ok(
    saveChangesStep(text, 4).includes("only after a commit succeeded and the branch is ahead of `main`"),
    "step 4 pushes only after a commit succeeded",
  );
});
