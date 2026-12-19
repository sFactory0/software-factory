// Tests for the lightweight agent-skill check (ADR 0187 amendment "Agent-instruction Markdown").
import {test} from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {fileURLToPath} from "node:url";
import {validateAgentSkills} from "./agent-skills.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");

function withRepo(files, run) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "agent-skills-"));
  try {
    for (const [file, text] of Object.entries(files)) {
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

test("the repository's agent skills pass the check", () => {
  const result = validateAgentSkills(repoRoot);
  assert.deepEqual(result.errors, []);
  assert.ok(result.skills > 20);
  assert.ok(result.files > result.skills);
});
