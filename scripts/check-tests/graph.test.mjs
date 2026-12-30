// Graph-level checks for ADR 0187 amendment 2026-12-19: production directory literals do not fan out, while
// test/support directory literals and explicit exact-path dependencies behave as specific scanned references.
import {test} from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import {buildReferenceGraph} from "../checks/graph.mjs";

function makeRepo(files) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "check-graph-"));
  for (const [file, text] of Object.entries(files)) {
    const absolute = path.join(root, file);
    fs.mkdirSync(path.dirname(absolute), {recursive: true});
    fs.writeFileSync(absolute, text);
  }
  return root;
}

test("a production rooted directory literal emits no directory key, while a test directory literal does", () => {
  const files = {
    "sandboxes/scripts/setup.sh": "#!/bin/sh\n",
    "sandboxes/shared/image/_paths.py": 'from pathlib import Path\nREPO = Path(__file__).resolve().parents[2]\nSCRIPTS = REPO / "scripts"\n',
    "sandboxes/shared/image/_scan.py": 'from pathlib import Path\nREPO = Path(__file__).resolve().parents[2]\nSCRIPTS = REPO / "scripts"\nFOUND = list(SCRIPTS.rglob("*"))\n',
    "sandboxes/shared/image/__init__.py": "from ._paths import SCRIPTS\n",
    "sandboxes/tests/test_image_consumer.py": "from shared.image import SCRIPTS\n",
    "sandboxes/tests/test_scan_consumer.py": "from shared.image import _scan\n",
    "sandboxes/tests/test_tree_sweep.py": 'from pathlib import Path\nROOT = Path(__file__).resolve().parents[2]\nSCRIPTS = ROOT / "sandboxes/scripts"\n',
  };
  const root = makeRepo(files);
  try {
    const graph = buildReferenceGraph({
      repoRoot: root,
      files: Object.keys(files).sort(),
      declaredReads: [],
      explicitDependencies: [],
    });
    const reached = graph.reachFrom("sandboxes/scripts/setup.sh").reached;
    const specific = graph.specificReachFrom("sandboxes/scripts/setup.sh").reached;
    assert.ok(reached.includes("sandboxes/tests/test_tree_sweep.py"), "test-side directory literal reaches its directory");
    assert.ok(!reached.includes("sandboxes/shared/image/_paths.py"), "production directory literal emits no directory key");
    assert.ok(!reached.includes("sandboxes/shared/image/_scan.py"), "production directory scan emits no directory key");
    assert.ok(!reached.includes("sandboxes/tests/test_image_consumer.py"), "production directory literal must not fan out");
    assert.ok(!reached.includes("sandboxes/tests/test_scan_consumer.py"), "production directory scan must not fan out");
    assert.ok(!specific.includes("sandboxes/tests/test_image_consumer.py"), "production directory literal must not be specific");
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
  }
});

test("explicit exact-path dependencies link as specific scanned references, unlike declared reads", () => {
  const files = {
    "sandboxes/scripts/setup.sh": "#!/bin/sh\n",
    "sandboxes/tests/test_explicit_reader.py": "def test_explicit_reader(): pass\n",
    "sandboxes/tests/test_declared_reader.py": "def test_declared_reader(): pass\n",
  };
  const root = makeRepo(files);
  try {
    for (const pattern of ["sandboxes/scripts/", "sandboxes/**/*.sh"]) {
      const graph = buildReferenceGraph({
        repoRoot: root,
        files: Object.keys(files).sort(),
        declaredReads: [{test: "sandboxes/tests/test_declared_reader.py", reads: [pattern]}],
        explicitDependencies: [{test: "sandboxes/tests/test_explicit_reader.py", paths: ["sandboxes/scripts/setup.sh"]}],
      });
      const reached = graph.reachFrom("sandboxes/scripts/setup.sh").reached;
      const specific = graph.specificReachFrom("sandboxes/scripts/setup.sh").reached;
      assert.ok(reached.includes("sandboxes/tests/test_declared_reader.py"), `${pattern} reaches through declared reads`);
      assert.ok(specific.includes("sandboxes/tests/test_explicit_reader.py"), "explicit dependency is a specific scanned reference");
      assert.ok(!specific.includes("sandboxes/tests/test_declared_reader.py"), `${pattern} declared read must not count as specific`);
    }
  } finally {
    fs.rmSync(root, {recursive: true, force: true});
  }
});
