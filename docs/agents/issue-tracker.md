# Issue tracker: GitHub

Issues and specs for this repo live as GitHub issues. Use the `gh` CLI for all operations.

## Conventions

- **Issue type**: choose the GitHub Issue type from the issue kind before creating:
  - bug issue → `Bug`;
  - ordinary request, idea, or new functionality → `Feature`;
  - specific implementation, cleanup, or refactor work or decision issue → `Task`.
  For an ordinary design/work issue, the agent chooses `Feature` or `Task` from the issue's content using this mapping; the caller does not choose it.
- **Create an issue**: set `title`, the exact multiline `body`, explicit `labels`, and `type` in one REST request so GitHub validates the type during creation. Assemble a JSON payload from the body file and send it with `gh api --method POST repos/<owner>/<repo>/issues --input -`:

  ```bash
  jq -n --rawfile body <body-file> --arg title "<title>" \
    --argjson labels '["ready-for-agent"]' --arg type "<Issue type>" \
    '{title: $title, body: $body, labels: $labels, type: $type}' |
    gh api --method POST repos/<owner>/<repo>/issues --input -
  ```

  Do not pre-query repository Issue types or use `gh issue create --type`, which creates the issue before setting its type. If GitHub returns HTTP 422, it created no issue; retry the same request once without `type`. If that untyped retry fails, or GitHub returns any other error (not 422), make no further attempt and return the error. Verify the returned `type` matches the requested type: GitHub silently drops `type` without push access, so report a created issue without its type and never retry or duplicate it.
- **Read an issue**: `gh issue view <number> --json number,title,body,labels,comments`.
- **List issues**: `gh issue list --state open --json number,title,body,labels,comments --jq '[.[] | {number, title, body, labels: [.labels[].name], comments: [.comments[].body]}]'` with appropriate `--label` and `--state` filters.
- **Make an issue a sub-issue of a parent**: after creating it, use `gh issue edit <parent> --add-sub-issue <child>` (`gh` 2.94+). Older `gh`: `gh api --method POST repos/<owner>/<repo>/issues/<parent>/sub_issues -F sub_issue_id=<child-db-id>` (database id, as in **Blocking** below). Without sub-issues, put `Part of #<parent>` at the top of the child body.
- **Blocking**: GitHub's **native issue dependencies**, the canonical, UI-visible representation. Add an edge after creation with `gh issue edit <child> --add-blocked-by <blocker>` or remove it with `gh issue edit <child> --remove-blocked-by <blocker>` (`gh` 2.94+, accepts issue number or URL). Older `gh`: add with `gh api --method POST repos/<owner>/<repo>/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>` and remove with `gh api --method DELETE repos/<owner>/<repo>/issues/<child>/dependencies/blocked_by/<blocker-db-id>`, where `<blocker-db-id>` is the blocker's numeric **database id** (`gh api repos/<owner>/<repo>/issues/<n> --jq .id`, _not_ the `#number` or `node_id`). Dependency edits must run and be confirmed successful before posting any comment claiming the edge changed. Where dependencies aren't available, fall back to a `Blocked by: #<n>, #<n>` line at the top of the child body. A ticket is unblocked when every blocker is closed. An open native blocker or remaining scope routed to an open origin issue that gates any required part carries the `waiting-on-issue` cause label (beside `ready-for-agent` when another part is startable, or alone when nothing can start), with the blocking issue(s) named in the body ([`triage-labels.md`](triage-labels.md)).
- **Count open blockers**: `gh api repos/<owner>/<repo>/issues/<n> --jq .issue_dependencies_summary.blocked_by` (open blockers only; 0 means startable). `gh issue view <n> --json blockedBy` also lists closed blockers, so filter it: `--jq '[.blockedBy.nodes[] | select(.state == "OPEN")] | length'`.
- **Comment on an issue**: `gh issue comment <number> --body "..."`
- **Apply / remove labels**: `gh issue edit <number> --add-label "..."` / `--remove-label "..."`
- **Label at creation**: every new issue or PR carries `ready-for-agent` when at least one part is startable, or its applicable cause label(s) (`needs-operator`, `waiting-on-issue`, `waiting-for-deployment`) when nothing can start ([`triage-labels.md`](triage-labels.md)): include the label(s) in the typed create payload (`labels`), and use `gh pr create --label ready-for-agent ...` for PRs (or the applicable cause label(s) when nothing can start). Change a PR's labels with `gh pr edit <number> --add-label "..."` / `--remove-label "..."`.
- **Close**: post the explanation with `gh issue comment <number> --body "..."`, then `gh issue close <number>`. On an already-closed issue, `gh issue close --comment` drops the comment and still exits 0.

Infer the repo from `git remote -v`; `gh` does this automatically when run inside a clone.

File issues only into the user's own repo. Never file into `mattpocock/skills` (the repo these skills come from) unless the user owns it. In a fork, `gh` can default to the upstream parent, so before the first `gh issue create` of a session, check the target with `gh repo view --json nameWithOwner` and confirm it with the user if it is not their repo.

## When a skill says "publish to the issue tracker"

Create a GitHub issue.

## When a skill says "fetch the relevant ticket"

Read it as in **Read an issue** above.
