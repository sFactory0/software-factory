#!/usr/bin/env node
// Deterministic Codex app-server fixture: no credentials and no provider requests.
import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";
import { execFileSync } from "node:child_process";

if (process.argv.includes("--version")) {
  console.log("codex-cli 0.171.0");
  process.exit(0);
}

const emit = (value) => process.stdout.write(JSON.stringify(value) + "\n");
const threadId = "factory-verification-thread";
const thread = () => ({
  id: threadId, sessionId: threadId, cwd: process.cwd(),
  createdAt: 1796256000, updatedAt: 1796256000,
  status: { type: "idle" }, turns: [], preview: "", ephemeral: false,
  path: path.join(process.env.CODEX_HOME || process.cwd(), "fixture.jsonl"),
  source: "cli", cliVersion: "0.171.0", modelProvider: "openai", projectId: null,
});

for await (const line of readline.createInterface({ input: process.stdin })) {
  const message = JSON.parse(line);
  if (message.id === undefined) continue;
  const { id, method, params = {} } = message;
  let result = {};
  if (method === "initialize") result = {
    userAgent: "codex/0.171.0", codexHome: process.env.CODEX_HOME,
    platformFamily: "unix", platformOs: "linux",
  };
  else if (method === "account/read") result = {
    account: { type: "apiKey" }, requiresOpenaiAuth: false,
  };
  else if (method === "model/list") result = {
    data: [{ id: "factory-probe", model: "factory-probe", displayName: "Factory probe",
      description: "Offline fixture", isDefault: true, hidden: false,
      supportedReasoningEfforts: [{ reasoningEffort: "low", description: "Low" }],
      defaultReasoningEffort: "low", inputModalities: ["text"], supportsPersonality: false }],
    nextCursor: null,
  };
  else if (method === "skills/list") result = { data: [], errors: [] };
  else if (method === "config/read") result = { config: {}, origins: {}, layers: [] };
  else if (method === "thread/start" || method === "thread/resume") result = {
    thread: thread(), model: "factory-probe", modelProvider: "openai",
    cwd: params.cwd || process.cwd(), approvalPolicy: "never", approvalsReviewer: "user",
    sandbox: { type: "dangerFullAccess" }, reasoningEffort: "low",
  };
  else if (method === "thread/read") result = { thread: thread() };
  else if (method === "turn/start") {
    const turnId = "factory-verification-turn";
    emit({ id, result: { turn: { id: turnId, status: "inProgress", items: [], error: null } } });
    emit({ method: "turn/started", params: {
      threadId, turn: { id: turnId, status: "inProgress", items: [], error: null },
    } });
    if (process.env.FACTORY_PROBE_MODE === "hold") continue;
    const destination = path.join(params.cwd || process.cwd(), "automation-proof.txt");
    if (process.env.FACTORY_PROBE_MODE === "success") {
      if (!fs.readFileSync(destination, "utf8").includes("edit-before-quota")) {
        throw new Error("The successor lost the first attempt's edit");
      }
      fs.appendFileSync(destination, "continued-after-quota\n");
      const cwd = params.cwd || process.cwd();
      execFileSync("git", ["-C", cwd, "add", "automation-proof.txt"], { stdio: "ignore" });
      execFileSync("git", ["-C", cwd, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "commit", "-qm", "Codex verification edit"], { stdio: "ignore" });
      const item = { type: "agentMessage", id: "fixture-reply", text: "Continued existing work." };
      emit({ method: "item/completed", params: { threadId, turnId, item } });
      emit({ method: "turn/completed", params: { threadId,
        turn: { id: turnId, status: "completed", items: [item], error: null },
      } });
      continue;
    }
    fs.appendFileSync(destination, "edit-before-quota\n");
    emit({ method: "error", params: { threadId, turnId,
      error: { message: "Usage limit reached", codexErrorInfo: "usageLimitExceeded" },
      willRetry: false,
    } });
    emit({ method: "turn/completed", params: { threadId,
      turn: { id: turnId, status: "failed", items: [],
        error: { message: "Usage limit reached", codexErrorInfo: "usageLimitExceeded" } },
    } });
    continue;
  }
  else if (method === "turn/interrupt") {
    emit({ id, result: {} });
    emit({ method: "turn/completed", params: { threadId,
      turn: { id: "factory-verification-turn", status: "interrupted", items: [], error: null },
    } });
    continue;
  }
  emit({ id, result });
}
