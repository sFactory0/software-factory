/** Normalizes a recorded Factory creation commit for comparison keys and GitHub links. */
export function normalizeFactoryCommit(value: string | null | undefined): string | null {
  const clean = value?.trim().toLowerCase();
  if (!clean || !/^[0-9a-f]{4,40}$/.test(clean)) return null;
  return clean;
}
