"""Keep Work-Item Lifecycle Skills glossary wording and targeted #<id> contracts aligned across docs and ADRs."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_work_item_lifecycle_skills_glossary_and_targeted_id_contracts():
    glossary = (ROOT / "GLOSSARY.md").read_text(encoding="utf-8")
    entry = glossary.split("**Work-Item Lifecycle Skills**:", 1)[1].split("\n\n", 1)[0]
    for skill in (
        "align-design",
        "create-pending-work",
        "complete-pending-work",
        "create-issue",
        "implement-work",
        "detailed-questions",
        "pr",
        "save-changes",
        "deploy-core-factory-stack",
        "agent-feedback",
        "release-claims",
    ):
        assert f"`{skill}`" in entry, f"Work-Item Lifecycle Skills entry lost {skill}"
    assert "Shared Agent Skill" in entry
    assert "operator-only crash recovery" in entry
    assert "/" not in entry.replace("commit/sync/merge/feedback", ""), "glossary entry must not include file paths"
    assert "--" not in entry, "glossary entry must not include CLI flags"

    for relative, phrases in {
        ".agents/skills/create-pending-work/SKILL.md": (
            "$create-pending-work [count | #<id> ...]",
            "Usage: create-pending-work [count | #<id> ...]",
            "claim-ids --repo <owner/name> --select open --ids <n,...>",
            "one bounded pass",
            "`walk` or `claim-ids` JSON output",
        ),
        ".agents/skills/complete-pending-work/SKILL.md": (
            "$complete-pending-work [count | #<id> ...] [deploy]",
            "Usage: complete-pending-work [count | #<id> ...] [deploy]",
            "claim-ids --repo <owner/name> --select ready-for-agent --ids <n,...>",
            "claim-ids --repo <owner/name> --select ready-or-deploy --ids <n,...>",
            "instruct the operator to run `$create-pending-work #<id> ...` first",
            "one bounded round",
            "no backlog refill and no repeat pass",
            "waiting-for-deployment",
            "whose required code failed to merge in Phase 1",
            "single shared run-wide hard cap on total claimed work items across both phases",
            "`walk` or `claim-ids` JSON output",
        ),
        "docs/agents/pending-work.md": (
            "**Work-Item Lifecycle Skills**",
            "$create-pending-work [count | #<id> ...]",
            "Usage: create-pending-work [count | #<id> ...]",
            "$complete-pending-work [count | #<id> ...] [deploy]",
            "Usage: complete-pending-work [count | #<id> ...] [deploy]",
            "claim-ids --repo <owner/name> --select open|ready-for-agent|ready-or-deploy --ids <n,...>",
            "fail-all pre-claim check",
            "directs the operator to run `$create-pending-work #<id> ...` first",
            "shared run-wide `count` cap across both phases",
            "whose required code failed to merge in Phase 1 keeps `waiting-for-deployment`",
        ),
        "readme.md": (
            "**Work-Item Lifecycle Skills**",
            "$complete-pending-work [count | #<id> ...] [deploy]",
            "Usage: complete-pending-work [count | #<id> ...] [deploy]",
            "$create-pending-work [count | #<id> ...]",
            "redirect any ineligible item to `$create-pending-work #<id> ...` first",
            "--select ready-or-deploy",
            "run-wide hard cap shared across both phases",
        ),
        "docs/adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md": (
            "## Amendment: targeted `#<id>` selection and Work-Item Lifecycle Skills (2026-12-30)",
            "## Amendment: additive deploy phase (2026-12-30)",
            "Work-Item Lifecycle Skills",
            "claim-ids",
            "ready-or-deploy",
            "Q1",
            "Q4",
        ),
        "docs/adr/0252-merge-complete-live-verification-into-complete-pending-work.md": (
            "## Amendment: targeted `#<id>` selection (2026-12-30)",
            "## Amendment: additive deploy phase (2026-12-30)",
            "$complete-pending-work [count | #<id> ...] [deploy]",
            "Usage: complete-pending-work [count | #<id> ...] [deploy]",
            "claim-ids --select deploy",
            "claim-ids --select ready-or-deploy",
            "one bounded round",
            "shared run-wide cap across both phases",
            "keeps `waiting-for-deployment`",
        ),
    }.items():
        text = (ROOT / relative).read_text(encoding="utf-8")
        for phrase in phrases:
            assert phrase in text, f"{relative} lost targeted-ID / lifecycle-skills contract: {phrase}"
