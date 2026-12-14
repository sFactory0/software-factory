import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const landingDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../landing");
const html = fs.readFileSync(path.join(landingDir, "index.html"), "utf8");
const css = fs.readFileSync(path.join(landingDir, "styles.css"), "utf8");

const INSTALL_COMMAND =
  "curl -fsSL https://raw.githubusercontent.com/YoungMahesh/software-factory/main/installer/install.sh | bash";

const localReferences = [...html.matchAll(/\b(?:href|src)="([^"]*)"/g)]
  .map((match) => match[1])
  .filter((value) => value !== "" && !value.startsWith("#") && !value.startsWith("//"))
  .filter((value) => !/^[a-z][a-z0-9+.-]*:/i.test(value));

test("has exactly one top-level heading", () => {
  assert.equal((html.match(/<h1\b/gi) ?? []).length, 1);
  assert.equal((html.match(/<\/h1>/gi) ?? []).length, 1);
});

test("presents the Linux x64 install command", () => {
  assert.match(html, /Linux x64/);
  assert.ok(html.includes(INSTALL_COMMAND), "the one-line install command is missing or differs");
  assert.match(html, /<a\b[^>]*\bhref="#install"[^>]*>Install for Linux x64<\/a>/);
});

test("loads its stylesheet from the landing directory", () => {
  assert.match(html, /<link\b[^>]*\bhref="styles\.css"/);
  assert.ok(fs.existsSync(path.join(landingDir, "styles.css")));
});

test("every local href and src resolves inside landing/", () => {
  assert.ok(localReferences.length > 0, "expected local asset references");
  for (const reference of localReferences) {
    const relative = decodeURIComponent(reference.split(/[?#]/, 1)[0]);
    const resolved = path.resolve(landingDir, relative);
    assert.ok(
      resolved === landingDir || resolved.startsWith(`${landingDir}${path.sep}`),
      `${reference} escapes landing/`,
    );
    assert.ok(fs.existsSync(resolved), `${reference} does not exist`);
  }
});

test("is script-free and uses no plain-HTTP assets", () => {
  assert.doesNotMatch(html, /<script\b/i);
  assert.doesNotMatch(html, /http:\/\//i);
  assert.doesNotMatch(html, /<link\b[^>]*\bhref="(?:https?:)?\/\//i);
  assert.doesNotMatch(css, /@import\b|url\(\s*['"]?https?:/i);
});

test("provides the required section anchors", () => {
  for (const id of ["install", "features", "how-it-works"]) {
    assert.match(html, new RegExp(`\\bid="${id}"`), `missing #${id}`);
  }
});

test("keeps the deferred docs URL in one marked constant", () => {
  const docsLinks = [...html.matchAll(/<a\b([^>]*)>/g)]
    .filter((match) => /\bdata-docs-link\b/.test(match[1]))
    .map((match) => match[1].match(/\bhref="([^"]+)"/)?.[1])
    .filter(Boolean);
  assert.ok(docsLinks.length >= 2, "the hero and footer docs links must be marked");
  assert.equal(new Set(docsLinks).size, 1, "the marked docs links must share one URL");
  assert.equal(
    docsLinks[0],
    "https://github.com/YoungMahesh/software-factory/tree/main/docs",
    "the docs URL must default to the repository docs directory until a domain is decided",
  );
});
