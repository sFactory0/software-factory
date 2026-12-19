// The reference graph of repository files (ADR 0187 amendment, "Affected checks"). Each scanned file refers to the keys
// it names: a dotted Python module name (one per directory it can be imported from), a repository path, or a directory
// `dir/`. A changed file reaches every file that refers to one of its keys, and the files those reach in turn.
//
// The scanner reads text, so each kind of reference is a best effort, and each limit is stated here:
//   - Python `import` and `from ... import`, absolute or relative, with parenthesised lists. `from pkg import name` also
//     refers to `pkg.name`, in case that is a submodule.
//   - Dotted module names in string literals that name a module of the repository (monkeypatch and importlib targets).
//   - Repository paths in string literals and in `/` or `join` chains of literals, including chains rooted at module-level
//     path variables such as `ROOT = Path(__file__).resolve().parents[2]` (a single-segment directory literal resolves to
//     the repository only when the chain is rooted at such a variable, so `web / "scripts"` does not name `scripts/`).
//     Production references contribute exact files and modules only: a rooted production directory literal never emits
//     a directory key that could fan out through a package. Tests and their support files still name directories.
//   - Node `import`, `export ... from` and `import()` specifiers that start with `.`, and path literals as for Python.
//   - Each Python test refers to the conftest.py files above it, which pytest applies to it.
//   - Declared reads (registry.mjs DECLARED_READS) for reads that no literal shows, such as a walk of the whole tree.
//   - Explicit dependencies (registry.mjs EXPLICIT_DEPENDENCIES): exact existing repository paths a test depends on
//     that no scanned literal or import shows. They link into the scanned graph, so they count as specific; declared
//     reads remain separate and never suppress conservative widening (ADR 0187 amendment 2026-12-19).
import fs from "node:fs";
import path from "node:path";

const SCANNED_PYTHON = /^sandboxes\/.*\.py$/;
const SCANNED_NODE = /^scripts\/.*\.mjs$/;
const PYTHON_TEST = /(?:^|\/)(?:test_[^/]*|[^/]*_test)\.py$/;
const NODE_TEST = /^scripts\/.*\.test\.mjs$/;
const isTestFile = (file) => PYTHON_TEST.test(file) || NODE_TEST.test(file);
const isTestSide = (file) => isTestFile(file) || file.startsWith("sandboxes/tests/") || /(?:^|\/)conftest\.py$/.test(file);
const STRING = /(["'])((?:\\.|(?!\1)[^\\\n])*)\1/g;
const TOKEN = /(["'])((?:\\.|(?!\1)[^\\\n])*)\1|(\/|,)|([^\s"'\/,]+)/g;
const STATEMENT = /^\s*(?:from\s+(\.*)([\w.]*)\s+import\s+(.*)|import\s+(.*))$/;
const ASSIGNMENT = /^([A-Za-z_]\w*)\s*=\s*(.+)$/;
const DOTTED = /^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+$/;
const NAME_LIST_ITEM = /^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*$/;
const NODE_SPECIFIER = /\bfrom\s*["']([^"'\n]+)["']|\bimport\s*\(?\s*["']([^"'\n]+)["']/g;
const STRING_LITERAL_ONLY = /^[\w.\[\]()/,:'" -]+$/;

const stripComment = (line) => line.replace(/#.*$/, "");
const opensList = (text) => (text.includes("(") && !text.includes(")")) || /\\\s*$/.test(text);
const directoryOf = (file) => (path.posix.dirname(file) === "." ? "" : path.posix.dirname(file));

/** The directories above `dir`, from the repository root (`""`) down to `dir` itself. */
export function ancestorsOf(dir) {
  const found = [""];
  let current = "";
  for (const part of dir.split("/").filter(Boolean)) {
    current = current ? `${current}/${part}` : part;
    found.push(current);
  }
  return found;
}

/** The dotted names a Python file is imported by: one for each directory it can be a top-level module of. */
export function dottedNames(file) {
  const dir = directoryOf(file);
  const base = path.posix.basename(file, ".py");
  const names = [];
  for (const root of ancestorsOf(dir)) {
    const relative = dir === root ? "" : dir.slice(root ? root.length + 1 : 0);
    const parts = relative ? relative.split("/") : [];
    if (base !== "__init__") parts.push(base);
    if (parts.length) names.push(parts.join("."));
  }
  return names;
}

/** The import statements of a Python file: `{from, level, module, names}`. `import a.b as c` gives names ["a.b"]. */
export function pythonImports(text, {topLevelOnly = false} = {}) {
  const lines = text.split("\n");
  const statements = [];
  for (let index = 0; index < lines.length; index += 1) {
    if (topLevelOnly && /^\s/.test(lines[index])) continue;
    const match = STATEMENT.exec(stripComment(lines[index]));
    if (!match) continue;
    const isFrom = match[3] !== undefined;
    let rest = isFrom ? match[3] : match[4];
    while (opensList(rest) && index + 1 < lines.length) {
      index += 1;
      rest += ` ${stripComment(lines[index])}`;
    }
    const names = rest
      .replace(/[()\\]/g, " ")
      .split(",")
      .map((item) => item.trim().split(/\s+as\s+/)[0])
      .filter((item) => NAME_LIST_ITEM.test(item));
    statements.push({from: isFrom, level: isFrom ? match[1].length : 0, module: isFrom ? match[2] : "", names});
  }
  return statements;
}

function normalizeRepoPath(value) {
  const normal = path.posix.normalize(value);
  if (normal === ".." || normal.startsWith("../") || path.posix.isAbsolute(normal)) return null;
  return normal === "." ? "" : normal;
}

/** The directory `Path(__file__).parents[level]` names for a file in `file`, or null when it is above the root. */
function parentsDir(file, level) {
  const parts = file.split("/");
  const keep = parts.length - 1 - level;
  if (keep < 0) return null;
  return parts.slice(0, keep).join("/");
}

/**
 * Module-level variables that hold repository paths. Each value is repository-relative (`""` is the repository root).
 * `Path(__file__).resolve().parents[N]` resolves from the file's own location; a suffix chain or another path variable
 * extends it. The map is intentionally simple: only plain assignments whose right-hand side is path-shaped.
 */
export function pathVariables(file, text) {
  const vars = new Map();
  for (let pass = 0; pass < 2; pass += 1) {
    for (const raw of text.split("\n")) {
      const match = ASSIGNMENT.exec(stripComment(raw));
      if (!match) continue;
      const name = match[1];
      const rhs = match[2].trim();
      if (!STRING_LITERAL_ONLY.test(rhs)) continue;
      let base = null;
      let fromFile = false;
      if (/__file__|import\.meta\.url|fileURLToPath/.test(rhs)) {
        const parents = /\.parents\[\s*(\d+)\s*\]/.exec(rhs);
        base = parents ? parentsDir(file, Number(parents[1])) : /\.parent\b/.test(rhs) ? parentsDir(file, 0) : null;
        fromFile = true;
      } else {
        for (const word of rhs.matchAll(/\b([A-Za-z_]\w*)\b/g)) {
          if (vars.has(word[1])) {
            base = vars.get(word[1]);
            break;
          }
        }
      }
      if (base === null) continue;
      const literals = [...rhs.matchAll(STRING)].map((item) => item[2]).filter((value) => !value.includes("://") && !value.includes("@"));
      const suffix = literals.join("/");
      // A variable derived from another path variable must be a plain alias or a literal suffix chain, not a dynamic
      // expression such as `ROOT / name` whose runtime value the scanner cannot know.
      if (!fromFile && !suffix && !/^[A-Za-z_]\w*$/.test(rhs)) continue;
      const resolved = normalizeRepoPath(base && suffix ? `${base}/${suffix}` : suffix || base);
      if (resolved !== null) vars.set(name, resolved);
    }
  }
  return vars;
}

/**
 * The repository-path candidates of one line of code. Strings joined by `/` or `,` (the arguments of `join`) become one
 * candidate; standalone slash-containing strings stay candidates. A chain rooted at a known path variable carries that
 * base, and a single-segment directory candidate is marked with `rootHint` when the chain starts at a repository root
 * variable, so it is not confused with an unrelated directory such as `web / "scripts"`.
 */
export function pathLiterals(line, vars = new Map()) {
  const tokens = [...line.matchAll(TOKEN)].map((match) => {
    if (match[1] !== undefined) return {lit: match[2], at: match.index};
    if (match[3] !== undefined) return {sep: match[3], at: match.index};
    return {other: match[4], at: match.index};
  });
  const found = [];
  const rootContext = (index) => {
    const previous = tokens[index - 1]?.sep ? tokens[index - 2] : tokens[index - 1];
    if (previous?.other !== undefined) {
      const word = previous.other.match(/([A-Za-z_]\w*)$/)?.[1];
      if (word && vars.has(word)) return {rootHint: true, base: vars.get(word)};
    }
    if (/__file__|import\.meta\.url|fileURLToPath/.test(line)) return {rootHint: true, base: null};
    return {rootHint: false, base: null};
  };
  tokens.forEach((token, index) => {
    if (token.lit === undefined || token.lit === "") return;
    const joinCall = /join\s*\([^)]*$/.test(line.slice(0, token.at));
    const slashNeighbor = (tokens[index - 1]?.sep === "/" && tokens[index - 2]?.lit !== undefined) || (tokens[index + 1]?.sep === "/" && tokens[index + 2]?.lit !== undefined);
    const commaNeighbor = (tokens[index - 1]?.sep === "," && tokens[index - 2]?.lit !== undefined) || (tokens[index + 1]?.sep === "," && tokens[index + 2]?.lit !== undefined);
    let end = index;
    let joined = token.lit;
    while (tokens[end + 1]?.sep !== undefined && tokens[end + 2]?.lit !== undefined) {
      const sep = tokens[end + 1].sep;
      if (sep !== "/" && !(sep === "," && joinCall)) break;
      joined += `/${tokens[end + 2].lit}`;
      end += 2;
    }
    const context = rootContext(index);
    if (joined !== token.lit) found.push({value: joined, slashy: true, ...context});
    else if (!slashNeighbor && !(joinCall && commaNeighbor)) {
      found.push({value: token.lit, slashy: token.lit.includes("/") || token.lit.endsWith("/") || tokens[index - 1]?.sep === "/", ...context});
    }
  });
  return found;
}

/** The keys a path literal names: a file, or (only for test/support files) a directory with its trailing slash. */
function pathKeys(candidate, dir, ctx, directories) {
  const trailing = candidate.value.endsWith("/");
  const clean = candidate.value.replace(/\/+$/, "");
  const keys = [];
  if (!clean || clean.split("/").some((part) => part === "." || part === "..")) return keys;
  const add = (joined, rootRelative) => {
    const value = normalizeRepoPath(joined);
    if (!value) return;
    if (!trailing && ctx.fileSet.has(value)) keys.push(value);
    if (!directories) return;
    const mayBeDirectory = candidate.slashy || trailing;
    if (mayBeDirectory && ctx.dirSet.has(value) && (!rootRelative || candidate.value.includes("/") || candidate.rootHint)) keys.push(`${value}/`);
  };
  if (candidate.base !== null && candidate.base !== undefined) {
    add(candidate.base ? `${candidate.base}/${clean}` : clean, true);
    return keys;
  }
  add(clean, true);
  if (dir) add(`${dir}/${clean}`, false);
  return keys;
}

/** The dotted names that a relative import of `level` dots resolves to, under each import root above the file's directory. */
function relativeBases(dir, level, module) {
  const bases = [];
  // A package cannot be rooted at the module's own directory: `from . import x` names a sibling, never a top-level `x`.
  for (const root of ancestorsOf(dir).slice(0, -1)) {
    const relative = dir === root ? "" : dir.slice(root ? root.length + 1 : 0);
    const parts = relative ? relative.split("/") : [];
    if (!parts.length || level - 1 > parts.length) continue;
    const kept = parts.slice(0, parts.length - (level - 1));
    if (!kept.length) continue;
    bases.push([...kept, ...(module ? [module] : [])].join("."));
  }
  return bases;
}

/** The longest dotted prefix of `value` that names a Python module of the repository, or null. */
function longestModule(value, moduleNames) {
  const parts = value.split(".");
  for (let count = parts.length; count >= 1; count -= 1) {
    const candidate = parts.slice(0, count).join(".");
    if (moduleNames.has(candidate)) return candidate;
  }
  return null;
}

function pathReferences(file, text, ctx, vars) {
  const refs = new Set();
  const dir = directoryOf(file);
  const testSide = isTestSide(file);
  for (const line of text.split("\n")) {
    for (const candidate of pathLiterals(line, vars)) {
      const rooted = candidate.base !== null && candidate.base !== undefined;
      // Raw strings in production code (for example an API path "sandboxes/" or a deployment file list) are not
      // repository dependencies by themselves. Tests and their support files may name repository paths directly.
      if (!testSide && !rooted) continue;
      for (const key of pathKeys(candidate, dir, ctx, testSide)) refs.add(key);
    }
    for (const [name, value] of vars) {
      if (!value || !new RegExp(`\\b${name}\\s*\\.(?:rglob|glob|iterdir|walk|read_text|read_bytes)\\s*\\(`).test(line)) continue;
      if (ctx.dirSet.has(value)) {
        if (testSide) refs.add(`${value}/`);
      } else if (ctx.fileSet.has(value)) refs.add(value);
    }
  }
  return refs;
}

function pythonReferences(file, text, ctx) {
  const refs = pathReferences(file, text, ctx, pathVariables(file, text));
  const dir = directoryOf(file);
  const testSide = isTestSide(file);
  // Imports refer to the exact modules they name, not to every enclosing package's `__init__.py`; otherwise one
  // re-exporting package would make every submodule consumer depend on every sibling. A changed `__init__.py`
  // widens its subsystem in selection instead. Production modules keep their top-level imports so a lazy CLI
  // dispatch inside a function does not make the whole CLI depend on every command module.
  for (const statement of pythonImports(text, {topLevelOnly: !testSide})) {
    if (!statement.from) {
      for (const name of statement.names) if (name) refs.add(name);
      continue;
    }
    const bases = statement.level ? relativeBases(dir, statement.level, statement.module) : [statement.module];
    for (const base of bases) {
      if (base) refs.add(base);
      for (const name of statement.names) if (name) refs.add(base ? `${base}.${name}` : name);
    }
  }
  if (!testSide) return refs;
  for (const line of text.split("\n")) {
    for (const match of line.matchAll(STRING)) {
      const value = match[2].split(":")[0];
      const known = DOTTED.test(value) ? longestModule(value, ctx.moduleNames) : null;
      // A single-word module prefix such as `server` in the filename "server.log" is not a module target; require a
      // package-qualified name (`sandbox.server.call`) so file-like strings do not link unrelated modules.
      if (known && known.includes(".") && !ctx.fileExtensions.has(value.split(".").pop().toLowerCase())) refs.add(known);
    }
  }
  return refs;
}

function nodeReferences(file, text, ctx) {
  const refs = pathReferences(file, text, ctx, pathVariables(file, text));
  const dir = directoryOf(file);
  for (const match of text.matchAll(NODE_SPECIFIER)) {
    const specifier = match[1] ?? match[2];
    if (!specifier.startsWith(".")) continue;
    const base = path.posix.normalize(path.posix.join(dir, specifier));
    for (const candidate of [base, `${base}.mjs`, `${base}.js`, `${base}/index.mjs`]) {
      if (ctx.fileSet.has(candidate)) refs.add(candidate);
    }
  }
  return refs;
}

/** Expands a declared-read pattern: `.` is the whole repository, `dir/` is a prefix, `*` and `**` are globs. */
export function readMatcher(pattern) {
  if (pattern === ".") return () => true;
  if (pattern.endsWith("/")) return (file) => file.startsWith(pattern);
  if (!/[*?]/.test(pattern)) return (file) => file === pattern;
  const escaped = pattern
    .split(/(\*\*\/|\*\*|\*|\?)/)
    .map((part) => {
      if (part === "**/") return "(?:.*/)?";
      if (part === "**") return ".*";
      if (part === "*") return "[^/]*";
      if (part === "?") return "[^/]";
      return part.replace(/[.+^${}()|[\]\\]/g, "\\$&");
    })
    .join("");
  const regex = new RegExp(`^${escaped}$`);
  return (file) => regex.test(file);
}

/**
 * The graph over `files` (repository-relative, including deleted files that git still lists, so a reference to a deleted
 * file still links). `declaredReads` are `{test, reads}` pairs; a read of "." is the whole repository.
 * `explicitDependencies` are `{test, paths}` pairs of exact file paths that link as specific scanned references.
 * `reachFrom` follows every edge; `specificReachFrom` follows only scanned references, not declared reads.
 * @returns {{reachFrom: Function, specificReachFrom: Function}}
 */
export function buildReferenceGraph({repoRoot, files, declaredReads = [], explicitDependencies = []}) {
  const fileSet = new Set(files);
  const dirSet = new Set(files.flatMap((file) => ancestorsOf(directoryOf(file)).filter(Boolean)));
  const readable = files.filter((file) => (SCANNED_PYTHON.test(file) || SCANNED_NODE.test(file)) && fs.existsSync(path.join(repoRoot, file)));
  const pythonFiles = readable.filter((file) => file.endsWith(".py"));
  const fileExtensions = new Set([...fileSet].map((file) => path.posix.extname(file).slice(1).toLowerCase()).filter(Boolean));
  const ctx = {fileSet, dirSet, fileExtensions, moduleNames: new Set(pythonFiles.flatMap(dottedNames))};
  const scannedImporters = new Map();
  const declaredImporters = new Map();
  const linkInto = (map, key, file) => {
    if (key === file) return;
    if (!map.has(key)) map.set(key, new Set());
    map.get(key).add(file);
  };
  const link = (key, file) => linkInto(scannedImporters, key, file);
  const linkDeclared = (key, file) => linkInto(declaredImporters, key, file);
  for (const file of readable) {
    const text = fs.readFileSync(path.join(repoRoot, file), "utf8");
    const refs = file.endsWith(".py") ? pythonReferences(file, text, ctx) : nodeReferences(file, text, ctx);
    for (const key of refs) link(key, file);
  }
  // pytest applies every conftest.py above a test, so each such test refers to them.
  for (const file of pythonFiles.filter((item) => PYTHON_TEST.test(item))) {
    for (const dir of ancestorsOf(directoryOf(file))) {
      const conftest = dir ? `${dir}/conftest.py` : "conftest.py";
      if (fileSet.has(conftest)) link(conftest, file);
    }
  }
  for (const {test, reads} of declaredReads) {
    for (const pattern of reads) {
      const matches = readMatcher(pattern);
      if (pattern === ".") {
        linkDeclared("", test);
        continue;
      }
      for (const file of files) if (matches(file)) linkDeclared(file, test);
    }
  }
  // Explicit dependencies are exact paths that no import or literal shows. They link into the scanned graph, so a
  // changed code file they name has a specific dependent test and does not widen (ADR 0187 amendment 2026-12-19).
  for (const {test, paths} of explicitDependencies) {
    for (const dependency of paths) link(dependency, test);
  }

  const keyCache = new Map();
  const childKeyCache = new Map();
  const moduleKeys = (file) => {
    if (!childKeyCache.has(file)) {
      const keys = new Set([file]);
      if (file.endsWith(".py")) for (const name of dottedNames(file)) keys.add(name);
      // A test depends on its conftest when the conftest itself changes, but a module imported by conftest does not
      // become a dependency of every test through it: conftest pulls in broad fixtures such as the state store.
      if (path.posix.basename(file) === "conftest.py") keys.clear();
      childKeyCache.set(file, keys);
    }
    return childKeyCache.get(file);
  };
  // The keys a changed file is named by: its own path, every directory above it, the whole-repository key, and its
  // module names. Reached dependents propagate only through their own path and module names, never through an ancestor
  // directory: a test living under `sandboxes/` does not make every file that reads `sandboxes/` depend on that test.
  const keysOf = (file) => {
    if (!keyCache.has(file)) {
      const keys = new Set(["", file, ...moduleKeys(file)]);
      for (const dir of ancestorsOf(directoryOf(file)).filter(Boolean)) keys.add(`${dir}/`);
      keyCache.set(file, keys);
    }
    return keyCache.get(file);
  };
  const traverse = (changed, maps, {directories}) => {
    const via = new Map();
    const queue = [changed];
    const seen = new Set(queue);
    const allowed = (key) => directories || (key !== "" && !key.endsWith("/"));
    for (let head = 0; head < queue.length; head += 1) {
      for (const key of head === 0 ? keysOf(queue[head]) : moduleKeys(queue[head])) {
        if (!allowed(key)) continue;
        for (const map of maps) {
          for (const importer of map.get(key) ?? []) {
            if (seen.has(importer)) continue;
            seen.add(importer);
            via.set(importer, queue[head]);
            queue.push(importer);
          }
        }
      }
    }
    return {reached: queue.slice(1), via};
  };
  return {
    reachFrom: (changed) => traverse(changed, [scannedImporters, declaredImporters], {directories: true}),
    specificReachFrom: (changed) => traverse(changed, [scannedImporters], {directories: false}),
  };
}

/** The chain of files from `root` to `target` through the `via` map that reachFrom returned: root first, target last. */
export function chainFrom(via, root, target) {
  const chain = [target];
  for (let current = target; via.has(current); ) {
    current = via.get(current);
    chain.unshift(current);
  }
  return chain.length && chain[0] === root ? chain : [root, ...chain];
}
