// Removes stale bytecode caches from a checkout before a full developer check run (ADR 0187 amendment 2026-12-28).
// A `__pycache__` directory outlives the module it was built from: after a sync removes that module, the cache can remain
// and keep its path on disk, so an assertion that a retired path is gone would fail on output no source produces. Only
// directories named `__pycache__` are removed, and a directory that held nothing else once they were gone is removed too.
// Dependency, virtual-environment, Git and cache directories (`node_modules`, and every dot-directory such as `.venv`,
// `.git` and `.cache`) are never entered.
import fs from "node:fs";
import path from "node:path";

const SKIPPED_DIRECTORY = "node_modules";

/** Repository-relative paths of the `__pycache__` directories removed under `root`, sorted. `root` itself is never removed. */
export function removeBytecodeCaches(root) {
  const removed = [];
  // Returns whether anything under `directory` was removed, so the caller can drop a directory the removal left empty.
  const visit = (directory) => {
    let changed = false;
    for (const entry of readEntries(directory)) {
      if (!entry.isDirectory() || entry.name.startsWith(".") || entry.name === SKIPPED_DIRECTORY) continue;
      const target = path.join(directory, entry.name);
      if (entry.name === "__pycache__") {
        fs.rmSync(target, {recursive: true, force: true});
        removed.push(path.relative(root, target).split(path.sep).join("/"));
        changed = true;
      } else if (visit(target)) {
        changed = true;
      }
    }
    if (changed && directory !== root && isEmptyDirectory(directory)) {
      try {
        fs.rmdirSync(directory);
        return true;
      } catch {
        return false;
      }
    }
    return changed;
  };
  visit(root);
  return removed.sort();
}

/** The entries of a directory; an unreadable directory is left alone and has none. */
function readEntries(directory) {
  try {
    return fs.readdirSync(directory, {withFileTypes: true});
  } catch {
    return [];
  }
}

function isEmptyDirectory(directory) {
  try {
    return fs.readdirSync(directory).length === 0;
  } catch {
    return false;
  }
}
