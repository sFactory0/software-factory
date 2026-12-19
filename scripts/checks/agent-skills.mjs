// Validates repository agent-skill Markdown (ADR 0187 amendment "Agent-instruction Markdown").
// Every `.agents/skills/<name>/SKILL.md` declares frontmatter with `name` equal to its directory and a non-empty
// `description`; `disable-model-invocation`, when declared, is `true` or `false`. Relative Markdown links in skill
// Markdown resolve to repository paths. Fenced code blocks are examples and skipped, as are third-party files under a
// `references/` directory.
import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";

const FRONTMATTER = /^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/;
const FIELD = /^([A-Za-z][A-Za-z0-9-]*):\s*(.*)$/;
const LINK = /!?\[[^\]]*\]\(([^)\s]+)(?:\s+["'][^"']*["'])?\)/g;
const EXTERNAL = /^(?:[A-Za-z][A-Za-z0-9+.-]*:|#)/;

function markdownFiles(directory) {
  if (!fs.existsSync(directory)) return [];
  const found = [];
  for (const entry of fs.readdirSync(directory, {withFileTypes: true}).sort((a, b) => a.name.localeCompare(b.name))) {
    const absolute = path.join(directory, entry.name);
    if (entry.isDirectory()) found.push(...markdownFiles(absolute));
    else if (entry.isFile() && entry.name.endsWith(".md")) found.push(absolute);
  }
  return found;
}

function stripFencedCode(text) {
  return text.replace(/^[ \t]*```[^\n]*\n[\s\S]*?^[ \t]*```[ \t]*$/gm, "");
}

function frontmatterFields(text) {
  const match = FRONTMATTER.exec(text);
  if (!match) return null;
  const lines = match[1].split(/\r?\n/);
  const fields = new Map();
  for (let index = 0; index < lines.length; index += 1) {
    const field = FIELD.exec(lines[index]);
    if (!field) continue;
    const key = field[1];
    const first = field[2].trim();
    if (["|", ">", "|-", ">-", "|+", ">+"].includes(first)) {
      const parts = [];
      while (index + 1 < lines.length && (/^\s+/.test(lines[index + 1]) || lines[index + 1].trim() === "")) {
        index += 1;
        if (lines[index].trim()) parts.push(lines[index].trim());
      }
      fields.set(key, parts.join(" "));
    } else {
      fields.set(key, first.replace(/^["']|["']$/g, ""));
    }
  }
  return fields;
}

/**
 * Validates the repository's agent skills. Returns `{errors, skills, files}` where `errors` names every invalid skill
 * file and the rule it breaks; an empty list means the files pass.
 */
export function validateAgentSkills(repoRoot) {
  const root = path.resolve(repoRoot);
  const skillsRoot = path.join(root, ".agents", "skills");
  const errors = [];
  if (!fs.existsSync(skillsRoot)) {
    return {errors: [".agents/skills: directory is missing"], skills: 0, files: 0};
  }
  const skillDirectories = fs.readdirSync(skillsRoot, {withFileTypes: true})
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name)
    .sort();
  for (const name of skillDirectories) {
    const skillFile = path.join(skillsRoot, name, "SKILL.md");
    const relative = path.relative(root, skillFile).split(path.sep).join("/");
    if (!fs.existsSync(skillFile)) {
      errors.push(`${relative}: missing SKILL.md for skill directory ${name}`);
      continue;
    }
    const fields = frontmatterFields(fs.readFileSync(skillFile, "utf8"));
    if (!fields) {
      errors.push(`${relative}: missing YAML frontmatter`);
      continue;
    }
    if (fields.get("name") !== name) {
      errors.push(`${relative}: frontmatter name must be ${name}, not ${fields.get("name") ?? "(missing)"}`);
    }
    if (!fields.get("description")) {
      errors.push(`${relative}: frontmatter description is missing or empty`);
    }
    if (fields.has("disable-model-invocation") && !["true", "false"].includes(fields.get("disable-model-invocation"))) {
      errors.push(`${relative}: disable-model-invocation must be true or false`);
    }
  }
  const files = markdownFiles(skillsRoot).filter((file) => !path.relative(root, file).split(path.sep).includes("references"));
  for (const file of files) {
    const relative = path.relative(root, file).split(path.sep).join("/");
    const text = stripFencedCode(fs.readFileSync(file, "utf8"));
    for (const match of text.matchAll(LINK)) {
      let target = match[1].trim();
      if (!target || EXTERNAL.test(target)) continue;
      if (target.startsWith("<") && target.endsWith(">")) target = target.slice(1, -1);
      target = target.split("#")[0].split("?")[0];
      if (!target) continue;
      let resolved;
      try {
        resolved = path.resolve(path.dirname(file), decodeURIComponent(target));
      } catch {
        errors.push(`${relative}: invalid link target ${match[1]}`);
        continue;
      }
      if (resolved !== root && !resolved.startsWith(`${root}${path.sep}`)) {
        errors.push(`${relative}: link escapes the repository: ${match[1]}`);
      } else if (!fs.existsSync(resolved)) {
        errors.push(`${relative}: broken relative link: ${match[1]}`);
      }
    }
  }
  return {errors, skills: skillDirectories.length, files: files.length};
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  const result = validateAgentSkills(process.argv[2] ?? ".");
  if (result.errors.length) {
    for (const error of result.errors) console.error(error);
    process.exitCode = 1;
  } else {
    console.log(`Agent skill files valid (${result.skills} skills, ${result.files} Markdown files)`);
  }
}
