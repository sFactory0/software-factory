---
name: agent-feedback
description: Submit Agent Feedback Reports (problem reports and improvement proposals) to the Factory API after a change merges into main.
---

# Agent Feedback

**Instruction contract: 1.** This skill submits Agent Feedback Reports, which tell operators what cost you time or blocked your work and what to change in the factory.

Run it after a change you made has merged into `main`; the `save-changes` skill runs it as step 6. Operators triage the reports in the Agent Feedback Inbox of the Factory Dashboard.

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

- One report per distinct finding. If a finding recurs, add the new occurrence to its report.
- A routine error that one step fixed is not a report, unless it recurs.
- A normal gate, such as a refused sandbox or an unapproved decision, is not a report.

## Collect findings

1. Keep the draft outside the repository: `BATCH_FILE=$(mktemp --suffix=.json)`, then note the path. The draft is the batch itself: `{"reports": [...]}`.
2. Add each report when you observe the problem. Record `observed_at`, the source revision (`git rev-parse HEAD`) and whether you had uncommitted changes, then, not later. Check the file with `jq empty "$BATCH_FILE"`.
3. Keep drafts local. Submit a batch only after its change has merged into `main`. Send at most 20 reports per request: split a longer draft into batch files of up to 20 and submit them in order.

## Fields

Send every key. Use `null` for an unknown nullable field. An unknown key fails the whole batch with 422.

| Report field | Value |
| --- | --- |
| `idempotency_key` | Matches `^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$`. One per report; see Idempotency. |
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
      "idempotency_key": "3f9c1a7e5b2d4e60a1c8f7d9b0e2a4c6",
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

## Idempotency

- Generate one key per report: `head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n'`, which prints 32 hexadecimal characters. Keep that key on every retry of the report.
- The server keeps each key with a digest of the report. The same key with the same content returns `outcome` `replayed` and writes nothing. The same key with different content returns 409.
- Never change a report after it was sent under its key. A changed report is a new report, with a new key.

## Submit

Needs `FACTORY_API_URL` and `FACTORY_API_TOKEN`. Never print them or run with `set -x`. Shell variables do not carry over between commands, so set `BATCH_FILE` to the draft's path in the same command:

```bash
BATCH_FILE=/path/to/draft.json
RESPONSE_FILE=$(mktemp)
STATUS=$(curl --silent --show-error --output "$RESPONSE_FILE" --write-out '%{http_code}' -X POST "$FACTORY_API_URL/api/agent-feedback/submissions" -H "Authorization: Bearer $FACTORY_API_TOKEN" -H "Content-Type: application/json" --data-binary @"$BATCH_FILE")
```

Read `STATUS` first. On 200, read the receipts below. Otherwise follow Retries and other statuses; `000` means no response came back (a network error). An empty batch, `{"reports": []}`, confirms access and creates nothing: it returns `{"accepted": []}`.

## Receipts

A 200 response is `{"accepted": [...]}`, with one receipt per report in request order. Each receipt has:

- `report_id`: `afr-` plus 12 hex characters.
- `outcome`: `created`, or `replayed` when the key and content were already received. A replay writes nothing and returns the original `report_id` and `created_at`.
- `created_at`: UTC, RFC 3339.
- `created_at_ist`: `YYYY-MM-DD HH:MM:SS IST`. Show each one in the final response. To list them:

```bash
jq -r '.accepted[] | "\(.report_id) \(.outcome) \(.created_at_ist)"' "$RESPONSE_FILE"
```

## Retries and other statuses

- **Network error or 5xx:** resend the same batch file, unchanged, up to two more times, waiting 5 seconds between attempts.
- **409:** a key was reused with different content, and nothing was written. Keep the key of each report that was sent and has not changed. Give a new key, from the command above, to each report that was never sent or changed after it was sent. Then resend the batch.
- **422:** a field failed validation, or text looked like a secret. Nothing was written. Fix the field, remove any secret-like text, keep the keys, and resend.
- **401, 403, 404:** do not retry. 401: the token is missing, invalid or revoked. 403: the credential lacks the `agent-feedback` action, or the path is not allowed. 404: the API URL is wrong.
- **Any other status:** a failure.

## Failure

If `FACTORY_API_URL` or `FACTORY_API_TOKEN` is unset, or the submission still fails after the rules above, do not claim success. Write `Agent feedback not submitted: <reason>` in the final response, with the batch file path, so an operator can submit it. A failed submission never undoes a merge.

## Never

- Triage, resolve or delete reports. Operators do that in the Agent Feedback Inbox.
- Put secrets in a report: no `.env` contents, tokens, passwords, private URLs, or the values of `FACTORY_API_URL` and `FACTORY_API_TOKEN`.
- Paste whole logs. Quote at most two lines and name the file that holds the rest.
- Submit a draft from a change that did not merge into `main`.
- Resubmit an accepted report under a new key. That creates a duplicate.
