---
name: agent-feedback
description: File GitHub issues for factory problems and improvement proposals after a change merges into main.
---

# Agent Feedback

**Instruction contract: 1.** This skill files Agent Feedback as GitHub issues through the Agent Feedback API. Tell operators:

- what cost you time or blocked your work;
- what to change in the factory.

Run it after a change you made has merged into `main`; the `save-changes` skill runs it as step 6.

- The API creates one GitHub issue per report on the factory repository and returns each issue URL.
- There is no inbox or local report store.

Boundary with bug reports:

- `agent-feedback` files GitHub issues after a change has merged into `main`.
- [`report-bug`](../report-bug/SKILL.md) is used at the moment a factory workflow fails; it asks the operator and never files an issue.

## When to file

File a **problem report** (`"type": "problem_report"`) when one of these cost time or blocked the work:

- a tool or command the work needed is missing or broken (`tooling`);
- an auto-formatter or hook overwrote your edits (`tooling`);
- a command failed because of the environment (Modal, Docker, the network, a credential, a stopped service), not because of your change (`environment`);
- instructions or context were missing, stale or too long to use (`agent_context`);
- a test or check was too slow for the change it covers (`test_performance`);
- an upload or artifact exceeded its size limit (`artifact_size`);
- the design made the change costly, such as tight coupling between modules (`architecture`).

File an **improvement proposal** (`"type": "improvement_proposal"`) for one concrete change to the factory, with its reason.

- One report per distinct finding. If a finding recurs, add the new occurrence to a new report.
- A routine error that one step fixed is not a report, unless it recurs.
- A normal gate, such as a refused sandbox or a declined operator confirmation, is not a report.

## Collect findings

1. Keep the draft outside the repository: `BATCH_FILE=$(mktemp --suffix=.json)`, then note the path. The draft is the batch itself: `{"reports": [...]}`.
2. Add each report when you observe the problem. Record `observed_at`, the source revision (`git rev-parse HEAD`) and whether you had uncommitted changes, then, not later. Check the file with `jq empty "$BATCH_FILE"`.
3. Keep drafts local. Submit a batch only after its change has merged into `main`. Send at most 20 reports per request: split a longer draft into batch files of up to 20 and submit them in order.

## Fields

- Send every key. Use `null` for an unknown nullable field.
- An unknown key fails the whole batch with 422.
- Each report becomes one GitHub issue.

| Report field | Value |
| --- | --- |
| `type` | `problem_report` or `improvement_proposal` |
| `category` | `tooling`, `environment`, `agent_context`, `test_performance`, `artifact_size`, `architecture` or `other` |
| `title` | 1–160 characters after trimming |
| `observation` | 1–4000 characters. Facts only. |
| `expected_behavior` | 1–2000 characters, or null |
| `impact` | 1–2000 characters |
| `suspected_cause` | 1–2000 characters, or null. Keep it apart from `observation`. |
| `evidence` | 1–4000 characters, or null. Quote at most two lines and name the file that holds the rest. |
| `recommendation` | 1–2000 characters, or null |
| `observed_at` | RFC 3339 datetime, or null: when the problem occurred. Use `date -u +%Y-%m-%dT%H:%M:%SZ`. |
| `provenance` | Object, required (below). |

| Provenance field | Value |
| --- | --- |
| `implementation_summary` | Required, 1–500 characters: the feature, fix or refactor under way when the observation arose. |
| `target_repository` | `owner/name` from the path of the `origin` remote, without `.git`, or null. Never copy the remote URL: it can hold credentials. |
| `branch` | 1–200 characters from `git branch --show-current`, or null. |
| `source_revision` | Hexadecimal, 7–64 characters: `git rev-parse HEAD` at observation, or null. |
| `uncommitted_changes` | `true` if `git status --porcelain` printed anything at observation, `false` if it printed nothing, or null. |
| `pull_request_url` | `https` URL of at most 300 characters: this change's pull request, or null. |
| `merge_commit` | Hexadecimal, 7–64 characters, or null. After the merge: `gh pr view <number> --json mergeCommit --jq .mergeCommit.oid`. |
| `sandbox_id` | 1–120 characters: `jq -r '.sandbox_id // empty' /etc/factory/workstation.json 2>/dev/null`, or null when that prints nothing. |

## Example batch

One problem report with provenance:

```json
{
  "reports": [
    {
      "type": "problem_report",
      "category": "tooling",
      "title": "Pre-commit formatter overwrote a staged edit",
      "observation": "After the edit to parse_config was staged, the pre-commit hook reformatted app/config.py and the staged edit was lost. Hook output: 'reformatted app/config.py'.",
      "expected_behavior": "The hook leaves staged edits in place, or it stops and names the file.",
      "impact": "The edit was reapplied by hand, which cost about 15 minutes of the run.",
      "suspected_cause": "The hook formats whole files rather than the changed lines.",
      "evidence": "Hook output: 'reformatted app/config.py'. Full output: /tmp/hook-run.log.",
      "recommendation": "Format only the changed lines, or refuse to rewrite a file with unstaged edits.",
      "observed_at": "2026-12-16T09:40:00Z",
      "provenance": {
        "implementation_summary": "Add retry handling to the config parser.",
        "target_repository": "sFactory0/software-factory",
        "branch": "t3/example-change",
        "source_revision": "0123456789abcdef0123456789abcdef01234567",
        "uncommitted_changes": false,
        "pull_request_url": "https://github.com/sFactory0/software-factory/pull/123",
        "merge_commit": "fedcba9876543210fedcba9876543210fedcba98",
        "sandbox_id": "sandbox-example"
      }
    }
  ]
}
```

## Submit

- Needs `FACTORY_API_URL` and `FACTORY_API_TOKEN`. Never print them or run with `set -x`.
- Shell variables do not carry over between commands, so set `BATCH_FILE` to the draft's path in the same command:

```bash
BATCH_FILE=/path/to/draft.json
RESPONSE_FILE=$(mktemp)
STATUS=$(curl --silent --show-error --output "$RESPONSE_FILE" --write-out '%{http_code}' -X POST "$FACTORY_API_URL/api/agent-feedback/submissions" -H "Authorization: Bearer $FACTORY_API_TOKEN" -H "Content-Type: application/json" --data-binary @"$BATCH_FILE")
```

Read `STATUS` first:

- On 200, read the created issues below.
- Otherwise follow [Retries and other statuses](#retries-and-other-statuses). `000` means no response came back (a network error).

## Created issues

A 200 response is `{"accepted": [...]}`, with one issue per report in request order. Each entry has:

- `title`: the report title used as the issue title.
- `issue_number`: the GitHub issue number.
- `issue_url`: the GitHub issue URL.

Show each issue URL in the final response. To list them:

```bash
jq -r '.accepted[] | "\(.issue_number) \(.issue_url)"' "$RESPONSE_FILE"
```

- Do not submit an empty batch.
- There are no retry receipts: sending the same report again creates another GitHub issue.

## Retries and other statuses

- **Network error or 5xx:** the request may have created some or all issues. Do not blindly resend. On 502, read `detail.accepted` in the response: those issues already exist; report their URLs and check GitHub before retrying anything else. If the outcome is unknown, report the failure with the batch file path.
- **422:** a field failed validation, or text looked like a secret. Nothing was created. Fix the field, remove any secret-like text, and resend.
- **503:** the Factory GitHub connection or factory repository is not configured. Nothing was created.
- **401, 403, 404:** do not retry. 401: the token is missing, invalid or revoked. 403: the credential lacks the `agent-feedback` action, or the path is not allowed. 404: the API URL is wrong.
- **Any other status:** a failure.

## Failure

If `FACTORY_API_URL` or `FACTORY_API_TOKEN` is unset, or the submission still fails after the rules above:

- Do not claim success.
- Write `Agent feedback not submitted: <reason>` in the final response, with the batch file path and any issue URLs already created, so an operator can finish it.
- A failed submission never undoes a merge.

## Never

- Triage, resolve, close or delete GitHub issues. GitHub is where operators handle them.
- Put secrets in a report: no `.env` contents, tokens, passwords, private URLs, or the values of `FACTORY_API_URL` and `FACTORY_API_TOKEN`.
- Paste whole logs. Quote at most two lines and name the file that holds the rest.
- Submit a draft from a change that did not merge into `main`.
- Resubmit a report that already has an issue URL.
