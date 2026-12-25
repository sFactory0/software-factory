/**
 * Names the Secrets Dashboard accepts before it calls the Secrets Store API. They match the Store API's
 * own rules, so a name refused here never reaches the host (ADR 0241).
 */

const SEGMENT = /^[A-Za-z0-9_.-]{1,100}$/;
const RECORD_NAME = /^[A-Za-z0-9_.-]{1,128}$/;
const VARIABLE = /^[A-Za-z_][A-Za-z0-9_]{0,127}$/;

export const RECORD_KINDS = ["env", "map", "file", "prompt", "script"] as const;
export type RecordKind = (typeof RECORD_KINDS)[number];

/** Kinds whose content the dashboard shows and edits whole. Env and file values are never shown whole. */
export const TEXT_KINDS: readonly RecordKind[] = ["map", "prompt", "script"];

export class InputError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "InputError";
  }
}

function segment(value: string, label: string): string {
  if (!SEGMENT.test(value) || value === "." || value === "..") {
    throw new InputError(`The ${label} name is not valid.`);
  }
  return value;
}

export function repositoryId(owner: string, repo: string): string {
  return `${segment(owner, "owner")}/${segment(repo, "repository")}`;
}

export function recordName(name: string): string {
  if (!RECORD_NAME.test(name) || name === "." || name === "..") {
    throw new InputError("A record name uses letters, digits, dots, dashes and underscores.");
  }
  return name;
}

export function recordKind(kind: string): RecordKind {
  if (!(RECORD_KINDS as readonly string[]).includes(kind)) {
    throw new InputError(`The record kind must be one of: ${RECORD_KINDS.join(", ")}.`);
  }
  return kind as RecordKind;
}

export function variableName(name: string): string {
  if (!VARIABLE.test(name)) {
    throw new InputError("A variable name starts with a letter or underscore and uses letters, digits and underscores.");
  }
  return name;
}
