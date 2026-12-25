// Validates agent-skill files (ADR 0187 amendment "Agent-instruction Markdown", amended by ADR 0243).
// Skills live in `.agents/skills/` (this repository) and `sandboxes/shared/skills/` (installed in sandboxes).
// - Frontmatter: `name` equals the directory, `description` is non-empty, `disable-model-invocation` is boolean.
// - Invocation parity: a skill is user-only for Claude (`disable-model-invocation: true`) exactly when it is user-only
//   for Codex (`agents/openai.yaml`, `policy.allow_implicit_invocation: false`).
// - No skill tells the agent to invoke a user-only skill (see `invocationErrors` for the rule and its limits).
// - Relative Markdown links resolve: in the repository, inside the skill bundle copied into generated apps (derived
//   from `app-template/skills.json`), and inside `sandboxes/shared/skills/`.
// Fenced code blocks are examples and skipped, as are third-party files under a `references/` directory.
import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";

const FRONTMATTER = /^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/;
const FIELD = /^([A-Za-z][A-Za-z0-9-]*):\s*(.*)$/;
const LINK = /!?\[[^\]]*\]\(([^)\s]+)(?:\s+["'][^"']*["'])?\)/g;
const EXTERNAL = /^(?:[A-Za-z][A-Za-z0-9+.-]*:|#)/;

const REPOSITORY_SKILLS = ".agents/skills";
const SANDBOX_SKILLS = "sandboxes/shared/skills";
const SKILL_ROOTS = [REPOSITORY_SKILLS, SANDBOX_SKILLS];
const APP_TEMPLATE_SKILLS = "app-template/skills.json";
const APP_TEMPLATE_STARTER = "app-template/skills-starter";
const AGENT_DOCS = "docs/agents";

/** Every file below `directory`, sorted, as absolute paths. */
function filesUnder(directory) {
  if (!fs.existsSync(directory)) return [];
  const found = [];
  for (const entry of fs.readdirSync(directory, {withFileTypes: true}).sort((a, b) => a.name.localeCompare(b.name))) {
    const absolute = path.join(directory, entry.name);
    if (entry.isDirectory()) found.push(...filesUnder(absolute));
    else if (entry.isFile()) found.push(absolute);
  }
  return found;
}

const posix = (file) => file.split(path.sep).join("/");

/** Blanks fenced code blocks, keeping their line breaks so later line numbers stay true. */
function stripFencedCode(text) {
  return text.replace(/^[ \t]*```[^\n]*\n[\s\S]*?^[ \t]*```[ \t]*$/gm, (block) => block.replace(/[^\n]/g, ""));
}

/** The relative link targets of a Markdown file, without query or fragment: `{written, target}`; invalid ones are null. */
function relativeLinks(text) {
  const links = [];
  for (const match of stripFencedCode(text).matchAll(LINK)) {
    let target = match[1].trim();
    if (!target || EXTERNAL.test(target)) continue;
    if (target.startsWith("<") && target.endsWith(">")) target = target.slice(1, -1);
    target = target.split("#")[0].split("?")[0];
    if (!target) continue;
    try {
      links.push({written: match[1], target: decodeURIComponent(target)});
    } catch {
      links.push({written: match[1], target: null});
    }
  }
  return links;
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

/** Codex's `policy.allow_implicit_invocation` from `agents/openai.yaml`: true by default, null when not a boolean. */
function codexAllowsImplicitInvocation(yaml) {
  const lines = yaml.split(/\r?\n/).filter((line) => !/^\s*#/.test(line));
  if (!lines.some((line) => line.includes("allow_implicit_invocation"))) return true;
  let inPolicy = false;
  for (const line of lines) {
    if (/^\S/.test(line)) inPolicy = /^policy:\s*(?:#.*)?$/.test(line);
    const value = inPolicy && /^\s+allow_implicit_invocation:\s*(true|false)\s*(?:#.*)?$/.exec(line);
    if (value) return value[1] === "true";
  }
  return null;
}

/** Validates each skill directory of one root and returns `{name, userOnly}` for the skills that could be read. */
function readSkills(root, skillRoot, errors) {
  const directory = path.join(root, skillRoot);
  if (!fs.existsSync(directory)) {
    errors.push(`${skillRoot}: directory is missing`);
    return [];
  }
  const names = fs.readdirSync(directory, {withFileTypes: true})
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name)
    .sort();
  return names.map((name) => {
    const relative = `${skillRoot}/${name}/SKILL.md`;
    const skillFile = path.join(root, relative);
    if (!fs.existsSync(skillFile)) {
      errors.push(`${relative}: missing SKILL.md for skill directory ${name}`);
      return {name, userOnly: false};
    }
    const fields = frontmatterFields(fs.readFileSync(skillFile, "utf8"));
    if (!fields) {
      errors.push(`${relative}: missing YAML frontmatter`);
      return {name, userOnly: false};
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
    const claudeUserOnly = fields.get("disable-model-invocation") === "true";
    const codexFile = path.join(directory, name, "agents", "openai.yaml");
    const implicit = fs.existsSync(codexFile) ? codexAllowsImplicitInvocation(fs.readFileSync(codexFile, "utf8")) : true;
    if (implicit === null) {
      errors.push(`${skillRoot}/${name}/agents/openai.yaml: declare allow_implicit_invocation as true or false under policy:`);
    } else if (claudeUserOnly && implicit) {
      errors.push(`${relative}: disable-model-invocation: true needs policy.allow_implicit_invocation: false in agents/openai.yaml`);
    } else if (!claudeUserOnly && !implicit) {
      errors.push(`${relative}: agents/openai.yaml forbids implicit invocation, so the frontmatter needs disable-model-invocation: true`);
    }
    return {name, userOnly: claudeUserOnly || implicit === false};
  });
}

/**
 * Finds text that tells the agent to invoke a user-only skill, which Claude refuses. The rule is lexical: one of
 * `invoke`, `call`, `use` or `run` (or its -ing form), at most a few determiners, then the skill's name or a link to
 * its SKILL.md; or the Skill tool with the name quoted. It ignores a skill's text about itself, a negated verb
 * ("never invoke …") and a verb whose stated actor is the operator or user. Name a user-only skill freely, or say
 * "read and follow <link>". It cannot see other phrasings ("delegate to …", "hand it to …", passive voice) or the
 * second skill of a list ("run `a` or `b`").
 */
function invocationErrors(relative, ownName, text, userOnly) {
  const errors = [];
  const body = stripFencedCode(text);
  for (const name of userOnly) {
    if (name === ownName) continue;
    const linked = `\\[[^\\]]*\\]\\([^)]*(?<![\\w-])${name}/SKILL\\.md[^)]*\\)`;
    const named = `[\\[\`$/]*${name}(?![\\w-])`;
    const patterns = [
      new RegExp(
        `\\b(?:invok(?:e|ing)|call(?:ing)?|us(?:e|ing)|run(?:ning)?)(?:\\s+(?:the|its|that|this|shared|skill)){0,3}\\s+(?:${linked}|${named})`,
        "gi",
      ),
      new RegExp(`\\bSkill tool\\b[^.]{0,80}?["'\`]${name}["'\`]`, "gi"),
    ];
    for (const pattern of patterns) {
      for (const match of body.matchAll(pattern)) {
        const before = body.slice(Math.max(0, match.index - 60), match.index);
        if (/\b(?:never|not|don't|cannot|can't)\s+(?:\w+\s+)?$/i.test(before)) continue;
        if (/\b(?:operator|user)(?:\s+(?:can|may|will|must|should|to|then|later))*\s+$/i.test(before)) continue;
        const line = body.slice(0, match.index).split("\n").length;
        errors.push(`${relative}:${line}: tells the agent to invoke the user-only skill ${name}; say "read and follow" its SKILL.md instead`);
      }
    }
  }
  return errors;
}

/** The skill bundle `create-app` copies into a generated app, as `{destination path: source path}`. */
function appBundle(root, errors) {
  const bundle = new Map();
  const add = (source, destination) => {
    const absolute = path.join(root, source);
    if (!fs.existsSync(absolute)) {
      errors.push(`${APP_TEMPLATE_SKILLS}: ${source} is missing`);
    } else if (fs.statSync(absolute).isDirectory()) {
      for (const file of filesUnder(absolute)) {
        bundle.set(path.posix.join(destination, posix(path.relative(absolute, file))), file);
      }
    } else {
      bundle.set(destination, absolute);
    }
  };
  let manifest;
  try {
    manifest = JSON.parse(fs.readFileSync(path.join(root, APP_TEMPLATE_SKILLS), "utf8"));
  } catch (error) {
    errors.push(`${APP_TEMPLATE_SKILLS}: cannot be read as JSON (${error.code ?? error.message})`);
    return bundle;
  }
  for (const name of [...(manifest.skills ?? []), ...(manifest.factorySkills ?? [])]) {
    add(`${REPOSITORY_SKILLS}/${name}`, `${REPOSITORY_SKILLS}/${name}`);
  }
  for (const doc of manifest.agentDocs ?? []) add(`${AGENT_DOCS}/${doc}`, `${AGENT_DOCS}/${doc}`);
  add(APP_TEMPLATE_STARTER, "");
  return bundle;
}

/** Links that leave a shipped bundle or point at a file it does not carry. `bundle` maps destination to source. */
function bundleLinkErrors(root, bundle, label) {
  const errors = [];
  const carried = [...bundle.keys()];
  for (const [destination, source] of bundle) {
    if (!destination.endsWith(".md")) continue;
    const relative = posix(path.relative(root, source));
    for (const {written, target} of relativeLinks(fs.readFileSync(source, "utf8"))) {
      const resolved = target === null ? null : path.posix.join(path.posix.dirname(destination), target).replace(/\/$/, "");
      const inside = resolved !== null && !target.startsWith("/") && resolved !== ".." && !resolved.startsWith("../");
      if (!inside || !(resolved === "." || bundle.has(resolved) || carried.some((file) => file.startsWith(`${resolved}/`)))) {
        errors.push(`${relative}: link does not resolve in ${label}: ${written}`);
      }
    }
  }
  return errors;
}

/**
 * Validates the repository's agent skills. Returns `{errors, skills, files, userOnly, bundleFiles}` where `errors`
 * names every invalid file and the rule it breaks; an empty list means the files pass.
 */
export function validateAgentSkills(repoRoot) {
  const root = path.resolve(repoRoot);
  const errors = [];
  const skills = SKILL_ROOTS.flatMap((skillRoot) => readSkills(root, skillRoot, errors).map((skill) => ({...skill, skillRoot})));
  const userOnly = [...new Set(skills.filter((skill) => skill.userOnly).map((skill) => skill.name))].sort();

  const files = SKILL_ROOTS.flatMap((skillRoot) => filesUnder(path.join(root, skillRoot)))
    .filter((file) => file.endsWith(".md") && !posix(path.relative(root, file)).split("/").includes("references"));
  for (const file of files) {
    const relative = posix(path.relative(root, file));
    const content = fs.readFileSync(file, "utf8");
    const skillRoot = SKILL_ROOTS.find((candidate) => relative.startsWith(`${candidate}/`));
    const ownName = relative.slice(skillRoot.length + 1).split("/")[0];
    errors.push(...invocationErrors(relative, ownName, content, userOnly));
    for (const {written, target} of relativeLinks(content)) {
      if (target === null) {
        errors.push(`${relative}: invalid link target ${written}`);
        continue;
      }
      const resolved = path.resolve(path.dirname(file), target);
      if (resolved !== root && !resolved.startsWith(`${root}${path.sep}`)) {
        errors.push(`${relative}: link escapes the repository: ${written}`);
      } else if (!fs.existsSync(resolved)) {
        errors.push(`${relative}: broken relative link: ${written}`);
      }
    }
  }

  const bundle = appBundle(root, errors);
  errors.push(...bundleLinkErrors(root, bundle, "the generated-app skill bundle"));
  const sandboxRoot = path.join(root, SANDBOX_SKILLS);
  const sandboxBundle = new Map(filesUnder(sandboxRoot).map((file) => [posix(path.relative(sandboxRoot, file)), file]));
  errors.push(...bundleLinkErrors(root, sandboxBundle, `${SANDBOX_SKILLS}/`));

  return {errors, skills: skills.length, files: files.length, userOnly, bundleFiles: bundle.size};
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
