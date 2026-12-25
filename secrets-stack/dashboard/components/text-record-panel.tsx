"use client";

import { useState } from "react";
import { callApi, describeError, recordPath } from "@/lib/client-api";
import type { RecordSummary } from "@/lib/types";

/**
 * A prompt, script or map: its content is shown and saved whole. A file record (a mapped key, for example)
 * is never shown, so `viewable` is false and only its deletion is offered.
 */
export function TextRecordPanel({
  repository,
  record,
  content,
  viewable,
}: {
  repository: string;
  record: RecordSummary;
  content: string | null;
  viewable: boolean;
}) {
  const [text, setText] = useState(content ?? "");
  const [message, setMessage] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setMessage(null);
    setSaved(false);
    try {
      await callApi(recordPath(repository, record.kind, record.name), "PUT", { content: text, expected_revision: record.revision });
      setSaved(true);
      window.location.reload();
    } catch (error) {
      setMessage(describeError(error));
    }
  }

  async function remove() {
    if (!window.confirm(`Delete ${record.kind} ${record.name}?`)) return;
    setMessage(null);
    try {
      await callApi(`${recordPath(repository, record.kind, record.name)}?expected_revision=${record.revision}`, "DELETE");
      window.location.reload();
    } catch (error) {
      setMessage(describeError(error));
    }
  }

  return (
    <article className="record" aria-label={`${record.kind} ${record.name}`}>
      <header>
        <h3>
          {record.name} <span className="kind">{record.kind}</span>
        </h3>
        <p className="meta">
          Revision {record.revision} · updated {new Date(record.updated_at).toLocaleString()}
        </p>
      </header>
      {message ? <p role="alert" className="error">{message}</p> : null}
      {viewable ? (
        <form onSubmit={save}>
          <label>
            Content
            <textarea value={text} onChange={(event) => setText(event.target.value)} rows={10} />
          </label>
          <button type="submit">Save</button>
          {saved ? <span className="meta"> Saved.</span> : null}
        </form>
      ) : (
        <p className="meta">This file&apos;s content is never shown. Delete it and create it again to change it.</p>
      )}
      <button type="button" className="danger" onClick={remove}>Delete</button>
    </article>
  );
}
