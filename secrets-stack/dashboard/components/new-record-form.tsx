"use client";

import { useState } from "react";
import { callApi, describeError, recordPath } from "@/lib/client-api";
import { RECORD_KINDS } from "@/lib/names";

/** Creates a record. An env or file record is written whole, so its content must be typed in full. */
export function NewRecordForm({ repository }: { repository: string }) {
  const [kind, setKind] = useState<(typeof RECORD_KINDS)[number]>("prompt");
  const [name, setName] = useState("");
  const [content, setContent] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    setMessage(null);
    try {
      await callApi(recordPath(repository, kind, name), "PUT", { content, expected_revision: null });
      window.location.reload();
    } catch (error) {
      setMessage(describeError(error));
    }
  }

  return (
    <form onSubmit={create} className="new-record" aria-label="Add a record">
      <h3>Add a record</h3>
      {message ? <p role="alert" className="error">{message}</p> : null}
      <label>
        Kind
        <select value={kind} onChange={(event) => setKind(event.target.value as (typeof RECORD_KINDS)[number])}>
          {RECORD_KINDS.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
      </label>
      <label>
        Name
        <input value={name} onChange={(event) => setName(event.target.value)} required autoComplete="off" />
      </label>
      <label>
        Content
        <textarea value={content} onChange={(event) => setContent(event.target.value)} rows={6} />
      </label>
      <button type="submit">Add</button>
    </form>
  );
}
