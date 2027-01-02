"""Keep the bounded delivery and review cost contract aligned across skills, docs, ADR and index."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IMPLEMENT = ROOT / ".agents/skills/implement-work/SKILL.md"
COMPLETE = ROOT / ".agents/skills/complete-pending-work/SKILL.md"
CONTRACT = ROOT / "docs/agents/pending-work.md"
README = ROOT / "readme.md"
ADR_0237 = ROOT / "docs/adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md"
ADR_0256 = ROOT / "docs/adr/0256-bound-complete-pending-work-delivery-and-review-cost.md"
INDEX = ROOT / "docs/adr/index.md"
MKDOCS = ROOT / "mkdocs.yml"
DEPLOY = ROOT / ".agents/skills/deploy-core-factory-stack/SKILL.md"


def test_writer_self_audit_checklist_and_handoff_boundary():
    text = IMPLEMENT.read_text(encoding="utf-8")
    prepare = text.split("## PREPARE — writing child", 1)[1].split("## REVIEW — caller coordinator", 1)[0]
    review = text.split("## REVIEW — caller coordinator", 1)[1].split("## MERGE — caller coordinator", 1)[0]
    for phrase in (
        "writer self-audit",
        "final PREPARE checklist",
        "Settled scope",
        "Affected checks and truthful evidence",
        "exact `On-demand tests:` line",
        "PR body, references and state label",
        "`Refs #<n>`",
        "never automatic closing keywords",
        "ADR and recorded-decision compliance",
        "Routine choices",
        "Complete delivery result",
        "stays in the handoff delivery result, not a new PR-body section",
        "independent review remains required",
        "does not replace it or consume a review round",
        "dispatches review only after the writer's self-audit passes or the writer discloses a blocker",
    ):
        assert phrase in prepare, f"implement-work PREPARE lost self-audit rule: {phrase}"
    assert "Dispatch review only after the writer's self-audit passes or discloses a blocker" in review
    assert "## Writer self-audit" not in text, "self-audit must stay in the handoff result, not become a PR-body section"


def test_focused_review_default_and_changed_hunks_only_re_review():
    implement_text = IMPLEMENT.read_text(encoding="utf-8")
    contract_text = CONTRACT.read_text(encoding="utf-8")
    for name, text in (("implement-work", implement_text), ("pending-work", contract_text)):
        for phrase in (
            "one independent focused reviewer",
            "actual diff, agreed scope, acceptance criteria, relevant ADRs and recorded decisions",
            "check evidence",
            "blocking-finding definition",
            "parallel slice reviewers only for a large PR",
            "multiple independently reviewable slices/subsystems or a diff too large for one reviewer's context",
            "their reports still form one review round",
            "one initial independent review round per PR",
            "at most two consolidated repair + focused re-review rounds per PR",
            "Only blocking findings require repair or re-review",
            "remaining blocking findings leave the PR open as a rare exception with a concrete blocker",
            "focused re-review is changed-hunks-only",
            "prior blocking findings and their resolutions",
            "`git diff <last-reviewed-head>..<new-head>`",
            "directly affected callers and tests",
            "required checks and evidence on the new head",
            "Untouched hunks keep their prior verdict",
            "clean sync needs no review",
            "one-initial-review and at-most-two consolidated repair + focused re-review round caps",
            "blocking-only rule and the rare-exception stop unchanged",
        ):
            assert phrase in text, f"{name} lost focused-review/re-review rule: {phrase}"

    step4 = COMPLETE.read_text(encoding="utf-8").split("### 4. Review and merge", 1)[1].split(
        "### 5. Handle bugs", 1
    )[0]
    for phrase in (
        "Dispatch review only after the writer self-audit passes or discloses a blocker",
        "focused-review default",
        "changed-hunks-only re-review",
        "blocking-only repair rule",
        "one-initial-review and at-most-two consolidated repair/re-review round caps",
        "rare-exception stop",
        "shared [merge gate](../../../docs/agents/pending-work.md#merge-gate)",
    ):
        assert phrase in step4, f"complete-pending-work Step 4 lost aligned review rule: {phrase}"
    assert "issues affecting correctness, security or privacy, data loss" not in step4, (
        "complete-pending-work Step 4 duplicated the blocking-finding definition instead of referencing its owner"
    )


def test_two_delivery_lanes_with_serial_merges_preserve_run_limits():
    for name, path in (("pending-work", CONTRACT), ("complete-pending-work", COMPLETE)):
        text = path.read_text(encoding="utf-8")
        for phrase in (
            "at most two active independent delivery lanes",
            "Each lane owns one independent change set/PR",
            "PREPARE",
            "writer self-audit",
            "review, repair and ready-to-merge",
            "queued independent change sets start when a lane frees",
            "independent under the",
            "conflict check",
            "isolated worktrees",
            "one PR owner per branch",
            "Per-PR caps, claims, `count`, rollout budgets, nested delegation, final report, feedback and claim release",
        ):
            assert phrase in text, f"{name} lost delivery-lane rule: {phrase}"

    contract_text = CONTRACT.read_text(encoding="utf-8")
    merge_gate = contract_text.split("## Merge gate", 1)[1]
    assert "Merge one PR at a time across lanes, newest by `createdAt` first" in merge_gate
    assert "under the [merge lock](#work-claims)" in merge_gate
    complete_text = COMPLETE.read_text(encoding="utf-8")
    step4 = complete_text.split("### 4. Review and merge", 1)[1].split("### 5. Handle bugs", 1)[0]
    assert "Merge one ready PR at a time across lanes, newest `createdAt` first unless a resolved conflict orders otherwise" in step4
    assert "under the [merge lock](../../../docs/agents/pending-work.md#work-claims)" in step4
    assert "no wrap" not in step4.lower() and "do not wrap it in another lock" in step4
    flow = complete_text.split("```mermaid", 1)[1].split("```", 1)[0]
    assert "at most 2 active independent lanes" in flow
    assert "one PR at a time" in flow
    assert "the at most two consolidated repair and focused re-review rounds per PR" in contract_text
    assert "one final report, one Agent Feedback submission after the final merge, and one final safety-net claim release" in contract_text


def test_targeted_id_cap_is_scoped_to_complete_pending_work():
    complete_text = COMPLETE.read_text(encoding="utf-8")
    contract_text = CONTRACT.read_text(encoding="utf-8")
    readme = README.read_text(encoding="utf-8")
    for name, text in (
        ("complete-pending-work", complete_text),
        ("pending-work", contract_text),
        ("readme", readme),
    ):
        for phrase in (
            "at most 4",
            "more than 4",
            "refused before claiming with zero writes",
            "--max-ids 4",
        ):
            assert phrase in text, f"{name} lost targeted-ID cap rule: {phrase}"
    assert "claim-ids --repo <owner/name> --select open --ids <n,...> --max-ids 4" in complete_text
    assert "claim-ids --select open --ids <n,...> --max-ids 4" in contract_text
    for phrase in (
        "targeted `#<id>` runs accept more than 4 IDs (unlike `complete-pending-work`)",
        "`list-operator-decisions` omits `--max-ids` and keeps accepting more than 4 targeted IDs, claiming, processing, and releasing them one named ID per turn (`1 grouped work item` at a time).",
    ):
        assert phrase in contract_text, f"pending-work lost list-operator-decisions per-ID targeting rule: {phrase}"
    assert "Targeted `#<id>` accepts more than 4 IDs (unlike `complete-pending-work`)" in readme


def test_adr_0256_amendment_index_navigation_and_links():
    assert ADR_0256.is_file(), "missing ADR 0256"
    adr = ADR_0256.read_text(encoding="utf-8")
    for phrase in (
        "# Bound Complete Pending Work Delivery and Review Cost",
        "Q1–Q2 confirmed 2027-01-01",
        "Amends [ADR 0237](0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md)",
        "writer self-audit",
        "handoff delivery result, not a new PR-body section",
        "independent focused reviewer",
        "changed-hunks-only",
        "at most two active independent delivery lanes",
        "at most 4 explicit `#<id>` IDs",
        "more than 4 is refused before claiming with zero writes",
        "`list-operator-decisions` omits `--max-ids`",
        "ADR 0187",
        "ADR 0243",
        "merge lock",
    ):
        assert phrase in adr, f"ADR 0256 missing policy rule: {phrase}"

    adr_0237 = ADR_0237.read_text(encoding="utf-8")
    assert "**Amended by** [ADR 0256](0256-bound-complete-pending-work-delivery-and-review-cost.md)" in adr_0237
    assert "## Amendment: bounded delivery and review cost (2027-01-01)" in adr_0237

    index = INDEX.read_text(encoding="utf-8")
    row_0256 = next(line for line in index.splitlines() if line.startswith("| **0256**"))
    for phrase in (
        "[Bound Complete Pending Work Delivery and Review Cost](0256-bound-complete-pending-work-delivery-and-review-cost.md)",
        "writer self-audit",
        "changed-hunks-only",
        "at most two active independent delivery lanes",
        "at-most-4 targeted",
        "list-operator-decisions",
    ):
        assert phrase in row_0256, f"docs/adr/index.md row 0256 missing: {phrase}"
    row_0237 = next(line for line in index.splitlines() if line.startswith("| **0237**"))
    assert "**Amended by** [ADR 0256](0256-bound-complete-pending-work-delivery-and-review-cost.md)" in row_0237
    assert "0256-bound-complete-pending-work-delivery-and-review-cost.md" in MKDOCS.read_text(encoding="utf-8")


def test_early_deploy_preflight_runs_read_only_before_claims_and_reports_without_asking():
    complete = COMPLETE.read_text(encoding="utf-8")
    deploy = DEPLOY.read_text(encoding="utf-8")
    contract = CONTRACT.read_text(encoding="utf-8")
    readme = README.read_text(encoding="utf-8")

    invocation = complete.split("## Invocation", 1)[1].split("## Flow", 1)[0]
    early = invocation.split("### Early deployment preflight", 1)[1]
    for phrase in (
        "Invalid arguments print exactly `Usage: complete-pending-work [count | #<id> ...] [deploy]` and change nothing, with no preflight",
        "After argument validation succeeds",
        "before claiming any item or making any GitHub write",
        "no `walk`, `claim-ids`, label, comment, or body edit, and no Phase 1 work",
        "every valid invocation that includes `deploy`",
        "queue or targeted, with `count` or omitted",
        "unconditionally even when no rollout would otherwise be needed",
        "Runner eligibility",
        "Admin Sandbox through the Factory Host",
        "non-admin sandbox fails",
        "Host-managed sandbox SSH key check on the Factory Host",
        "modal-sandbox sandbox-ssh --check --allow-missing",
        "`managed` passes",
        "`missing` is allowed before the first rollout",
        "generates the initial key pair on startup",
        "`legacy`",
        "manually saved public key with no generated private key",
        "Rotate SSH key",
        "never reuse `FACTORY_HOST_SSH_KEY`",
        "never edit any sandbox's `authorized_keys`",
        "stop the invocation immediately and report only in chat",
        "failed check and exact operator fix",
        "no work items were claimed or changed",
        "makes no issue changes",
        "no Phase 1, no Phase 2, no claim release, and no Agent Feedback",
        "do not ask a question, do not use a question tool or `AskUserQuestion`, and do not write to any issue",
        "`list-operator-decisions` remains the only skill that asks the operator",
        "If the early preflight passes, continue with the invocation unchanged",
        "The 40-character origin commit check and pinning `main` remain in Phase 2 after Phase 1's merges",
        "whose own step 1 preflight still runs again before any deployment or launch",
        "Invocations without `deploy` skip the early preflight",
    ):
        assert phrase in early, f"complete-pending-work early deploy preflight lost: {phrase}"

    for phrase in (
        "Never ask the operator a question, in chat or with the AskUserQuestion tool or any other question tool.",
        "The report-only stop when the early deployment preflight fails is also a report, not a question, and does not change the never-ask rule",
        "The one-time chat reply acknowledging a stop message",
        "does not change this rule",
        "A run whose early deployment preflight failed ends at the report-only stop before any claim or GitHub write",
        "no claims to release, no work-item changes, and no Agent Feedback",
        "Phase 2 still runs `deploy-core-factory-stack` and its own step 1 preflight (including the pinned-commit check) again before any deployment or launch",
        "the 40-character origin commit check and pinning `main` remain here after Phase 1's merges",
    ):
        assert phrase in complete, f"complete-pending-work lost deploy-preflight context: {phrase}"

    flow = complete.split("```mermaid", 1)[1].split("```", 1)[0]
    for phrase in (
        'A{"Valid arguments?"} -->|No| U',
        'DP{"deploy passed?"}',
        'PF["Read-only deployment preflight: runner eligibility and host-managed sandbox SSH key check (no claims, no writes)"]',
        'PF -->|"Fail: report-only stop"| PS',
        'PF -->|"Pass"| K',
        'DP -->|No| K',
        'PS["Report failed check and exact operator fix in chat; no claims or issue writes, no Phase 1 or Phase 2"]',
        'K -->|"Yes, #<id> ..."| T',
        'K -->|"Yes, queue run (count or omitted)"| B',
        'G -->|"Omitted count, free open work and durable progress"| B',
        "at most 2 active independent lanes",
        "one PR at a time",
    ):
        assert phrase in flow, f"complete-pending-work flow lost deploy-preflight gate: {phrase}"

    for name, text in (
        ("complete-pending-work", complete),
        ("deploy-core-factory-stack", deploy),
        ("pending-work", contract),
        ("readme", readme),
    ):
        for phrase in (
            "read-only deployment preflight",
            "after argument validation",
            "report-only chat message",
            "failed check and exact operator fix",
            "no issue changes",
            "not a question",
            "does not change the never-ask rule",
            "40-character origin commit check and pinning `main` remain in Phase 2",
            "runner eligibility",
            "host-managed sandbox SSH key",
            "step 1 preflight still runs again before any deployment or launch",
        ):
            assert phrase in text, f"{name} lost aligned deploy-preflight rule: {phrase}"

    for name, text in (
        ("complete-pending-work", complete),
        ("deploy-core-factory-stack", deploy),
        ("pending-work", contract),
    ):
        assert "before claiming any item" in text, f"{name} lost pre-claim deploy preflight rule"
    assert "before any claim or GitHub write" in readme, "readme lost pre-claim deploy preflight rule"

    for name, text in (
        ("complete-pending-work", complete),
        ("pending-work", contract),
        ("readme", readme),
    ):
        for phrase in (
            "modal-sandbox sandbox-ssh --check --allow-missing",
            "`managed`",
            "`missing`",
            "`legacy`",
            "Rotate SSH key",
            "Factory Settings → Host Defaults",
            "deploy-core-factory-stack",
        ):
            assert phrase in text, f"{name} lost deploy-preflight host-key rule: {phrase}"
    for name, text in (
        ("complete-pending-work", complete),
        ("pending-work", contract),
        ("readme", readme),
        ("deploy-core-factory-stack", deploy),
    ):
        assert "sandboxes/shared/ssh-key.pub" not in text, f"{name} still knows the removed SSH key fallback"

    for phrase in (
        "no Phase 1 or Phase 2",
        "no claim release and no Agent Feedback",
        "states that no work items were claimed or changed",
        "Only `list-operator-decisions` asks the operator",
    ):
        assert phrase in contract, f"pending-work lost deploy-preflight stop rule: {phrase}"
    for phrase in (
        "no Phase 1 or Phase 2",
        "The 40-character origin commit check and pinning `main` remain in Phase 2",
    ):
        assert phrase in readme, f"readme lost deploy-preflight stop rule: {phrase}"
    for phrase in (
        "that caller runs the read-only deployment preflight",
        "before claiming any item or writing any issue",
        "with no issue changes",
        "pinning `main` remain in Phase 2 at rollout",
        "this skill's own step 1 preflight still runs again before any deployment or launch",
    ):
        assert phrase in deploy, f"deploy-core-factory-stack lost early-caller preflight rule: {phrase}"
