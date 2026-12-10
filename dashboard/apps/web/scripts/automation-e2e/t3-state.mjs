// Read the delegated child selections T3 persisted for one automation run.
import {execFile} from "node:child_process";
import {existsSync} from "node:fs";
import path from "node:path";
import {promisify} from "node:util";

const execFileAsync = promisify(execFile);

export async function readSubagentSelections({repoRoot, dataDir, runId}) {
  const database = path.join(dataDir, "automations", "runs", runId, "state", "t3", "userdata", "statev2.sqlite");
  if (!existsSync(database)) return [];
  const script = [
    "import json, sqlite3, sys",
    "connection = sqlite3.connect(sys.argv[1])",
    "rows = connection.execute(\"select payload_json from orchestration_v2_projection_runs where thread_id like 'thread:delegated-task:%'\").fetchall()",
    "print(json.dumps([json.loads(row[0]) for row in rows]))",
  ].join("\n");
  const python = path.join(repoRoot, ".venv", "bin", "python");
  try {
    const {stdout} = await execFileAsync(python, ["-c", script, database], {timeout: 30_000});
    const rows = JSON.parse(stdout);
    return Array.isArray(rows) ? rows : [];
  } catch (error) {
    throw new Error(`T3 subagent selections could not be read from ${database}: ${error.message}`);
  }
}
