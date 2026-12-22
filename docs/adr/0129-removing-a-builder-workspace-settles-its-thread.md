# Removing a Builder Workspace Settles Its Thread

**Status**: Accepted and implemented (Amends [ADR 0091](0091-github-repo-picker-and-opt-in-web-app-mode.md), [ADR 0097](0097-shared-repo-worktrees-and-dashboard-defaults.md), and [ADR 0121](0121-explicit-sandbox-selection-replaces-prime-sandbox.md); replaces the Delete behaviour that the retired Prime Sandbox record described). **Amended by**: [ADR 0239](0239-retire-builder-and-model-fallback-from-the-core-factory-stack.md) — its settlement path is the one decision 7 of ADR 0239 runs for running Builder Workspaces before the upgrade; the Builder card no longer exists.

Removing a Factory App from the Builder stops its processes and **settles** its T3 thread. It deletes nothing in the sandbox. The shared repository, the app's worktree and branch, a scratch workspace directory, and every T3 Project stay exactly as they were.

## Context

Delete ran `cleanup_app_workspace`, which removed the app's worktree and then, unless another Factory App on the same sandbox shared the repository, ran `t3 project remove --force` and `rm -rf` on `/root/<repo>`. The sibling check only saw Factory Backend's own app list, so a repository that also held threads started by hand in T3, or cloned from the CLI, was wiped with its last Builder card. Even when a sibling card existed, the thread of the removed app was left in T3 pointing at a deleted worktree.

The launch pipeline also minted a T3 pairing token for every launch and stored it as a `handoff_url` on the Launch Request, and the dashboard navigated the operator's current tab to it as soon as the launch was ready.

## Decisions

1. **Removal settles, never deletes.** The Factory Backend stops the app's dev server and processes (matched by its own worktree or scratch directory, and its dev port), then dispatches `thread.settle` for its `thread_id` to the sandbox's T3 server over the same authenticated local WebSocket RPC that creates idle threads. The conversation is kept and can be unsettled in T3.
2. **Nothing on disk is removed, for every kind of workspace.** A Target Repository app keeps `/root/<repo>`, its worktree, its branch and its T3 Project. A scratch (`Next.js App` / `Blank Git Repo`) app keeps `/root/<slug>` and its T3 Project. A repository app that never got a worktree owns no directory, so removal never signals processes in the shared checkout.
3. **Relaunch uses the same non-destructive cleanup**, without settling. It stops the app's processes only; the launch then finds the app's own thread again by worktree branch (repository) or project (scratch), so the conversation survives and the initial prompt is not replayed into it.
4. **Best effort.** If the sandbox is stopped, `thread_id` is unset, or T3 is unreachable, the failure is logged as a warning and the card is still removed, so a broken T3 server never traps a stale card.
5. **Pairing tokens are minted only on Open.** The launch pipeline no longer runs `t3 auth pairing create`; `handoff_url` and `handoff_expires_at` are removed from the Launch Request and its API. `POST /api/apps/{app_id}/open` is the only place a token is created.
6. **The Builder opens nothing by itself.** The launch button reads **Create App** in every mode. When a launch is ready the workspace card shows **Open**. Open opens T3 in a new tab, opened during the click so pop-up blockers allow it and pointed at the handoff URL once the token arrives; the dashboard's own tab is never navigated away. If the browser blocks the tab, no token is requested.
7. **Builder defaults.** **Web App** starts unchecked everywhere, including after switching template. A new **Grill with Docs** checkbox starts checked; with a prompt present, the thread's first message begins with `$grill-with-docs` so the workspace's own skill runs first. It is skipped for an empty prompt, and the Scratchpad's Work on Issues handoff clears it like Web App. The API field `grill_with_docs` defaults to `false`.
8. **Names.** The UI and API keep "Factory App"; only the confirmation copy and docstrings change. The glossary term remains **Builder Workspace**.

## Considered Options

- **Delete the thread with `thread.delete`.** Rejected: it discards the conversation. Settling hides it from the active list but keeps it.
- **Archive the thread.** Rejected in favour of settle, which is T3's own "this work is done" state.
- **Remove the app's worktree on delete.** Rejected: unpushed work would be lost and the settled thread would point at a missing directory. Worktrees and branches accumulate until someone prunes them.
- **Keep the sibling check and only fix its blind spots.** Rejected: Factory Backend cannot see threads started by hand or repositories cloned from the CLI.
- **Keep the automatic redirect behind a setting.** Rejected: opening a workspace is now always an explicit click.

## Consequences

- Removing a Builder Workspace is reversible in T3, and a repository is never lost to it.
- A relaunch re-attaches to an existing conversation instead of starting a new one.
- Launch Requests saved by an earlier version may carry a stored token; it is ignored on load and never returned.
- Open needs pop-ups allowed for the dashboard.
- `$grill-with-docs` only does something where the repository provides that skill; elsewhere it is plain text in the first message.
