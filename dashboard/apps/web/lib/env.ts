import fs from "node:fs";
import path from "node:path";

/**
 * Loads environment variables from app-local .env, dashboard/.env, and
 * monorepo-root .env without overriding variables already in process.env.
 */
export function loadWorkspaceEnv(cwd: string = process.cwd()): void {
  const candidates = [
    path.resolve(cwd, ".env"),
    path.resolve(cwd, "../../.env"),
    path.resolve(cwd, "../../../.env"),
  ];

  for (const envPath of candidates) {
    if (!fs.existsSync(/*turbopackIgnore: true*/ envPath)) continue;

    const raw = fs.readFileSync(/*turbopackIgnore: true*/ envPath, "utf-8");
    for (const rawLine of raw.split(/\r?\n/)) {
      let line = rawLine.trim();
      if (!line || line.startsWith("#")) continue;
      if (line.startsWith("export ") || line.startsWith("export\t")) {
        line = line.slice(6).trim();
      }
      const eqIdx = line.indexOf("=");
      if (eqIdx <= 0) continue;

      const key = line.slice(0, eqIdx).trim();
      let val = line.slice(eqIdx + 1).trim();
      if (
        (val.startsWith('"') && val.endsWith('"')) ||
        (val.startsWith("'") && val.endsWith("'"))
      ) {
        val = val.slice(1, -1);
      }

      if (key && process.env[key] === undefined) {
        process.env[key] = val;
      }
    }
  }
}


/**
 * A Vercel dashboard build must know the Factory Host origin so bulk artifacts,
 * backup archives, and launch streams can bypass Vercel's BFF (ADR 0199).
 */
export function assertVercelDashboardBuild(env: NodeJS.ProcessEnv = process.env): void {
  if (env.VERCEL !== "1") return;
  const raw = (env.NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN || "").trim();
  if (!raw) {
    throw new Error(
      "NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN is required for a Vercel dashboard build. " +
        "Without it, bulk transfers fall back through the Vercel BFF (ADR 0199).",
    );
  }
  try {
    const parsed = new URL(raw.includes("://") ? raw : `https://${raw}`);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") throw new Error("scheme");
    if ((parsed.pathname && parsed.pathname !== "/") || parsed.search || parsed.hash) throw new Error("shape");
  } catch {
    throw new Error(
      "NEXT_PUBLIC_FACTORY_HOST_API_ORIGIN must be one origin such as https://api.example.com.",
    );
  }
}
