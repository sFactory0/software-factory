import { BackupButton } from "@/components/backup-button";
import { OpenRepositoryForm } from "@/components/open-repository-form";
import { pageError } from "@/lib/describe";
import { storeRequest } from "@/lib/store-client";
import type { RepositorySummary } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function RepositoriesPage() {
  let repositories: RepositorySummary[] = [];
  let error: string | null = null;
  try {
    repositories = (await storeRequest<{ repositories: RepositorySummary[] }>("/api/repositories")).repositories;
  } catch (caught) {
    error = pageError(caught);
  }

  return (
    <section>
      <h1>Repositories</h1>
      <p className="meta">Each repository keeps its env files, prompts and scripts. Sandboxes for a repository receive them at launch.</p>
      <BackupButton />
      {error ? <p role="alert" className="error">{error}</p> : null}
      {repositories.length === 0 && !error ? <p>No repository has secrets yet. Open one below and add a record.</p> : null}
      <ul className="repositories">
        {repositories.map((entry) => {
          const [owner, repo] = entry.repository.split("/");
          const counts = Object.entries(entry.counts)
            .map(([kind, count]) => `${count} ${kind}`)
            .join(" · ");
          return (
            <li key={entry.repository}>
              <a href={`/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`}>{entry.repository}</a>
              <span className="meta"> {counts}</span>
            </li>
          );
        })}
      </ul>
      <h2>Open a repository</h2>
      <OpenRepositoryForm />
    </section>
  );
}
