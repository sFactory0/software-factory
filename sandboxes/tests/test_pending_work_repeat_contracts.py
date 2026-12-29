"""Keep the no-count repeat contract aligned across docs, skills, ADRs and readme."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "docs/agents/pending-work.md"
SKILLS = ROOT / ".agents/skills"
ADR_0237 = ROOT / "docs/adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md"
ADR_0242 = ROOT / "docs/adr/0242-complete-live-verification-deploys-and-verifies.md"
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
        "every operator invocation uses its no-count behavior and repeats its own procedure while another free item in its four claim sets can make progress now",
        "A failed check's `ready-for-agent` bug issue waits for a later `complete-pending-work` run, not the same invocation.",
    ):
        assert phrase in text, f"pending-work.md lost repeat rule: {phrase}"


def test_three_skills_reference_repeat_rules_and_drop_the_old_stop_contradiction():
    create = (SKILLS / "create-pending-work/SKILL.md").read_text()
    complete = (SKILLS / "complete-pending-work/SKILL.md").read_text()
    live = (SKILLS / "complete-live-verification/SKILL.md").read_text()
    for text, name in (
        (create, "create-pending-work"),
        (complete, "complete-pending-work"),
        (live, "complete-live-verification"),
    ):
        assert "../../../docs/agents/pending-work.md#repeat-rules" in text, f"{name} does not link repeat rules"
        assert "a run never starts another" not in text, f"{name} kept the old stop contradiction"
        assert "a run stops when a walk claims nothing" not in text, f"{name} kept the old walk stop rule"
    for phrase in (
        "An explicit `count` is one bounded pass",
        "Never re-ask an unanswered or declined operator decision and never re-handle an unchanged item",
        "release every claim this run made across every pass once",
    ):
        assert phrase in create, f"create-pending-work lost repeat rule: {phrase}"
    for phrase in (
        "bounded claim rounds",
        "Run-level outcomes remain singular across all claim rounds",
        "one final claim release",
        "## 7. Update work items",
        "## 8. Record run outcomes, report and release (once after the final pass)",
        "starts no repeat pass beyond it",
        "never wait, sleep or poll for future ready items",
    ):
        assert phrase in complete, f"complete-pending-work lost repeat rule: {phrase}"
    for phrase in (
        "Every invocation is argument-free",
        "while another free item in its four claim sets can make progress now",
        "within one coordinated rollout and its declared deadline, request and retry budgets",
        "asks the operator nothing on any repeat pass",
        "starts no other skill's procedure",
        "waits for a later `complete-pending-work` run, not this invocation",
        "## 9. Record run outcomes, release, report (once after the final pass)",
    ):
        assert phrase in live, f"complete-live-verification lost repeat rule: {phrase}"


def test_repeat_amendments_and_status_summaries_agree():
    adr_0237 = ADR_0237.read_text()
    for phrase in (
        "## Amendment: no-count repeat is per skill (2026-12-29)",
        "Q1 settled: each skill only repeats its own procedure.",
        "Q2 settled: `complete-live-verification` stays argument-free, so every operator invocation uses its no-count behavior.",
        "Explicit count stays bounded.",
        "Never wait, sleep or poll for future work. A pass that makes no durable progress ends the run.",
        "No skill starts another skill's procedure or reads and follows another skill's procedure as a repeat pass.",
    ):
        assert phrase in adr_0237, f"ADR 0237 lost repeat amendment rule: {phrase}"
    adr_0242 = ADR_0242.read_text()
    for phrase in (
        "## Amendment: every invocation repeats its own procedure (2026-12-29)",
        "`complete-live-verification` stays argument-free",
        "one coordinated rollout with its declared deadline, request and retry budgets covers the whole invocation across repeat passes",
        "It asks nothing on any repeat pass",
        "waits for a later `complete-pending-work` run, not the same invocation",
        "no repeat pass starts another skill's procedure",
    ):
        assert phrase in adr_0242, f"ADR 0242 lost repeat amendment rule: {phrase}"
    rows = {
        line.split(" | ")[0]: line
        for line in INDEX.read_text().splitlines()
        if line.startswith("| **0237**") or line.startswith("| **0242**")
    }
    assert "Amended 2026-12-29" in rows["| **0237**"], "ADR 0237 index summary lost repeat amendment"
    assert "Amended 2026-12-29" in rows["| **0242**"], "ADR 0242 index summary lost repeat amendment"
    readme = README.read_text()
    for phrase in (
        "no cross-skill handoff",
        "when count is omitted it repeats only its own procedure when a pass created or freed new free work it can make progress on now",
        "every invocation repeats only its own procedure while another free item in its four claim sets can make progress now",
        "a failed check's ready bug issue waits for a later `complete-pending-work` run, not the same invocation",
    ):
        assert phrase in readme, f"readme lost repeat rule: {phrase}"


def test_live_verification_flow_files_failures_before_updates():
    flow = (SKILLS / "complete-live-verification/SKILL.md").read_text().split("```mermaid", 1)[1].split("```", 1)[0]
    assert 'D -->|"Neither"| H["7. File failures, approvals and decisions"]' in flow
    assert "H --> I" in flow
    assert 'D -->|"Neither"| I' not in flow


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
