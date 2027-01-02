"""Keep the no-count repeat contract aligned across docs, skills, ADRs and readme."""

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "docs/agents/pending-work.md"
SKILLS = ROOT / ".agents/skills"
ADR_0237 = ROOT / "docs/adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md"
ADR_0242 = ROOT / "docs/adr/0242-complete-live-verification-deploys-and-verifies.md"
ADR_0252 = ROOT / "docs/adr/0252-merge-complete-live-verification-into-complete-pending-work.md"
INDEX = ROOT / "docs/adr/index.md"
README = ROOT / "readme.md"


def test_repeat_rules_own_single_procedure_progress_and_singular_outcomes():
    text = CONTRACT.read_text()
    for phrase in (
        "## Repeat rules",
        "Repeat passes have no cross-skill handoff: no skill starts another skill's procedure or reads and follows another skill's procedure as a repeat pass; a later run is a separate invocation.",
        "A repeat pass belongs to the same invocation and never resets run-level limits or budgets.",
        "the at most two consolidated repair and focused re-review rounds per PR",
        "the single coordinated rollout and its declared deadline and attempt limit",
        "one final report, one Agent Feedback submission after the final merge, and one final safety-net claim release",
        "**Per-batch claim release.**",
        "releases via `release-own` right after the batch's processed gate finishes and before moving to the next batch",
        "Concurrent runs may pick up released items immediately.",
        "walk --exclude-ids <n,...>",
        "clearing `waiting-on-issue` and applying `ready-for-agent`",
        "tracks released IDs in memory to skip them on later queue scans and remaining targeted IDs in the same run",
        "stay claimed across remaining Phase 1 batches and release when their Phase 2 batch completes",
        "If a per-batch `release-own` exits `1`, keep those failed IDs recorded as still held, report them, still exclude them from later batches in this run, and retry releasing them in the final safety-net `release-own`.",
        "Never wait, sleep or poll for future work. A pass that makes no durable progress ends the run.",
        "only when the pass made durable progress",
        "An unchanged pending operator request is not durable progress.",
        "`complete-pending-work` Phase 1 (triage and delivery).**",
        "With `count` omitted, it repeats its own procedure while another free item in its deploy claim sets can make progress now, within the invocation's one coordinated rollout and its declared deadline and attempt limit.",
        "A pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted limits stops and reports them.",
        "A failed check's `ready-for-agent` bug issue waits for a later `complete-pending-work` run, not the same invocation.",
        "`list-operator-decisions`.** Claims **1 grouped work item per batch** via `claim-ids --select open --ids <n>`",
        "filter to pending operator requests ranked by `conflict-cache rank`",
        "max 5 questions per round via `detailed-questions`, no upper cap on rounds",
        "immediately after each round before presenting Round N+1",
        "newly raised follow-up `Status: pending` blocks in place",
        "releases every member in the completed batch (including `linked_issues` and `linked_prs`) and any outside-batch conflict-check claims via `release-own` right after the processed gate finishes and before moving to the next item (or next targeted ID)",
        "re-scans unclaimed open items (excluding the in-run released set) for the next single grouped work item (`batch = 1`)",
        "Never re-asks skipped/unanswered items or clear declines in the same run",
        "trigger in-session investigation",
        "no per-item round cap",
        "no per-step, per-run cap",
    ):
        assert phrase in text, f"pending-work.md lost repeat rule: {phrase}"
    assert "re-asks unanswered/ambiguous/declined" not in text


def test_complete_and_list_skills_reference_repeat_rules_and_drop_the_old_operator_split():
    complete = (SKILLS / "complete-pending-work/SKILL.md").read_text()
    listed = (SKILLS / "list-operator-decisions/SKILL.md").read_text()
    assert not (SKILLS / "complete-live-verification").exists()
    assert not (SKILLS / "create-pending-work").exists()
    assert "../../../docs/agents/pending-work.md#repeat-rules" in complete
    assert "a run never starts another" not in complete
    assert "a run stops when a walk claims nothing" not in complete
    assert "Only `list-operator-decisions` asks the operator" in CONTRACT.read_text()
    for phrase in (
        "bounded claim rounds",
        "Run-level outcomes remain singular across all claim rounds",
        "one final safety-net claim release",
        "## Phase 1: Triage and delivery",
        "## Phase 2: Deploy and verify (only with `deploy`)",
        "Record run outcomes, report and release (once after the final pass)",
        "starts no repeat pass beyond it",
        "never wait, sleep or poll for future work",
        "while another free item in its deploy claim sets can make progress now",
        "within the invocation's one coordinated rollout",
        "asks nothing",
        "never performs an operator step",
        "waits for a later `complete-pending-work` run, not the same invocation",
        "makes no durable progress stops even if a failed walk left a free open item",
        "failed and held items",
    ):
        assert phrase in complete, f"complete-pending-work lost repeat rule: {phrase}"
    for phrase in (
        "no longer claim-free",
        "T3CODE_THREAD_ID",
        "claim-ids --repo <owner/name> --select open --ids <n>",
        "reconcile-work-items",
        "1 grouped work item",
        "Action state: obsolete",
        "Status: obsolete",
        "release-own",
        "Usage: list-operator-decisions [count | #<id> ...]",
        "multi-round",
        "before presenting Round N+1",
        "Status: pending",
        "same originating item body",
        "Filter to open work items with at least one pending operator question",
        "detailed-questions",
        "detailed-operator-steps",
        "S1",
        "shared 5-prompt-per-round cap (`Q` + `S` ≤ 5)",
        "in-session investigation",
        "no per-item clarifying-follow-up round cap",
        "../../../docs/agents/pending-work.md",
    ):
        assert phrase in listed, f"list-operator-decisions lost rule: {phrase}"
    assert "no re-asking unanswered, ambiguous, or declined" not in listed
    steps = (SKILLS / "detailed-operator-steps/SKILL.md").read_text()
    for name, text in (
        ("list-operator-decisions", listed),
        ("detailed-operator-steps", steps),
    ):
        assert "uncapped" not in text.lower(), f"{name} kept stale uncapped wording"
        assert "outside `detailed-questions`' 5-question cap" not in text, (
            f"{name} kept stale outside-5-question-cap wording"
        )
        assert "once in Round 1" not in text, f"{name} kept stale once-in-Round-1 wording"


def test_repeat_amendments_and_status_summaries_agree():
    adr_0237 = ADR_0237.read_text()
    for phrase in (
        "## Amendment: no-count repeat is per skill (2026-12-29)",
        "Q1 settled: each skill only repeats its own procedure.",
        "Q2 settled that the separate verification skill stayed argument-free",
        "replaces it with `complete-pending-work` deploy mode, whose optional `count` and `deploy` flag are parsed together in either order.",
        "Explicit count stays bounded.",
        "Never wait, sleep or poll for future work. A pass that makes no durable progress ends the run.",
        "No skill starts another skill's procedure or reads and follows another skill's procedure as a repeat pass.",
        "**Amended by** [ADR 0254]",
    ):
        assert phrase in adr_0237, f"ADR 0237 lost repeat amendment rule: {phrase}"
    adr_0242 = ADR_0242.read_text()
    for phrase in (
        "## Amendment: merged into Complete Pending Work (ADR 0252)",
        "supersedes decision 1 and retires the separate verification skill",
        "deploy mode carries this ADR's operator-invoked verification procedure",
        "never verifies or performs operator steps",
        "Legacy verification issues, their body format and marker, `only-live-verification`, the legacy claim selection and linked-group skip are retired",
    ):
        assert phrase in adr_0242, f"ADR 0242 lost repeat amendment rule: {phrase}"
    adr_0252 = ADR_0252.read_text()
    for phrase in (
        "Merge Complete Live Verification Into Complete Pending Work",
        "`$complete-pending-work [count] [deploy]` accepts an optional positive integer `count` and optional flag `deploy`, in either order.",
        "prints exactly `Usage: complete-pending-work [count] [deploy]` and changes nothing.",
        "Claim only the combined deploy set: free open `waiting-for-deployment` issues and free open `approved-action-pending` PRs and issues, ready or blocked.",
        "Never apply `approved-action-pending` itself.",
        "`create-pending-work` is the only skill that asks the operator.",
        "`only-live-verification`, legacy Live Verification Issues and their handling are completely retired",
        "A linked group claimed together counts as one selected work item for the cap.",
        "**Amended by** [ADR 0254]",
    ):
        assert phrase in adr_0252, f"ADR 0252 lost settled rule: {phrase}"
    rows = {
        line.split(" | ")[0]: line
        for line in INDEX.read_text().splitlines()
        if line.startswith("| **0237**")
        or line.startswith("| **0242**")
        or line.startswith("| **0252**")
        or line.startswith("| **0254**")
    }
    assert "Amended 2026-12-29" in rows["| **0237**"], "ADR 0237 index summary lost repeat amendment"
    assert "Amended 2026-12-30" in rows["| **0237**"], "ADR 0237 index summary lost targeted-ID amendment"
    assert "Amended 2026-12-29" in rows["| **0242**"], "ADR 0242 index summary lost repeat amendment"
    assert "Merge Complete Live Verification Into Complete Pending Work" in rows["| **0252**"]
    assert "Amended by" in rows["| **0252**"] or "Amends" in rows["| **0252**"]
    assert "Amended 2026-12-30" in rows["| **0252**"], "ADR 0252 index summary lost targeted-ID amendment"
    assert "Merge Create Pending Work Into Complete Pending Work" in rows["| **0254**"]
    assert "list-operator-decisions" in rows["| **0254**"]
    assert "Amended 2026-12-31" in rows["| **0254**"]
    assert "2027-01-01" in rows["| **0254**"]
    readme = README.read_text()
    for phrase in (
        "no cross-skill handoff",
        "When count is omitted, Phase 1 repeats in the same run only when the pass made durable progress",
        "Phase 2 repeats only Phase 2 while another free item in its deploy claim sets can make progress now",
        "a failed check's ready bug issue waits for a later `complete-pending-work` run, not the same invocation",
    ):
        assert phrase in readme, f"readme lost repeat rule: {phrase}"


def test_deploy_phase_flow_files_failures_before_updates():
    skill = (SKILLS / "complete-pending-work/SKILL.md").read_text()
    flow = skill.split("```mermaid", 1)[1].split("```", 1)[0]
    assert 'P2D -->|"Neither"| P2H["Phase 2.7: file failures and record operator requests"]' in flow
    assert "P2H --> P2I" in flow
    assert 'P2D -->|"Neither"| P2I' not in flow
    assert "Phase 2.8: update items, labels and operator requests; keep waiting-for-deployment on unmerged Phase 1 items" in flow


def test_complete_pending_work_repeat_requires_durable_progress():
    skill = (SKILLS / "complete-pending-work/SKILL.md").read_text()
    flow = skill.split("```mermaid", 1)[1].split("```", 1)[0]
    assert 'G -->|"Omitted count, free open work and durable progress"| B' in flow
    assert "no durable progress (even if a failed walk left free work)" in flow
    assert "if a free `ready-for-agent` item exists after this update pass" not in skill
    for text, name in (
        (skill, "complete-pending-work skill"),
        (CONTRACT.read_text(), "pending-work contract"),
        (README.read_text(), "readme"),
    ):
        assert "makes no durable progress stops even if a failed walk left a free open item" in text, (
            f"{name} lost the no-durable-progress stop"
        )
        assert "failed and held items" in text, f"{name} stopped reporting failed and held items"
        assert "full pass frees no further ready work" not in text
    assert "makes no durable progress stops even if a failed walk left a free ready item" in ADR_0237.read_text()


def test_complete_pending_work_modes_arguments_and_operator_label_ownership():
    skill = (ROOT / ".agents/skills/complete-pending-work/SKILL.md").read_text()
    listed = (ROOT / ".agents/skills/list-operator-decisions/SKILL.md").read_text()
    contract = (ROOT / "docs/agents/pending-work.md").read_text()
    labels = (ROOT / "docs/agents/triage-labels.md").read_text()
    readme = (ROOT / "readme.md").read_text()
    for phrase in (
        "$complete-pending-work [count | #<id> ...] [deploy]",
        "in either order",
        "Usage: complete-pending-work [count | #<id> ...] [deploy]",
        "walk --select open --order oldest",
        "walk --select deploy",
        "waiting-for-deployment",
        "approved-action-pending",
        "owns every workflow state and cause label lifecycle on items it handles",
        "never asks the operator",
        "verifies reported-done operator steps read-only",
        "never performs an operator step",
        "clearing `needs-operator`",
        "one coordinated rollout",
        "one individual `ready-for-agent`",
        "waits for a later `complete-pending-work` run, not the same invocation",
        "No new decision issues are published",
    ):
        assert phrase in skill, f"complete-pending-work skill lost merged-mode rule: {phrase}"
    for phrase in (
        "Only `list-operator-decisions` asks the operator",
        "$complete-pending-work [count | #<id> ...] [deploy]",
        "Usage: complete-pending-work [count | #<id> ...] [deploy]",
        "writes issues, item bodies, comments, labels, checklist ticks and closures",
        "verify reported-done operator steps read-only",
        "manage this label through `reconcile-work-items`",
        "`walk --select deploy` claims the combined deploy claim set",
        "shared run-wide `count` cap across both phases",
        "clears `approved-action-pending` once the action is `done` or `obsolete`",
        "clears `needs-operator` when no operator decision, unanswered/declined approval, or pending operator step remains",
        "clears `waiting-for-deployment` from each claimed issue after the rollout has run or failed with its blocker recorded (keeping it on any item whose required code failed to merge in Phase 1)",
        "retires the separate verification issue and its label",
        "standalone or cross-item decisions with no single owning open item",
    ):
        assert phrase in contract, f"pending-work contract lost merged-mode rule: {phrase}"
    for phrase in (
        "reconcile-work-items",
        "never edits repository files, code, or branches",
        "never opens pull requests",
        "never merges",
        "never deploys",
        "never creates separate answer issues",
        "per-batch [conflict checks]",
        "bug-filing gate",
        "standalone or cross-item decisions",
        "never runs approved actions",
        "never performs manual operator steps",
        "release-own",
        "$list-operator-decisions",
    ):
        assert phrase in listed, f"list-operator-decisions lost rule: {phrase}"
    for phrase in (
        "`complete-pending-work` with `deploy`",
        "`list-operator-decisions` asks the operator and saves the answer",
        "either caller via `reconcile-work-items` verifies reported-done steps read-only",
        "either caller via `reconcile-work-items` applies it when a recorded approval is yes",
    ):
        assert phrase in labels, f"triage-labels lost operator-label ownership rule: {phrase}"
    for phrase in (
        "$complete-pending-work [count | #<id> ...] [deploy]",
        "waiting-for-deployment",
        "approved-action-pending",
        "clears `approved-action-pending`",
        "operator-invoked companion",
        "newly discovered request recording in item bodies",
        "standalone or cross-item decisions with no single owning open item",
    ):
        assert phrase in readme, f"readme lost merged-mode rule: {phrase}"


def test_stop_message_drain_and_in_hand_work_contract():
    contract = CONTRACT.read_text(encoding="utf-8")
    skill = (SKILLS / "complete-pending-work/SKILL.md").read_text(encoding="utf-8")
    readme = README.read_text(encoding="utf-8")
    adr_0237 = ADR_0237.read_text(encoding="utf-8")
    index = INDEX.read_text(encoding="utf-8")

    for phrase in (
        "**Stop message and in-hand work (`complete-pending-work`).**",
        "thread.steerQueuedMessage",
        "sandboxes/shared/t3-keybindings.json",
        "distinct from T3 Code's hard stop button and from operator answers or step reports recorded in item bodies",
        "Unrelated user messages do not trigger drain.",
        "never poll, wait, or sleep for messages",
        "Reply once in chat:",
        "This one-time reply is a statement, not a question, and does not change the never-ask rule.",
        "distinct from selected or claimed work items",
        "**In-hand work** is only work already started — implementation, repair, review, merge, post-merge check, or a Phase 2 action or check already under way.",
        "Classification alone does not start an item.",
        "delivery PRs, bug-filing gate, repair budget, labels, and item updates; those records are not new work started by the run",
        "leave them untouched and release their claims in the final safety-net claim release for a later run (completed earlier batches were already released between batches)",
        "start no claim round, backlog refill, repeat pass, selection, `walk` claim, delivery of a new work item, or work on any issue or PR not already in hand",
        "start no deployment, approved action, or Phase 2 pass after the stop message",
        "finish that operation and verify the in-hand checks it belongs to",
        "Leave untouched Phase 2 items with `approved-action-pending` / `waiting-for-deployment` for a later run.",
        "one final record/report, one Agent Feedback submission after the final merge, and one final safety-net claim release",
        "states the stop, completed in-hand work, and items left for later",
        "No new invocation starts.",
    ):
        assert phrase in contract, f"pending-work.md lost stop-message rule: {phrase}"

    for phrase in (
        "../../../docs/agents/pending-work.md#repeat-rules",
        "stop-message drain rule",
        "is not a question and does not change this rule",
        "thread.steerQueuedMessage",
        "If a stop message was received, start no further claim round, backlog refill, repeat pass, selection or `walk` claim",
        "step 7 applies work-item updates, operator request records, and label updates **only** to already-started **in-hand work**",
        "leave claimed-but-unstarted items untouched (even if classified), and skip claiming or relabeling newly unblocked items for a next walk that will not run",
        "Skipped when draining after a stop message (no new claims or relabeling of unstarted or outside-selection items).",
        "do **not** enter Phase 2 even when `deploy` was passed",
        "If a stop message was received, start no Phase 2 pass, run no `walk --select deploy`",
        "leave classified-but-unstarted items untouched and proceed to the final record/report/release step without pinning `main`, deploying, or starting actions",
        "If a stop message was received and nothing is already under way, skip pinning `main` and start no action or rollout",
        "If a stop message was received, start no new approved action.",
        "If a stop message was received, start no new deployment or rollout-dependent approved action.",
        "verify only the in-hand checks that belong to an already-under-way rollout or approved action",
        "record bugs, operator requests, and blockers in this step **only** for already-started **in-hand work**",
        "close, rewrite, or relabel **only** already-started **in-hand work** and leave untouched Phase 2 items",
        "If a stop message was received, start no further Phase 2 pass or `walk --select deploy`",
        "reporting those waiting items. A run draining after a stop message likewise stops and continues to the final record/report/release step",
        "when stopped by a user stop message: the stop, completed in-hand work, and items left for later",
    ):
        assert phrase in skill, f"complete-pending-work SKILL.md lost stop-message rule: {phrase}"

    for phrase in (
        "clear user stop message",
        "steered message",
        "hard stop button",
        "replies once in chat",
        "**in-hand work**",
        "claimed-but-unstarted items untouched",
        "approved-action-pending",
        "waiting-for-deployment",
        "completed in-hand work, and items left for later",
        "docs/agents/pending-work.md#repeat-rules",
    ):
        assert phrase in readme, f"readme.md lost stop-message rule: {phrase}"

    for phrase in (
        "**Amended 2026-12-31** (#1166)",
        "## Amendment: stop-message drain and in-hand work (2026-12-31)",
        "Q1 — In-hand work boundary (confirmed yes).",
        "Q2 — Deploy and Phase 2 boundary (confirmed yes).",
        "thread.steerQueuedMessage",
        "No runtime parser, claim-helper change, dashboard surface, or state store is added.",
        "ADR 0243",
        "ADR 0252",
        "ADR 0254",
    ):
        assert phrase in adr_0237, f"ADR 0237 lost stop-message amendment rule: {phrase}"

    row_0237 = next(line for line in index.splitlines() if line.startswith("| **0237**"))
    assert "Amended 2026-12-29" in row_0237
    assert "Amended 2026-12-30" in row_0237
    assert "Amended 2026-12-31" in row_0237
    assert "#1166" in row_0237
    assert "no runtime change" in row_0237

    retired = (
        "needs-info",
        "next-issue",
        "needs-live-verification",
        "needs-decision",
        "needs-operator-decision",
        "needs-operator-action",
        "complete-live-verification",
        "only-live-verification",
        "create-pending-work",
    )
    for path, text in (
        ("docs/agents/pending-work.md", contract),
        (".agents/skills/complete-pending-work/SKILL.md", skill),
        ("readme.md", readme),
    ):
        for word in retired:
            # Match whole label/skill tokens so needs-operator stays allowed
            pattern = rf"(?<![A-Za-z0-9_-]){re.escape(word)}(?![A-Za-z0-9_-])"
            assert not re.search(pattern, text), f"retired token {word!r} found in {path}"


def test_verification_contradiction_followup_repeat_and_ordering_contract():
    contract = CONTRACT.read_text(encoding="utf-8")
    skill = (SKILLS / "list-operator-decisions/SKILL.md").read_text(encoding="utf-8")
    adr_0254 = (ROOT / "docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md").read_text(encoding="utf-8")
    row_0254 = next(line for line in INDEX.read_text(encoding="utf-8").splitlines() if line.startswith("| **0254**"))
    repeat_rule = contract.split("- **`list-operator-decisions`.**", 1)[1].split("\n- **Stop message", 1)[0]
    for phrase in (
        "verification-contradiction follow-up `Q`",
        "no per-step, per-run cap",
        "newly supplied facts/evidence claiming completion",
        "distinct from missing or inconclusive evidence",
        'clear `"keep pending"` without a new completion claim or evidence does not re-trigger it',
        "follow-up `Q`s (including verification-contradiction follow-ups) → queued `Q`s oldest first → queued `S`s oldest first",
        "narrow exception of a verification-contradiction follow-up `Q`",
        "existing `detailed-questions` format",
        "no new `Status: pending` block",
        "Step 4 chat only",
    ):
        assert phrase in repeat_rule, f"pending-work.md repeat rule missing contradiction rule: {phrase}"
    for stale in ("single-clarification bound", "single clarification bound", "per contradicted step per run", "at most one clarifying"):
        assert stale not in repeat_rule, f"pending-work.md repeat rule kept removed bound: {stale}"
    for phrase in ("follow-up `Q`s first (verification-contradiction follow-up `Q`s queued by post-save read-only verification", "no per-step, per-run cap", "no per-item round cap", "never creates separate answer issues"):
        assert phrase in skill, f"list-operator-decisions missing lifted-cap rule: {phrase}"
    for stale in ("never files bug issues", "never creates decision issues", "never runs conflict checks", "single-clarification bound", "single clarification bound", "per contradicted step per run", "at most one clarifying"):
        assert stale not in skill, f"list-operator-decisions kept removed limit/bound: {stale}"
    for phrase in ("**Fifth follow-up amendment (2027-01-01)**", "**Ninth follow-up amendment (2027-01-01)**", "### Follow-up amendment (2027-01-01): verification-contradiction follow-up questions", "### Follow-up amendment (2027-01-01): unbounded follow-up clarification, conflict checks, bug filing, and standalone decision issues"):
        assert phrase in adr_0254, f"ADR 0254 missing amendment: {phrase}"
    new_amendment = adr_0254.split("### Follow-up amendment (2027-01-01): verification-contradiction follow-up questions", 1)[1]
    assert "never edits repository files, code, or branches" in new_amendment
    assert "never performs manual operator steps" in new_amendment
    assert "`reconcile-work-items` remains owner of read-only verification and label changes" in new_amendment
    assert "`changes no labels`" not in new_amendment
    for phrase in ("Ninth follow-up amendment (2027-01-01", "verification-contradiction follow-up `Q`", "standalone or cross-item decisions", "2027-01-01"):
        assert phrase in row_0254, f"docs/adr/index.md row 0254 missing: {phrase}"


def test_per_batch_claim_release_and_exclude_ids_contract():
    contract = CONTRACT.read_text(encoding="utf-8")
    complete = (SKILLS / "complete-pending-work/SKILL.md").read_text(encoding="utf-8")
    listed = (SKILLS / "list-operator-decisions/SKILL.md").read_text(encoding="utf-8")
    readme = README.read_text(encoding="utf-8")
    adr_0237 = ADR_0237.read_text(encoding="utf-8")
    adr_0254 = (ROOT / "docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md").read_text(encoding="utf-8")
    index = INDEX.read_text(encoding="utf-8")
    row_0237 = next(line for line in index.splitlines() if line.startswith("| **0237**"))
    row_0254 = next(line for line in index.splitlines() if line.startswith("| **0254**"))

    for phrase in (
        "--exclude-ids <n,...>",
        "omit `--exclude-ids` when empty",
        "remove that ID from this run's `--exclude-ids`",
        "conflict-check claims taken during this batch",
        "waiting-for-deployment` or `approved-action-pending",
        "If a per-batch `release-own` exits `1`, keep those failed IDs recorded as still held, report them, still add them to `--exclude-ids` for later batches in this run, and retry releasing them in the final safety-net `release-own`.",
        "Claims (final safety-net release).",
        "claims released per batch",
        "Phase 2 batch's claims",
    ):
        assert phrase in complete, f"complete-pending-work lost per-batch release rule: {phrase}"
    assert "Keep every claim held." not in complete
    assert "selected claims stay held across passes and both phases and release once at the end." not in complete

    for phrase in (
        "releasing each completed item's claims via `release-own` before moving to the next named ID",
        "skip claimed and in-run released IDs",
        "if `release-own` exits `1`, keep those failed IDs recorded as still held, report them, still skip them on later scans and targeted turns in this run, and retry releasing them in Step 4's final safety-net `release-own`",
        "Final safety-net claim release:",
        "claims released per batch",
    ):
        assert phrase in listed, f"list-operator-decisions lost per-batch release rule: {phrase}"
    assert "keep earlier batch claims held" not in listed
    assert "Keep all earlier batch claims held" not in listed

    for stale in (
        "Claims stay held.",
        "keeps earlier batch claims held until the single final",
        "holding earlier batch claims until the single final",
        "Selected-item and conflict-check claims stay held across repeat passes",
    ):
        assert stale not in contract, f"pending-work.md kept stale hold wording: {stale}"
    assert "removes an ID when a later batch's merge or closure directly unblocks it" in contract or "removing an ID when a later batch's merge or closure directly unblocks it" in contract
    assert "untouched targeted IDs are never claimed until their turn" in contract

    for phrase in (
        "walk --exclude-ids <n,...>",
        "directly unblocked IDs",
        "conflict-check claims",
        "final safety-net claim release",
        "untouched targeted IDs are never claimed until their turn",
        "skipped in memory on later queue scans",
    ):
        assert phrase in readme, f"readme.md lost per-batch release rule: {phrase}"
    assert "keeps earlier batch claims held" not in readme

    assert "## Amendment: release completed batch claims between batches (2027-01-01)" in adr_0237
    assert "**Amended 2027-01-01** (per-batch claim release, Q1–Q2 yes)" in adr_0237
    assert "### Follow-up amendment (2027-01-01): release completed batch claims between batches" in adr_0254
    assert "**Seventh follow-up amendment (2027-01-01)**" in adr_0254
    for row, name in ((row_0237, "0237"), (row_0254, "0254")):
        assert "per-batch" in row.lower() or "release" in row.lower(), f"row {name} missing release update"
        assert "walk --exclude-ids" in row, f"row {name} missing walk --exclude-ids"
        assert "safety-net `release-own`" in row, f"row {name} missing safety-net release-own"
