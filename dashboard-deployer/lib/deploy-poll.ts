/**
 * One conditional status poll for a deploy job. The Deployment Backend answers an unchanged record with
 * 304 and no body, so a running job's 2.5s poll does not re-send its log tail through Vercel (ADR 0199).
 */
export type DeployPollResult<T> =
  | { kind: "unchanged" }
  | { kind: "updated"; record: T; etag: string | null }
  | { kind: "failed" };

export async function pollDeployRecord<T>(
  url: string,
  etag: string | null,
  fetchImpl: typeof fetch = fetch,
): Promise<DeployPollResult<T>> {
  const res = await fetchImpl(url, {
    cache: "no-store",
    headers: etag ? { "If-None-Match": etag } : undefined,
  });
  if (res.status === 304) return { kind: "unchanged" };
  if (!res.ok) return { kind: "failed" };
  const record = (await res.json()) as T;
  return { kind: "updated", record, etag: res.headers.get("etag") };
}
