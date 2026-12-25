"use client";

import { useState } from "react";
import { callApi, describeError, recordPath, revealPath, variablePath } from "@/lib/client-api";
import type { RecordSummary } from "@/lib/types";

/**
 * One env file: its variable names, a reveal for one value at a time, and edits to single variables.
 * The page never receives the file, so a value exists here only after an explicit reveal.
 */
export function RepositoryEnvPanel({ repository, record }: { repository: string; record: RecordSummary }) {
  const [revealed, setRevealed] = useState<Record<string, string>>({});
  const [variable, setVariable] = useState("");
  const [value, setValue] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const names = record.variables ?? [];

  async function reveal(name: string) {
    setMessage(null);
    try {
      const result = await callApi<{ name: string; value: string }>(revealPath(repository, record.name), "POST", { name });
      setRevealed((previous) => ({ ...previous, [name]: result.value }));
    } catch (error) {
      setMessage(describeError(error));
    }
  }

  function hide(name: string) {
    setRevealed((previous) => {
      const next = { ...previous };
      delete next[name];
      return next;
    });
  }

  async function setOne(event: React.FormEvent) {
    event.preventDefault();
    setMessage(null);
    try {
      await callApi(variablePath(repository, record.name, variable), "PUT", { value, expected_revision: record.revision });
      window.location.reload();
    } catch (error) {
      setMessage(describeError(error));
    }
  }

  async function removeOne(name: string) {
    if (!window.confirm(`Remove ${name} from ${record.name}?`)) return;
    setMessage(null);
    try {
      await callApi(`${variablePath(repository, record.name, name)}?expected_revision=${record.revision}`, "DELETE");
      window.location.reload();
    } catch (error) {
      setMessage(describeError(error));
    }
  }

  async function removeFile() {
    if (!window.confirm(`Delete the whole file ${record.name}? Its values are lost unless a backup holds them.`)) return;
    setMessage(null);
    try {
      await callApi(`${recordPath(repository, "env", record.name)}?expected_revision=${record.revision}`, "DELETE");
      window.location.reload();
    } catch (error) {
      setMessage(describeError(error));
    }
  }

  return (
    <article className="record" aria-label={`Env file ${record.name}`}>
      <header>
        <h3>{record.name}</h3>
        <p className="meta">
          Revision {record.revision} · updated {new Date(record.updated_at).toLocaleString()}
        </p>
      </header>
      {message ? <p role="alert" className="error">{message}</p> : null}
      <ul className="variables">
        {names.length === 0 ? <li className="meta">No variables.</li> : null}
        {names.map((name) => (
          <li key={name}>
            <code>{name}</code>
            {name in revealed ? (
              <>
                <code className="revealed">{revealed[name]}</code>
                <button type="button" onClick={() => hide(name)}>Hide</button>
              </>
            ) : (
              <>
                <span className="mask" aria-label={`${name} value is hidden`}>••••••••</span>
                <button type="button" onClick={() => reveal(name)}>Reveal</button>
              </>
            )}
            <button type="button" className="secondary" onClick={() => removeOne(name)}>Remove</button>
          </li>
        ))}
      </ul>
      <form onSubmit={setOne} className="inline-form">
        <label>
          Variable
          <input value={variable} onChange={(event) => setVariable(event.target.value)} required autoComplete="off" />
        </label>
        <label>
          Value
          <input
            type="password"
            value={value}
            onChange={(event) => setValue(event.target.value)}
            required
            autoComplete="new-password"
          />
        </label>
        <button type="submit">Set variable</button>
      </form>
      <button type="button" className="danger" onClick={removeFile}>Delete file</button>
    </article>
  );
}
