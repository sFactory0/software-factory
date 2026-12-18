// The App Template release-tag helper (ADR 0187, amended 2026-12-18), exercised against real git repositories.
import {after, before, test} from "node:test";
import assert from "node:assert/strict";
import {execFileSync, spawnSync} from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {fileURLToPath, pathToFileURL} from "node:url";
import {ensureReleaseTags} from "./app-template-tags.mjs";

const helper = path.join(path.dirname(fileURLToPath(import.meta.url)), "app-template-tags.mjs");
// The release tag the sandbox suite reads, written out here rather than imported, so the test does not follow the helper.
const RELEASE_TAG = "app-template/web/v1.0.0";
const GIT_IDENTITY = {GIT_AUTHOR_NAME: "check", GIT_AUTHOR_EMAIL: "check@example.invalid", GIT_COMMITTER_NAME: "check", GIT_COMMITTER_EMAIL: "check@example.invalid"};

let root;
const saved = {};

before(() => {
  // A developer's global or system git configuration must not change what these repositories do.
  for (const name of ["GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM"]) saved[name] = process.env[name];
  process.env.GIT_CONFIG_GLOBAL = os.devNull;
  process.env.GIT_CONFIG_NOSYSTEM = "1";
  root = fs.mkdtempSync(path.join(os.tmpdir(), "app-template-tags-"));
});

after(() => {
  for (const [name, value] of Object.entries(saved)) {
    if (value === undefined) delete process.env[name];
    else process.env[name] = value;
  }
  fs.rmSync(root, {recursive: true, force: true});
});

function git(cwd, ...args) {
  return execFileSync("git", ["-C", cwd, ...args], {encoding: "utf8", env: {...process.env, ...GIT_IDENTITY}});
}

/** An origin whose release tags sit on its first commit, so a depth-1 clone of its second commit holds none of them. */
function makeOrigin(name, {tags = true} = {}) {
  const origin = path.join(root, name);
  fs.mkdirSync(origin);
  git(origin, "init", "--quiet");
  fs.writeFileSync(path.join(origin, "payload.txt"), "released\n");
  git(origin, "add", "payload.txt");
  git(origin, "commit", "--quiet", "-m", "release");
  if (tags) {
    git(origin, "tag", RELEASE_TAG);
    git(origin, "tag", "app-template/db/v1.0.0");
  }
  fs.writeFileSync(path.join(origin, "payload.txt"), "later\n");
  git(origin, "commit", "--quiet", "-am", "later");
  return origin;
}

/** A clone of the same depth a Development Sandbox uses, so it starts with none of the release tags. */
function shallowClone(origin, name) {
  const target = path.join(root, name);
  execFileSync("git", ["clone", "--quiet", "--depth", "1", "--single-branch", pathToFileURL(origin).href, target], {
    env: {...process.env},
  });
  return target;
}

function hasTag(clone, tag) {
  return spawnSync("git", ["-C", clone, "rev-parse", "--verify", "--quiet", `refs/tags/${tag}^{commit}`]).status === 0;
}

test("a shallow clone without the release tags fetches every app-template tag from origin", () => {
  const clone = shallowClone(makeOrigin("fetch-origin"), "fetch-clone");
  assert.equal(hasTag(clone, RELEASE_TAG), false, "the fixture must start without the release tag");
  const result = ensureReleaseTags(clone);
  assert.equal(result.ok, true, result.message);
  assert.equal(hasTag(clone, RELEASE_TAG), true);
  assert.equal(hasTag(clone, "app-template/db/v1.0.0"), true, "tags other than the release tag come too");
});

test("an origin that cannot be reached is tolerated when the release tag is already in the clone", () => {
  const clone = shallowClone(makeOrigin("offline-origin"), "offline-clone");
  assert.equal(ensureReleaseTags(clone).ok, true, "the first run fetches the tags while origin is reachable");
  git(clone, "remote", "set-url", "origin", path.join(root, "no-such-origin"));
  const result = ensureReleaseTags(clone);
  assert.equal(result.ok, true);
  assert.match(result.message, /could not be fetched .*using the App Template tags already in this clone/);
});

test("an origin that cannot be reached fails the check when the release tag is not in the clone", () => {
  const clone = shallowClone(makeOrigin("unreachable-origin"), "unreachable-clone");
  git(clone, "remote", "set-url", "origin", path.join(root, "no-such-origin"));
  const result = ensureReleaseTags(clone);
  assert.equal(result.ok, false);
  assert.match(result.message, /could not be fetched .* and app-template\/web\/v1\.0\.0 is not in this clone/);
});

test("an origin without the release tag fails the check instead of letting its tests skip", () => {
  const clone = shallowClone(makeOrigin("untagged-origin", {tags: false}), "untagged-clone");
  const result = ensureReleaseTags(clone);
  assert.equal(result.ok, false);
  assert.equal(result.message, `origin has no ${RELEASE_TAG} tag`);
});

test("the command line exits 0 when the tags are available and 1 when they are not", () => {
  const available = shallowClone(makeOrigin("cli-origin"), "cli-clone");
  const ok = spawnSync(process.execPath, [helper, available], {encoding: "utf8"});
  assert.equal(ok.status, 0, ok.stderr);
  assert.match(ok.stdout, /app-template\/web\/v1\.0\.0 is present/);

  const missing = shallowClone(makeOrigin("cli-untagged-origin", {tags: false}), "cli-untagged-clone");
  const failed = spawnSync(process.execPath, [helper, missing], {encoding: "utf8"});
  assert.equal(failed.status, 1);
  assert.match(failed.stderr, /origin has no app-template\/web\/v1\.0\.0 tag/);
});
