/**
 * The Factory Host stack this dashboard runs in, read from FACTORY_INSTANCE_ROLE (ADR 0184).
 *
 * There is no default. An unset or unrecognized value resolves to null, and callers fail
 * closed: the layout refuses to render and the health probe reports an error, so neither
 * claims to be the Live Factory by assumption.
 */
export type FactoryInstanceRole = "live" | "staging";

export function resolveInstanceRole(env: NodeJS.ProcessEnv = process.env): FactoryInstanceRole | null {
  const value = env.FACTORY_INSTANCE_ROLE?.trim().toLowerCase();
  return value === "live" || value === "staging" ? value : null;
}
