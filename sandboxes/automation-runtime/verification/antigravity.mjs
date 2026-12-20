#!/usr/bin/env node
// Offline Antigravity ACP fixture; the synthetic API key is never sent anywhere.
import fs from "node:fs";
import readline from "node:readline";
import { execFileSync } from "node:child_process";
if (process.argv.includes("--version") || process.argv.includes("version")) {
  console.log("Antigravity CLI 1.5.29"); process.exit(0);
}
const emit = (value) => process.stdout.write(JSON.stringify({ jsonrpc: "2.0", ...value }) + "\n");
const sessionId = "factory-antigravity-verification";
const selection = {
  models: { currentModelId: "gemini-4-hydrogen", availableModels: [
    { modelId: "gemini-4-hydrogen", name: "Offline Gemini fixture" },
  ] },
  modes: { currentModeId: "code", availableModes: [{ id: "code", name: "Code" }] },
  configOptions: [{ id: "model", name: "Model", category: "model", type: "select",
    currentValue: "gemini-4-hydrogen", options: [{ value: "gemini-4-hydrogen", name: "Offline fixture" }] }],
};
for await (const line of readline.createInterface({ input: process.stdin })) {
  const { id, method, params = {} } = JSON.parse(line);
  if (id === undefined) continue;
  let result = {};
  if (method === "initialize") result = {
    protocolVersion: 1, agentInfo: { name: "factory-offline", version: "1.5.29" },
    agentCapabilities: { loadSession: true, promptCapabilities: { embeddedContext: true },
      mcpCapabilities: { http: true } },
    authMethods: [{ id: "gemini-api-key", name: "Offline fixture" }],
  };
  else if (method === "session/new" || method === "session/load") result = { sessionId, ...selection };
  else if (method === "session/prompt") {
    fs.writeFileSync("/state/antigravity-input.json", JSON.stringify(params.prompt));
    const destination = "/workspace/automation-proof.txt";
    if (!fs.readFileSync(destination, "utf8").includes("edit-before-quota")) {
      throw new Error("Antigravity lost the primary attempt's edit");
    }
    fs.appendFileSync(destination, "antigravity-continued-after-quota\n");
    execFileSync("git", ["-C", "/workspace", "add", "automation-proof.txt"], { stdio: "ignore" });
    execFileSync("git", ["-C", "/workspace", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
      "commit", "-qm", "Antigravity verification edit"], { stdio: "ignore" });
    emit({ method: "session/update", params: { sessionId, update: {
      sessionUpdate: "agent_message_chunk",
      content: { type: "text", text: "Antigravity continued the existing work." },
    } } });
    result = { stopReason: "end_turn" };
  }
  emit({ id, result });
}
