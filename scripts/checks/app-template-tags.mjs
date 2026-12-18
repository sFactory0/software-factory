// Makes the App Template release tags available to the sandbox suite before it runs (ADR 0187, amended 2026-12-18).
// Three of that suite's tests read the release tags and skip when one is missing, and a skip makes the check incomplete.
// A shallow clone, such as a fresh Development Sandbox, carries none of those tags. This fetches every `app-template/*`
// tag from origin, which keeps the set equal to origin's. When origin cannot be reached, the tags already in the clone
// are enough if they include the release tag the tests read. Otherwise the helper exits 1 and says why.
import {spawnSync} from "node:child_process";
import path from "node:path";
import {fileURLToPath} from "node:url";

/** The release tag the sandbox suite's tag-dependent tests read first. */
export const RELEASE_TAG = "app-template/web/v1.0.0";
const TAG_REFSPEC = "+refs/tags/app-template/*:refs/tags/app-template/*";

function git(repoRoot, args) {
  return spawnSync("git", ["-C", repoRoot, ...args], {
    encoding: "utf8",
    timeout: 120_000,
    env: {...process.env, GIT_TERMINAL_PROMPT: "0"},
  });
}

const hasReleaseTag = (repoRoot) =>
  git(repoRoot, ["rev-parse", "--verify", "--quiet", `refs/tags/${RELEASE_TAG}^{commit}`]).status === 0;

/** Fetches the App Template tags from origin. Returns null on success, or the line that says why it failed. */
function fetchFailure(repoRoot) {
  const result = git(repoRoot, ["fetch", "--quiet", "origin", TAG_REFSPEC]);
  if (result.status === 0) return null;
  const lines = `${result.error?.message ?? ""}\n${result.stderr ?? ""}`.split("\n").map((line) => line.trim()).filter(Boolean);
  return lines.find((line) => line.startsWith("fatal:")) ?? lines[0] ?? `git fetch exited ${result.status}`;
}

/**
 * Makes the release tags available in `repoRoot`. Returns `{ok, message}`; `ok` is false when the release tag cannot be
 * had, either because origin lacks it or because origin could not be reached and the clone does not hold it.
 */
export function ensureReleaseTags(repoRoot) {
  const failure = fetchFailure(repoRoot);
  if (failure === null) {
    return hasReleaseTag(repoRoot)
      ? {ok: true, message: `App Template release tags fetched from origin; ${RELEASE_TAG} is present`}
      : {ok: false, message: `origin has no ${RELEASE_TAG} tag`};
  }
  if (hasReleaseTag(repoRoot)) {
    return {ok: true, message: `origin could not be fetched (${failure}); using the App Template tags already in this clone`};
  }
  return {ok: false, message: `origin could not be fetched (${failure}) and ${RELEASE_TAG} is not in this clone`};
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) {
  const result = ensureReleaseTags(path.resolve(process.argv[2] ?? "."));
  if (result.ok) console.log(result.message);
  else console.error(result.message);
  process.exitCode = result.ok ? 0 : 1;
}
