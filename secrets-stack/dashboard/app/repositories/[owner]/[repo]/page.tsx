import { NewRecordForm } from "@/components/new-record-form";
import { RepositoryEnvPanel } from "@/components/repository-env-panel";
import { TextRecordPanel } from "@/components/text-record-panel";
import { pageError } from "@/lib/describe";
import { repositoryId } from "@/lib/names";
import { storeRequest } from "@/lib/store-client";
import type { RecordsResponse, TextRecordResponse } from "@/lib/types";

export const dynamic = "force-dynamic";

type Params = Promise<{ owner: string; repo: string }>;

export default async function RepositoryPage({ params }: { params: Params }) {
  const { owner, repo } = await params;
  let repository: string;
  try {
    repository = repositoryId(owner, repo);
  } catch (caught) {
    return <p role="alert" className="error">{pageError(caught)}</p>;
  }

  const base = `/api/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`;
  let records: RecordsResponse["records"] = [];
  let contents = new Map<string, string>();
  let error: string | null = null;
  try {
    records = (await storeRequest<RecordsResponse>(`${base}/records`)).records;
    const textual = records.filter((record) => record.kind === "map" || record.kind === "prompt" || record.kind === "script");
    const loaded = await Promise.all(
      textual.map(async (record) => {
        const text = await storeRequest<TextRecordResponse>(`${base}/records/${record.kind}/${encodeURIComponent(record.name)}`);
        return [`${record.kind}/${record.name}`, text.content] as const;
      }),
    );
    contents = new Map(loaded);
  } catch (caught) {
    error = pageError(caught);
  }

  const envFiles = records.filter((record) => record.kind === "env");
  const others = records.filter((record) => record.kind !== "env");

  return (
    <section>
      <h1>{repository}</h1>
      <p className="meta">
        Values are hidden. Reveal one at a time; each reveal is recorded in the change log by variable name.
      </p>
      {error ? <p role="alert" className="error">{error}</p> : null}
      {envFiles.length === 0 && !error ? <p>No env files yet.</p> : null}
      {envFiles.map((record) => (
        <RepositoryEnvPanel key={`env/${record.name}`} repository={repository} record={record} />
      ))}
      {others.map((record) => {
        const viewable = record.kind === "map" || record.kind === "prompt" || record.kind === "script";
        return (
          <TextRecordPanel
            key={`${record.kind}/${record.name}`}
            repository={repository}
            record={record}
            content={contents.get(`${record.kind}/${record.name}`) ?? null}
            viewable={viewable}
          />
        );
      })}
      <NewRecordForm repository={repository} />
    </section>
  );
}
