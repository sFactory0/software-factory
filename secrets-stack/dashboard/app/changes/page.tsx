import { pageError } from "@/lib/describe";
import { storeRequest } from "@/lib/store-client";
import type { ChangeEntry } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function ChangesPage() {
  let changes: ChangeEntry[] = [];
  let error: string | null = null;
  try {
    changes = (await storeRequest<{ changes: ChangeEntry[] }>("/api/changes", { query: { limit: 200 } })).changes;
  } catch (caught) {
    error = pageError(caught);
  }

  return (
    <section>
      <h1>Changes</h1>
      <p className="meta">Newest first. The log records names and actors, never a value.</p>
      {error ? <p role="alert" className="error">{error}</p> : null}
      <table>
        <thead>
          <tr>
            <th>When</th>
            <th>Action</th>
            <th>Repository</th>
            <th>Record</th>
            <th>Actor</th>
            <th>Detail</th>
          </tr>
        </thead>
        <tbody>
          {changes.map((change) => (
            <tr key={change.id}>
              <td>{new Date(change.at).toLocaleString()}</td>
              <td>{change.action}</td>
              <td>{change.repository || "—"}</td>
              <td>{change.name ? `${change.kind} ${change.name}` : "—"}</td>
              <td>{change.actor}</td>
              <td>{change.detail}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
