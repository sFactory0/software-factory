# Manually Refreshed Issue Dependency Graph

**Status**: Accepted; implementation delivered; live GitHub dependency verification pending. Extended by [ADR 0176](0176-one-issues-browser-and-shared-repository-settings.md): List and Dependencies share this one retained snapshot, with the same manual refresh contract. Extended by [ADR 0170](0170-issue-verification-sessions-precede-reviewed-actions.md) for internal issue-page navigation; the retained, manually refreshed snapshot contract is unchanged. **Superseded by [ADR 0225](0225-retire-automations-and-testing-from-the-core-factory-stack.md)**

Extends [ADR 0160](0160-manually-selected-github-issues-drive-automation-runs.md). The Automation Inbox exposes only open Issues labeled `ready-for-agent`, so it cannot by itself show the repository's complete open-issue dependency picture. Automations will also show an Issue Dependency Graph as a rendered Mermaid diagram.

## Confirmed decisions

1. **One repository, all open Issues.** The graph covers every open GitHub Issue in the selected repository, regardless of labels. It is broader than the Automation Inbox and has no aggregate multi-repository view.
2. **Informational only.** Viewing or refreshing the graph never starts an Automation Run, changes labels, or changes execution eligibility. ADR 0160's existing readiness checks, blocker checks, and explicit Run authorization remain in force.
3. **A retained, manually refreshed snapshot.** Each repository retains its last successful graph and refresh timestamp across page reloads. Reopening the page shows that saved graph without contacting GitHub; only the operator's Refresh action fetches a new graph. A failed refresh leaves the previous graph and timestamp visible with an error.
4. **GitHub owns dependency declarations.** Use GitHub's native blocking relationships, consistent with ADR 0160. Mentions in Issue descriptions and parent/sub-issue relationships alone do not create dependency edges.
5. **Complete open-issue coverage with direct blocker context.** Include open Issues with no dependencies. Also show directly referenced blockers that are closed or belong to another repository, clearly distinguished as context. Do not recursively explore other repositories.
6. **Prerequisite-to-dependent arrows.** If Issue #20 depends on Issue #10, show `#10 → #20`, meaning “#10 blocks #20,” with a legend. Nodes show Issue numbers and titles and open the internal issue page described below; **Open on GitHub** is a secondary action there. The diagram supports zoom and pan.
7. **Publish a complete refresh or retain the previous snapshot.** Refresh fetches every page of open Issues and their dependency data before replacing the saved graph. A failure partway through does not publish partial results. Show progress during refresh and an explicit empty state when there are no open Issues.
8. **Graph and Inbox refresh independently.** The graph has its own Refresh button and timestamp. Its refresh does not refresh the Automation Inbox, and Inbox refresh does not refresh the graph. Their separate timestamps make the difference in freshness visible.
9. **The Factory Backend owns the shared snapshot.** One durable snapshot per repository is shared by all operators of that Factory Dashboard and survives browser reloads and backend restarts. Operators see the latest successful refresh rather than a browser-specific copy. Reading the saved snapshot does not contact GitHub.
10. **Preserve and diagnose cycles.** If the returned dependency data contains a cycle, preserve its relationships and highlight the cycle's nodes and edges with a warning. Do not hide relationships or automatically modify GitHub.
11. **Dependency status is not execution readiness.** Distinguish “No open blockers” from “Ready to run.” Show dependency status separately from a `ready-for-agent` badge. Closed blockers appear resolved; an open Issue with no unresolved blockers may still fail execution checks. The Inbox remains responsible for execution eligibility.
12. **A dedicated panel above the Inbox.** Place the graph in its own collapsible panel above the Issue Inbox, expanded by default, using the existing repository selector. Include the graph's Refresh button, timestamp, legend, and diagram controls. Before the first successful refresh, show “No saved graph—click Refresh.”

## Internal issue-page navigation extension

[ADR 0170](0170-issue-verification-sessions-precede-reviewed-actions.md) adds the internal Issue Workspace. It changes where a graph node goes, not what the graph means.

- Every node has an internal destination: the Issue Workspace at `/automations/issues/<number>?repo=<owner/name>`. This includes open Issues, closed blocks shown as context, and cross-repository context nodes. The node list and the rendered diagram use the same internal links.
- **Open on GitHub** remains available on the issue page as a secondary, deliberate action. A graph node or issue-page failure never redirects to GitHub automatically; missing or inaccessible details produce an in-dashboard error with an optional GitHub link.
- Dependency links inside the issue page also open internal issue pages, including closed and cross-repository context.
- **Back to graph** restores the originating repository at `/automations?repo=<owner/name>` so the same retained graph is visible.
- The graph remains a retained, manually refreshed snapshot with its own timestamp. Opening an Issue, reading its detail, refreshing the Issue, or applying a reviewed Close/Update/Implement does not refresh the graph, and the graph's timestamp still describes its last successful manual refresh.
- The graph remains informational. Internal navigation and issue-page verification do not change execution eligibility, the Inbox's `ready-for-agent` filter, or the separate Inbox refresh.

## Scope consequences

The Automation Inbox keeps its `ready-for-agent` filter and existing execution checks. The graph does not expand the Inbox or provide another Run action. PRs are not Issue nodes. Every open Issue in the selected repository contributes its direct blocking relationships, so chains among those Issues are visible without separately crawling them. Closed or external blockers provide direct context; the graph does not claim to have fetched those contextual Issues' own dependency lists. External nodes must identify their repository as well as their Issue number.

A successful empty refresh replaces the old snapshot with the explicit no-open-Issues state. A failed initial refresh shows an error with no saved graph. After any later refresh failure, the graph and timestamp still describe the last successful refresh, not the failed attempt. Until another successful manual refresh, the diagram remains a historical view rather than a guarantee of current execution eligibility.

## Amendment: one Issues snapshot (ADR 0176)

[ADR 0176](0176-one-issues-browser-and-shared-repository-settings.md) makes the retained graph the **Dependencies** view of one **Issues snapshot** that also serves **List**. One **Refresh Issues** action replaces the complete snapshot; opening an Issue, changing views, or reviewing it never refreshes the snapshot. The failure behavior, manual refresh, independent timestamps, GitHub-owned relationships, and informational-only contract stay as decided above.
