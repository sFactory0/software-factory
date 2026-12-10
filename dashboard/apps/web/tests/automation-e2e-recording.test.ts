import {describe, expect, it} from "vitest";
import {chmod, mkdtemp, readFile, rm, writeFile} from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import {startScreencastRecording} from "../scripts/automation-e2e/recording.mjs";

type Frame = {sessionId: number; data: string};
function session({stopError = null}: {stopError?: string | null} = {}) {
  const handlers = new Map<string, (params: Frame) => void>();
  return {handlers, call: async (method: string) => { if (stopError && method === "Page.stopScreencast") throw new Error(stopError); if (!method.startsWith("Page.")) throw new Error(method); return {}; }, on: (name: string, handler: (params: Frame) => void) => handlers.set(name, handler), emit(data = "aGVsbG8=") { handlers.get("Page.screencastFrame")?.({sessionId: 1, data}); }};
}
async function fakeFfmpeg(directory: string, exitCode = 0) {
  const script = path.join(directory, `ffmpeg-${exitCode}.mjs`);
  await writeFile(script, `#!/usr/bin/env node\nimport {writeFile} from 'node:fs/promises'; const out=process.argv.at(-1); const chunks=[]; for await (const chunk of process.stdin) chunks.push(chunk); const data=Buffer.concat(chunks); const byteCount=data.length; await writeFile(out,data); process.stderr.write(String(byteCount)); process.exit(${exitCode});`);
  await chmod(script, 0o755);
  return script;
}

describe("browser screencast recording", () => {
  it("records frame and byte counts and makes stop idempotent", async () => {
    const dir = await mkdtemp(path.join(os.tmpdir(), "e2e-video-"));
    try { const s = session(); const file = path.join(dir, "video.mp4"); const ffmpeg = await fakeFfmpeg(dir); const recorder = await startScreencastRecording({session: s, outputPath: file, ffmpegPath: ffmpeg}); s.emit(); s.emit("d29ybGQ="); const one = await recorder.stop(); const two = await recorder.stop(); expect(one).toEqual({status: "recorded", bytes: (await readFile(file)).length, frames: 2}); expect(two).toEqual(one); }
    finally { await rm(dir, {recursive: true, force: true}); }
  });
  it("reports missing ffmpeg and non-zero exit", async () => {
    const dir = await mkdtemp(path.join(os.tmpdir(), "e2e-video-"));
    try { const missing = await startScreencastRecording({session: session(), outputPath: path.join(dir, "missing.mp4"), ffmpegPath: path.join(dir, "absent")}); expect((await missing.stop()).reason).toContain(path.join(dir, "absent")); const s = session(); const bad = await startScreencastRecording({session: s, outputPath: path.join(dir, "bad.mp4"), ffmpegPath: await fakeFfmpeg(dir, 2)}); s.emit(); expect((await bad.stop()).status).toBe("failed"); }
    finally { await rm(dir, {recursive: true, force: true}); }
  });
  it("keeps a finalized video when Page.stopScreencast times out", async () => {
    const dir = await mkdtemp(path.join(os.tmpdir(), "e2e-video-"));
    try {
      const s = session({stopError: "Page.stopScreencast timed out"});
      const file = path.join(dir, "video.mp4");
      const recorder = await startScreencastRecording({session: s, outputPath: file, ffmpegPath: await fakeFfmpeg(dir)});
      s.emit();
      const result = await recorder.stop();
      expect(result).toMatchObject({status: "recorded", frames: 1, warning: "Page.stopScreencast timed out"});
      expect(result.bytes).toBe((await readFile(file)).length);
    } finally { await rm(dir, {recursive: true, force: true}); }
  });
  it("fails when no frame arrived", async () => {
    const dir = await mkdtemp(path.join(os.tmpdir(), "e2e-video-"));
    try { const recorder = await startScreencastRecording({session: session(), outputPath: path.join(dir, "empty.mp4"), ffmpegPath: await fakeFfmpeg(dir)}); expect(await recorder.stop()).toEqual({status: "failed", reason: "zero frames captured"}); }
    finally { await rm(dir, {recursive: true, force: true}); }
  });
});
