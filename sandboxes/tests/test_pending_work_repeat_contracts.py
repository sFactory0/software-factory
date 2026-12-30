"""Keep the no-count repeat contract aligned across docs, skills, ADRs and readme."""

from pathlib import Path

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
        "the single coordinated rollout and its declared deadline, request and retry budgets",
        "one final report, at most one pending-decision issue batch, one Agent Feedback submission after the final merge, and one final claim release stay singular across passes",
        "Selected-item and conflict-check claims stay held across repeat passes and release once at the final claim release.",
        "Never wait, sleep or poll for future work. A pass that makes no durable progress ends the run.",
        "One pass already claims every free eligible work item when `count` is omitted. It starts another pass only when the previous pass created or freed new free work this skill can make progress on now",
        "never re-asks an unanswered or declined operator decision and never re-handles an unchanged item",
        "With `count` omitted, another claim round runs in the same invocation before the final report, feedback and claim release only when the pass made durable progress — final work-item updates or closures directly unblocked, freed or created new ready work, or a walk claimed at least one item — and free ready work exists.",
        "A full pass that makes no durable progress stops even if a failed walk left a free ready item; it never repeats merely because an unclaimable free ready item remains, and reports failed and held items.",
        "With `count` omitted, it repeats its own procedure while another free item in its deploy claim sets can make progress now, within the invocation's one coordinated rollout and its declared deadline, request and retry budgets.",
        "A pass whose remaining items only wait on operator steps, open bug fixes, missing prerequisites or exhausted budgets stops and reports them.",
        "A failed check's `ready-for-agent` bug issue waits for a later `complete-pending-work` run, not the same invocation.",
    ):
        assert phrase in text, f"pending-work.md lost repeat rule: {phrase}"


def test_two_skills_reference_repeat_rules_and_drop_the_old_stop_contradiction():
    create = (SKILLS / "create-pending-work/SKILL.md").read_text()
    complete = (SKILLS / "complete-pending-work/SKILL.md").read_text()
    assert not (SKILLS / "complete-live-verification").exists()
    for text, name in (
        (create, "create-pending-work"),
        (complete, "complete-pending-work"),
    ):
        assert "../../../docs/agents/pending-work.md#repeat-rules" in text, f"{name} does not link repeat rules"
        assert "a run never starts another" not in text, f"{name} kept the old stop contradiction"
        assert "a run stops when a walk claims nothing" not in text, f"{name} kept the old walk stop rule"
    for phrase in (
        "an explicit `count` is one bounded pass",
        "Never re-ask an unanswered or declined operator decision and never re-handle an unchanged item",
        "release every claim this run made across every pass once",
    ):
        assert phrase in create, f"create-pending-work lost repeat rule: {phrase}"
    for phrase in (
        "bounded claim rounds",
        "Run-level outcomes remain singular across all claim rounds",
        "one final claim release",
        "## Phase 1: Delivery",
        "## Phase 2: Deploy and verify (only with `deploy`)",
        "Record run outcomes, report and release (once after the final pass)",
        "starts no repeat pass beyond it",
        "never wait, sleep or poll for future ready items",
        "while another free item in its deploy claim sets can make progress now",
        "within the invocation's one coordinated rollout",
        "asks nothing",
        "never verifies or performs operator steps",
        "waits for a later `complete-pending-work` run, not the same invocation",
    ):
        assert phrase in complete, f"complete-pending-work lost repeat rule: {phrase}"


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
    ):
        assert phrase in adr_0252, f"ADR 0252 lost settled rule: {phrase}"
    rows = {
        line.split(" | ")[0]: line
        for line in INDEX.read_text().splitlines()
        if line.startswith("| **0237**") or line.startswith("| **0242**") or line.startswith("| **0252**")
    }
    assert "Amended 2026-12-29" in rows["| **0237**"], "ADR 0237 index summary lost repeat amendment"
    assert "Amended 2026-12-30" in rows["| **0237**"], "ADR 0237 index summary lost targeted-ID amendment"
    assert "Amended 2026-12-29" in rows["| **0242**"], "ADR 0242 index summary lost repeat amendment"
    assert "Merge Complete Live Verification Into Complete Pending Work" in rows["| **0252**"]
    assert "Amended by" in rows["| **0252**"] or "Amends" in rows["| **0252**"]
    assert "Amended 2026-12-30" in rows["| **0252**"], "ADR 0252 index summary lost targeted-ID amendment"
    readme = README.read_text()
    for phrase in (
        "no cross-skill handoff",
        "when count is omitted it repeats only its own procedure when a pass created or freed new free work it can make progress on now",
        "Phase 2 repeats only Phase 2 while another free item in its deploy claim sets can make progress now",
        "a failed check's ready bug issue waits for a later `complete-pending-work` run, not the same invocation",
    ):
        assert phrase in readme, f"readme lost repeat rule: {phrase}"


def test_deploy_phase_flow_files_failures_before_updates():
    skill = (SKILLS / "complete-pending-work/SKILL.md").read_text()
    flow = skill.split("```mermaid", 1)[1].split("```", 1)[0]
    assert 'P2D -->|"Neither"| P2H["Phase 2.7: file failures, approvals and decisions"]' in flow
    assert "P2H --> P2I" in flow
    assert 'P2D -->|"Neither"| P2I' not in flow
    assert "Phase 2.8: update items; keep waiting-for-deployment on unmerged Phase 1 items" in flow


def test_complete_pending_work_repeat_requires_durable_progress():
    skill = (SKILLS / "complete-pending-work/SKILL.md").read_text()
    flow = skill.split("```mermaid", 1)[1].split("```", 1)[0]
    assert 'G -->|"Omitted count, free ready work and durable progress"| B' in flow
    assert "no durable progress (even if a failed walk left free ready work)" in flow
    assert "if a free `ready-for-agent` item exists after this update pass" not in skill
    for text, name in (
        (skill, "complete-pending-work skill"),
        (CONTRACT.read_text(), "pending-work contract"),
        (ADR_0237.read_text(), "ADR 0237"),
        (README.read_text(), "readme"),
    ):
        assert "makes no durable progress stops even if a failed walk left a free ready item" in text, (
            f"{name} lost the no-durable-progress stop"
        )
        assert "failed and held items" in text, f"{name} stopped reporting failed and held items"
        assert "full pass frees no further ready work" not in text


def test_complete_pending_work_modes_arguments_and_operator_label_ownership():
    skill = (ROOT / ".agents/skills/complete-pending-work/SKILL.md").read_text()
    contract = (ROOT / "docs/agents/pending-work.md").read_text()
    create = (ROOT / ".agents/skills/create-pending-work/SKILL.md").read_text()
    labels = (ROOT / "docs/agents/triage-labels.md").read_text()
    readme = (ROOT / "readme.md").read_text()
    for phrase in (
        "$complete-pending-work [count | #<id> ...] [deploy]",
        "in either order",
        "Usage: complete-pending-work [count | #<id> ...] [deploy]",
        "walk --repo <owner/name> --select deploy",
        "waiting-for-deployment",
        "approved-action-pending",
        "never clears `needs-operator-decision` or `needs-operator-action`",
        "one coordinated rollout",
        "one individual `ready-for-agent`",
        "waits for a later `complete-pending-work` run, not the same invocation",
        "never verify or perform operator steps",
    ):
        assert phrase in skill, f"complete-pending-work skill lost merged-mode rule: {phrase}"
    for phrase in (
        "$complete-pending-work [count | #<id> ...] [deploy]",
        "Usage: complete-pending-work [count | #<id> ...] [deploy]",
        "Only `create-pending-work` asks the operator",
        "verifies an operator-reported-done operator step read-only",
        "owns the lifecycle of `needs-operator-decision` and `needs-operator-action`",
        "`walk --select deploy` claims the combined deploy claim set",
        "shared run-wide `count` cap across both phases",
        "clears `approved-action-pending` once an approved action is `done` or `obsolete`",
        "never applies `approved-action-pending` itself",
        "never clears `needs-operator-decision` or `needs-operator-action`",
        "clears `waiting-for-deployment` from each claimed issue after the rollout has run or failed with its blocker recorded (keeping it on any item whose required code failed to merge in Phase 1)",
        "retires the separate verification issue and its label",
    ):
        assert phrase in contract, f"pending-work contract lost merged-mode rule: {phrase}"
    for phrase in (
        "only operator-facing pending-work skill",
        "verifies operator-reported-done operator steps read-only",
        "owns the lifecycle of `needs-operator-decision` and `needs-operator-action`",
        "never clear it, because `complete-pending-work` with `deploy` owns clearing it",
        "never clears `approved-action-pending`",
    ):
        assert phrase in create, f"create-pending-work lost operator-label ownership rule: {phrase}"
    for phrase in (
        "`complete-pending-work` with `deploy`",
        "only `create-pending-work` verifies a reported-done step read-only and clears it",
        "only `create-pending-work` clears it",
        "never clears `approved-action-pending`",
    ):
        assert phrase in labels, f"triage-labels lost operator-label ownership rule: {phrase}"
    for phrase in (
        "$complete-pending-work [count | #<id> ...] [deploy]",
        "waiting-for-deployment",
        "approved-action-pending",
        "clears `approved-action-pending`",
        "`create-pending-work` is the only operator-facing pending-work skill",
    ):
        assert phrase in readme, f"readme lost merged-mode rule: {phrase}"
