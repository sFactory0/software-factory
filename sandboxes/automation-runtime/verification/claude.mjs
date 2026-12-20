#!/usr/bin/env node
// Offline Claude Agent SDK stream fixture; it never contacts Anthropic.
import fs from "node:fs";
import readline from "node:readline";
import crypto from "node:crypto";
import { execFileSync } from "node:child_process";
if (process.argv.includes("--version")) {
  console.log("2.1.332 (Claude Code)"); process.exit(0);
}
const emit = (value) => process.stdout.write(JSON.stringify(value) + "\n");
const session = "factory-claude-verification";
for await (const line of readline.createInterface({ input: process.stdin })) {
  const message = JSON.parse(line);
  if (message.type === "control_request") {
    fs.appendFileSync("/state/claude-control.log", message.request.subtype + "\n");
    let response = {};
    if (message.request.subtype === "initialize") response = {
      commands: [], output_style: "default", available_output_styles: ["default"],
      models: [{ value: "claude-haiku-5-5", displayName: "Offline fixture", description: "Fixture" }],
      account: { email: "fixture@example.invalid", subscriptionType: "pro", tokenSource: "oauth" },
    };
    if (message.request.subtype === "get_usage") response = { rate_limits_available: false };
    if (message.request.subtype === "get_settings") response = { effective: {}, sources: [] };
    if (message.request.subtype === "mcp_set_servers") response = { added: [], removed: [], errors: {} };
    if (message.request.subtype === "mcp_status") response = { mcpServers: [] };
    emit({ type: "control_response", response: {
      subtype: "success", request_id: message.request_id, response,
    } });
    continue;
  }
  if (message.type !== "user") continue;
  fs.writeFileSync("/state/claude-input.json", JSON.stringify(message));
  const destination = "/workspace/automation-proof.txt";
  if (!fs.readFileSync(destination, "utf8").includes("edit-before-quota")) {
    throw new Error("Claude lost the primary attempt's edit");
  }
  fs.appendFileSync(destination, "claude-continued-after-quota\n");
  execFileSync("git", ["-C", "/workspace", "add", "automation-proof.txt"], { stdio: "ignore" });
  execFileSync("git", ["-C", "/workspace", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
    "commit", "-qm", "Claude verification edit"], { stdio: "ignore" });
  emit({ type: "system", subtype: "init", session_id: session, uuid: crypto.randomUUID(),
    cwd: process.cwd(), tools: [], mcp_servers: [], model: "claude-haiku-5-5",
    permissionMode: "default", slash_commands: [], apiKeySource: "fixture", output_style: "default" });
  emit({ type: "assistant", session_id: session, uuid: crypto.randomUUID(), parent_tool_use_id: null,
    message: { id: "fixture-message", type: "message", role: "assistant", model: "claude-haiku-5-5",
      content: [{ type: "text", text: JSON.stringify({decision:'implement',summary:'Offline fixture change',verification_commands:[['git','diff','--check']]}) }], stop_reason: "end_turn",
      stop_sequence: null, usage: { input_tokens: 1, output_tokens: 1 } } });
  emit({ type: "result", subtype: "success", session_id: session, uuid: crypto.randomUUID(),
    is_error: false, duration_ms: 1, duration_api_ms: 1, num_turns: 1,
    result: JSON.stringify({decision:'implement',summary:'Offline fixture change',verification_commands:[['git','diff','--check']]}), total_cost_usd: 0,
    usage: { input_tokens: 1, output_tokens: 1 }, modelUsage: {}, permission_denials: [] });
}
