# Scratchpad Issue Selection and the Work on Issues Template

**Status**: Accepted (Amends [ADR 0110](0110-scratchpad-issue-drafts-and-github-publication.md) and [ADR 0115](0115-unified-writing-model-and-default-repository.md)). **Amended by**: [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md) — decision 2's live, unsaved list is replaced by a retained snapshot refreshed only through an explicit operator Refresh; the panel reads `/api/scratchpad/issues/open/cached` and only **Refresh** posts to `/api/scratchpad/issues/open/refresh`. The earlier on-load GitHub reads are closed; issue selection and Builder handoff are unchanged. **Amended by**: [ADR 0239](0239-retire-builder-and-model-fallback-from-the-core-factory-stack.md) — the Work on Issues Template and the Scratchpad's Builder handoff are removed; issue selection stays. **Superseded by** [ADR 0251](0251-retire-scratchpad-from-the-core-factory-stack.md): Scratchpad issue selection and the open-issues list are retired with Scratchpad.

**Superseded (2026-12-29)**: [ADR 0251](0251-retire-scratchpad-from-the-core-factory-stack.md) retires Scratchpad from the Core Factory Stack. The historical design below stands only as history.

Operators choose published GitHub issues of one repository in the Scratchpad and hand them to the Builder as a reviewable prompt built from the **Work on Issues Template** in Factory Settings. The operator reviews the prompt and the sandbox configuration in the Builder and launches one Builder Workspace for all selected issues. No new launch path, tracked record, or sandbox-installed skill is introduced.

## Context

ADR 0110 kept the Scratchpad to drafting and left browsing published issues to GitHub. Working on issues then meant copying numbers by hand into a Builder prompt. The request was a Scratchpad list where several issues can be selected and passed, with their numbers, to a "Work on Issues" skill defined in Factory Settings, in a sandbox chosen as in the Builder.

## Decisions

1. **Where.** The Scratchpad's Issues tab gains a **Drafts | Open on GitHub** toggle sharing its repository picker. "Open on GitHub" lists one repository's open issues (never pull requests), most recently updated first, five at a time, with **Load more** and **Refresh**. There is no search or label filter. Labels are shown read-only. "All repositories" asks the operator to choose one.
2. **Saved list.** The Factory Backend serves the list from a saved snapshot restricted to Repository Catalog repositories in the configured organization. Loading the tab, changing repository, and **Load more** read the saved page without contacting GitHub; only an explicit **Refresh** fetches a page from GitHub and saves it. (Amended by [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md): this replaces the original live list that was fetched on demand and saved nothing.)
3. **Selection.** Selected issues survive Load more and Refresh, are shown as a count with **Clear**, reset when the repository changes, and have no maximum. Nothing is saved.
4. **Handoff, not launch.** **Open in Builder** fills the Builder draft and navigates there: the repository on its catalog default branch, the rendered prompt, the workspace name `Issues #12 #15 …` (which also names the worktree branch), and "web app" off so the reviewed prompt is everything the agent receives. Model, sandbox choice, and Sandbox Features stay as last used. Replacing a different non-empty Builder prompt asks first. The operator launches with the Builder's own button; one Builder Workspace covers all selected issues.
5. **Work on Issues Template.** One shared, editable Markdown template in Factory Settings, with **Reset to default**; an empty template cannot be saved. `{{issues}}` is replaced by one `- #N Title — URL` line per issue, or the list is appended when the placeholder is absent. Issue bodies are not inlined; the agent reads them with `gh` in the sandbox. A saved text identical to the built-in default is stored as "use the default" so later default improvements reach it. The default asks for the issues in order, one commit each, unclear issues skipped with a reason, and one pull request with a `Closes #N` line per finished issue.
6. **No tracking.** The factory records nothing about which issues are being worked on and does not label, assign, or comment on GitHub.

## Considered Options

- **A real agent skill delivered to sandboxes** (`/work-on-issues 12 15`): rejected. Each provider reads skills from a different place, running sandboxes need a push like "Apply to running sandboxes", and Filesystem Snapshots keep stale copies. Rendering text into the prompt works for every provider and every sandbox, and the operator sees exactly what is sent. A skill can later be generated from the same stored text.
- **A Submit button that launches directly**: rejected in favor of the Builder handoff, so the prompt and sandbox configuration are reviewed in one place and the Builder stays the only launch path.
- **One Builder Workspace per issue**: rejected; the template decides how the issues are worked through, and one workspace avoids several sandboxes' worth of parallel worktrees by default.
- **A separate top-level dashboard area, or a mode of the Builder**: rejected; the Scratchpad already owns the repository-scoped issue workflow.
- **Labelling issues at handoff**: rejected; it marks GitHub before anything launches, and a handoff may never be launched.

## Consequences

- ADR 0110's "no live issue browser" no longer holds; draft creation, publication, and its guarantees are unchanged.
- Factory Settings (ADR 0115) now also holds the Work on Issues Template; Save covers all three fields.
- The same issue can be handed to the Builder twice. The `Closes #N` links appear on GitHub only once a pull request exists.
- Listing uses GitHub's GraphQL API, which excludes pull requests and pages by cursor, so each page has exactly five issues. An issue updated between pages can move; the dashboard ignores duplicates.
