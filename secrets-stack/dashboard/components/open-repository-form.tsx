"use client";

import { useState } from "react";

/** Opens a repository's page by its owner and name. A repository is stored only once a record is saved. */
export function OpenRepositoryForm() {
  const [owner, setOwner] = useState("");
  const [repo, setRepo] = useState("");

  function open(event: React.FormEvent) {
    event.preventDefault();
    window.location.assign(`/repositories/${encodeURIComponent(owner.trim())}/${encodeURIComponent(repo.trim())}`);
  }

  return (
    <form onSubmit={open} className="inline-form" aria-label="Open a repository">
      <label>
        Owner
        <input value={owner} onChange={(event) => setOwner(event.target.value)} required autoComplete="off" />
      </label>
      <label>
        Repository
        <input value={repo} onChange={(event) => setRepo(event.target.value)} required autoComplete="off" />
      </label>
      <button type="submit">Open</button>
    </form>
  );
}
