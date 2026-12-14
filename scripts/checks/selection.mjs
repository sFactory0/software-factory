// Chooses the on-demand checks that a change needs (ADR 0187 amendment, testing.md "Verify and report").
// A changed file selects every on-demand check that declares a path containing it. A file that no check claims selects
// the on-demand checks of its subsystem, because a shared module could reach any of them. A file that could change every
// check (SHARED_PATHS) selects them all. A file outside every subsystem is reported as unowned, so the author can judge
// whether the complete check is needed.
import {spawnSync} from "node:child_process";
import {SHARED_PATHS, SUBSYSTEM_ROOTS} from "./registry.mjs";

const startsWith = (file, pattern) => file.startsWith(pattern);

export const isShared = (file) => SHARED_PATHS.some((pattern) => startsWith(file, pattern));

export function subsystemOf(file) {
  return Object.keys(SUBSYSTEM_ROOTS).find((name) => SUBSYSTEM_ROOTS[name].some((root) => startsWith(file, root))) ?? null;
}

/**
 * The on-demand checks that the changed files need.
 * @returns {{selected: Map<string, string[]>, unowned: string[], shared: string[]}} the reasons each check id was chosen
 */
export function selectOnDemand(checks, files) {
  const onDemand = checks.filter((check) => check.tier === "ondemand");
  const selected = new Map();
  const unowned = [];
  const shared = [];
  const choose = (check, reason) => selected.set(check.id, [...(selected.get(check.id) ?? []), reason]);
  for (const file of files) {
    if (isShared(file)) {
      shared.push(file);
      for (const check of onDemand) choose(check, `${file} is shared by every check`);
      continue;
    }
    const owners = onDemand.filter((check) => (check.paths ?? []).some((pattern) => startsWith(file, pattern)));
    if (owners.length) {
      for (const check of owners) choose(check, file);
      continue;
    }
    const subsystem = subsystemOf(file);
    if (!subsystem) {
      unowned.push(file);
      continue;
    }
    for (const check of onDemand.filter((item) => item.subsystem === subsystem)) {
      choose(check, `${file} (no narrower section claims it)`);
    }
  }
  return {selected, unowned, shared};
}

const git = (cwd, args) => spawnSync("git", args, {cwd, encoding: "utf8"});
const lines = (text) => text.split("\n").map((line) => line.trim()).filter(Boolean);

/** `origin/main` when the remote branch exists, else the local `main`. */
export function defaultBase(repoRoot) {
  return git(repoRoot, ["rev-parse", "--verify", "-q", "origin/main"]).status === 0 ? "origin/main" : "main";
}

/** Every file this branch changes against `base`: committed, staged, unstaged and untracked (sorted, repository-relative). */
export function changedFiles(repoRoot, base) {
  const mergeBase = git(repoRoot, ["merge-base", "HEAD", base]);
  if (mergeBase.status !== 0) throw new Error(`Cannot find a merge base with ${base}. Pass --base <ref> to name the branch this change starts from.`);
  const tracked = git(repoRoot, ["diff", "--name-only", mergeBase.stdout.trim()]);
  const untracked = git(repoRoot, ["ls-files", "--others", "--exclude-standard"]);
  if (tracked.status !== 0 || untracked.status !== 0) throw new Error("git could not list the changed files.");
  return [...new Set([...lines(tracked.stdout), ...lines(untracked.stdout)])].sort();
}
