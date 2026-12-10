// Live GitHub fixture management and independent verification for the E2E check.
import {spawn} from "node:child_process";
import {mkdtemp, rm, writeFile} from "node:fs/promises";
import os from "node:os";
import path from "node:path";

export class GitHubError extends Error {
  constructor(method, route, status, detail) {
    super(`${method} ${route} answered ${status}: ${detail}`);
    this.status = status;
    this.route = route;
  }
}

export const FIXTURE_FILES = {
  "README.md": `# Automation E2E Fixture

Fixture repository for the Factory Dashboard automation end-to-end check.

\`calculator.py\` deliberately contains a bug: \`add\` subtracts instead of adding.
Each check opens a fresh Issue asking for the sum. The expected change is to
return \`left + right\` so \`python -m unittest -q\` passes.

\`main\` is the fixed baseline. The check never merges a pull request and never
changes this branch. \`--reset-fixture\` restores these files.
`,
  "AGENTS.md": `# Fixture instructions

- Run \`python -m unittest -q\` from the repository root.
- Keep the change limited to \`calculator.py\`.
- Do not edit tests to make them pass.
- Do not commit \`__pycache__\` or \`*.pyc\`.
`,
  ".gitignore": `__pycache__/
*.pyc
`,
  "calculator.py": `"""Tiny calculator used by the automation end-to-end fixture."""


def add(left, right):
    # BUG: subtraction instead of addition. The Issue asks for the sum.
    return left - right
`,
  "test_calculator.py": `import unittest

from calculator import add


class CalculatorTests(unittest.TestCase):
    def test_adds_two_positive_numbers(self):
        self.assertEqual(add(2, 3), 5)

    def test_adds_negative_numbers(self):
        self.assertEqual(add(-2, -1), -3)


if __name__ == "__main__":
    unittest.main()
`,
};

export function issueBody() {
  return [
    "`calculator.py` defines `add(left, right)` but subtracts instead of adding.",
    "Running `python -m unittest -q` fails.",
    "",
    "Expected: `add(2, 3)` returns `5` so both tests in `test_calculator.py` pass.",
    "Keep the change limited to `calculator.py` and do not edit the tests.",
  ].join("\n");
}

function decodeContent(row) {
  return Buffer.from(String(row.content || "").replace(/\s/g, ""), "base64").toString("utf8");
}

function encodePath(file) {
  return String(file).split("/").map((part) => encodeURIComponent(part)).join("/");
}

export function githubClient(token, {fetchImpl = fetch} = {}) {
  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "software-factory-automation-e2e",
  };
  async function request(method, route, body, {allow404 = false} = {}) {
    let response;
    try {
      response = await fetchImpl(`https://api.github.com${route}`, {
        method,
        headers: {...headers, ...(body === undefined ? {} : {"Content-Type": "application/json"})},
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(30_000),
      });
    } catch (error) {
      throw new GitHubError(method, route, 0, error.message);
    }
    const text = await response.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = text;
    }
    if (response.status === 404 && allow404) return null;
    if (!response.ok) {
      const detail = data && typeof data === "object" ? data.message ?? JSON.stringify(data) : String(data ?? "");
      throw new GitHubError(method, route, response.status, String(detail).slice(0, 2000));
    }
    return data;
  }
  return {
    request,
    async getRepo(repo) {
      return request("GET", `/repos/${repo}`, undefined, {allow404: true});
    },
    async createRepo(repo) {
      const [owner, name] = repo.split("/");
      const body = {
        name,
        private: true,
        auto_init: false,
        description: "Fixture repository for the Factory Dashboard automation end-to-end check",
      };
      try {
        return await request("POST", `/orgs/${owner}/repos`, body);
      } catch (error) {
        if (error.status !== 404) throw error;
        return request("POST", "/user/repos", body);
      }
    },
    async getRef(repo, branch = "main") {
      try {
        return await request("GET", `/repos/${repo}/git/ref/heads/${encodeURIComponent(branch)}`);
      } catch (error) {
        if (error.status === 404 || error.status === 409) return null;
        throw error;
      }
    },
    async getCommit(repo, sha) {
      return request("GET", `/repos/${repo}/git/commits/${sha}`);
    },
    async getContents(repo, file, ref) {
      return request("GET", `/repos/${repo}/contents/${encodePath(file)}?ref=${encodeURIComponent(ref)}`, undefined, {allow404: true});
    },
    async writeFixture(repo, {message = "Seed automation E2E fixture"} = {}) {
      const ref = await this.getRef(repo);
      if (!ref) {
        // Git Data API blob/tree writes require an existing commit. Use the Contents
        // API for the first files so an empty repository gets its initial commit.
        let head = null;
        for (const [file, content] of Object.entries(FIXTURE_FILES)) {
          const saved = await request("PUT", `/repos/${repo}/contents/${encodePath(file)}`, {
            message: `${message}: ${file}`,
            content: Buffer.from(content, "utf8").toString("base64"),
            branch: "main",
          });
          head = saved.commit?.sha ?? head;
        }
        return head;
      }
      const base = ref.object?.sha ?? null;
      const baseCommit = await this.getCommit(repo, base);
      const tree = [];
      for (const [file, content] of Object.entries(FIXTURE_FILES)) {
        const blob = await request("POST", `/repos/${repo}/git/blobs`, {
          content: Buffer.from(content, "utf8").toString("base64"),
          encoding: "base64",
        });
        tree.push({path: file, mode: "100644", type: "blob", sha: blob.sha});
      }
      const createdTree = await request("POST", `/repos/${repo}/git/trees`, {
        tree,
        ...(baseCommit?.tree?.sha ? {base_tree: baseCommit.tree.sha} : {}),
      });
      const commit = await request("POST", `/repos/${repo}/git/commits`, {
        message,
        tree: createdTree.sha,
        parents: [base],
      });
      await request("PATCH", `/repos/${repo}/git/refs/heads/main`, {sha: commit.sha, force: true});
      return commit.sha;
    },
    async ensureFixture(repo, {create = false, reset = false} = {}) {
      let metadata = await this.getRepo(repo);
      let created = false;
      if (!metadata) {
        if (!create) {
          throw new GitHubError(
            "GET",
            `/repos/${repo}`,
            404,
            `The fixture repository does not exist. Create it once with --create-fixture, or create ${repo} manually.`,
          );
        }
        await this.createRepo(repo);
        created = true;
        metadata = await this.getRepo(repo);
      }
      if (metadata.default_branch && metadata.default_branch !== "main") {
        throw new GitHubError(
          "GET",
          `/repos/${repo}`,
          409,
          `The fixture repository's default branch is ${metadata.default_branch}, not main.`,
        );
      }
      const main = await this.getRef(repo);
      if (!main) {
        if (!create && !reset) {
          throw new GitHubError("GET", `/repos/${repo}/git/ref/heads/main`, 404, "The fixture repository has no main branch.");
        }
        return {created: true, mainSha: await this.writeFixture(repo)};
      }
      const calculator = await this.getContents(repo, "calculator.py", "main").catch(() => null);
      const tests = await this.getContents(repo, "test_calculator.py", "main").catch(() => null);
      const ignore = await this.getContents(repo, ".gitignore", "main").catch(() => null);
      const matches =
        calculator &&
        tests &&
        ignore &&
        decodeContent(calculator) === FIXTURE_FILES["calculator.py"] &&
        decodeContent(tests) === FIXTURE_FILES["test_calculator.py"] &&
        decodeContent(ignore) === FIXTURE_FILES[".gitignore"];
      if (!matches) {
        if (!reset) {
          throw new GitHubError(
            "GET",
            `/repos/${repo}/contents/calculator.py?ref=main`,
            409,
            "The fixture main branch no longer holds the known bug. Run with --reset-fixture to restore it.",
          );
        }
        const sha = await this.writeFixture(repo, {message: "Restore automation E2E fixture"});
        return {created, mainSha: sha};
      }
      return {created, mainSha: main.object.sha};
    },
    async createIssue(repo, {title, body}) {
      return request("POST", `/repos/${repo}/issues`, {title, body});
    },
    async getIssue(repo, number) {
      return request("GET", `/repos/${repo}/issues/${number}`, undefined, {allow404: true});
    },
    async closeIssue(repo, number) {
      return request("PATCH", `/repos/${repo}/issues/${number}`, {state: "closed"});
    },
    async listComments(repo, number) {
      return request("GET", `/repos/${repo}/issues/${number}/comments?per_page=100`);
    },
    async listOpenPulls(repo) {
      return request("GET", `/repos/${repo}/pulls?state=open&per_page=100`);
    },
    async getPull(repo, number) {
      return request("GET", `/repos/${repo}/pulls/${number}`);
    },
    async getPullFiles(repo, number) {
      return request("GET", `/repos/${repo}/pulls/${number}/files?per_page=100`);
    },
    async closePull(repo, number) {
      return request("PATCH", `/repos/${repo}/pulls/${number}`, {state: "closed"});
    },
    async deleteBranch(repo, branch) {
      return request("DELETE", `/repos/${repo}/git/refs/heads/${encodeURIComponent(branch)}`, undefined, {allow404: true});
    },
  };
}

async function runPython(contents, {python, timeoutMs = 120_000}) {
  const directory = await mkdtemp(path.join(os.tmpdir(), "factory-e2e-fixture-"));
  try {
    for (const [file, content] of Object.entries(contents)) {
      await writeFile(path.join(directory, file), content, "utf8");
    }
    const result = await new Promise((resolve, reject) => {
      const child = spawn(python, ["-m", "unittest", "-q"], {
        cwd: directory,
        env: {...process.env, PYTHONDONTWRITEBYTECODE: "1"},
        stdio: ["ignore", "pipe", "pipe"],
      });
      let output = "";
      child.stdout.on("data", (chunk) => { output += chunk; });
      child.stderr.on("data", (chunk) => { output += chunk; });
      const timer = setTimeout(() => {
        child.kill("SIGKILL");
        reject(new Error(`Independent verification exceeded ${Math.round(timeoutMs / 1000)}s`));
      }, timeoutMs);
      child.on("error", (error) => { clearTimeout(timer); reject(error); });
      child.on("exit", (code) => { clearTimeout(timer); resolve({code, output: output.slice(-4000)}); });
    });
    return result;
  } finally {
    await rm(directory, {recursive: true, force: true, maxRetries: 3, retryDelay: 100});
  }
}

export async function independentVerification(github, repo, branch, {python = process.env.AUTOMATION_E2E_PYTHON || "python3"} = {}) {
  const baseCalculator = await github.getContents(repo, "calculator.py", "main");
  const baseTests = await github.getContents(repo, "test_calculator.py", "main");
  const headCalculator = await github.getContents(repo, "calculator.py", branch);
  const headTests = await github.getContents(repo, "test_calculator.py", branch);
  if (!baseCalculator || !baseTests || !headCalculator || !headTests) {
    throw new GitHubError("GET", `/repos/${repo}/contents`, 404, "A fixture file is missing from main or the pull request branch.");
  }
  const base = await runPython(
    {"calculator.py": decodeContent(baseCalculator), "test_calculator.py": decodeContent(baseTests)},
    {python},
  );
  const head = await runPython(
    {"calculator.py": decodeContent(headCalculator), "test_calculator.py": decodeContent(headTests)},
    {python},
  );
  return {
    command: `${python} -m unittest -q`,
    baseExit: base.code,
    headExit: head.code,
    baseOutput: base.output,
    headOutput: head.output,
    headCalculator: decodeContent(headCalculator),
  };
}

export {decodeContent};
