"""Keep Work-Item Lifecycle Skills glossary wording and targeted #<id> contracts aligned across docs and ADRs."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_work_item_lifecycle_skills_glossary_and_targeted_id_contracts():
    glossary = (ROOT / "GLOSSARY.md").read_text(encoding="utf-8")
    entry = glossary.split("**Work-Item Lifecycle Skills**:", 1)[1].split("\n\n", 1)[0]
    for skill in (
        "align-design",
        "list-operator-decisions",
        "reconcile-work-items",
        "complete-pending-work",
        "create-issue",
        "implement-work",
        "detailed-questions",
        "detailed-operator-steps",
        "pr",
        "save-changes",
        "deploy-core-factory-stack",
        "agent-feedback",
        "release-claims",
    ):
        assert f"`{skill}`" in entry, f"Work-Item Lifecycle Skills entry lost {skill}"
    assert "`create-pending-work`" not in entry, "retired create-pending-work remains in the lifecycle list"
    assert "thirteen" in entry, "Work-Item Lifecycle Skills entry must count thirteen skills"
    assert "twelve" not in entry, "Work-Item Lifecycle Skills entry kept stale count twelve"
    assert "eleven" not in entry, "Work-Item Lifecycle Skills entry kept stale count eleven"
    assert "Shared Agent Skill" in entry
    assert "operator-only crash recovery" in entry
    assert "/" not in entry.replace("commit/sync/merge/feedback", ""), "glossary entry must not include file paths"
    assert "--" not in entry, "glossary entry must not include CLI flags"

    for relative, phrases in {
        ".agents/skills/list-operator-decisions/SKILL.md": (
            "$list-operator-decisions [count | #<id> ...]",
            "Usage: list-operator-decisions [count | #<id> ...]",
            "no longer claim-free",
            "T3CODE_THREAD_ID",
            "read this thread's own ID from T3 tooling",
            "claim-ids --repo <owner/name> --select open --ids <n>",
            "one named ID per turn",
            "1 grouped work item",
            "reconcile-work-items",
            "Filter to open work items with at least one pending operator question",
            "multi-round",
            "detailed-questions",
            "detailed-operator-steps",
            "S1",
            "before presenting Round N+1",
            "Status: pending",
            "same originating item body",
            "Status: answered",
            "Result: approved",
            "Action state: obsolete",
            "Status: obsolete",
            "release-own",
            "never edits repository files, code, or branches",
        ),
        ".agents/skills/complete-pending-work/SKILL.md": (
            "$complete-pending-work [count | #<id> ...] [deploy]",
            "Usage: complete-pending-work [count | #<id> ...] [deploy]",
            "claim-ids --repo <owner/name> --select open --ids <n,...>",
            "walk --select open --order oldest --count <batch>",
            "never omit `--count`",
            "4 grouped work items",
            "reconcile-work-items",
            "one bounded round",
            "no backlog refill and no repeat pass",
            "waiting-for-deployment",
            "whose required code failed to merge in Phase 1",
            "single shared run-wide hard cap on total claimed work items across both phases",
            "`walk` or `claim-ids` JSON output",
            "owns every workflow state and cause label lifecycle on items it handles",
        ),
        "docs/agents/pending-work.md": (
            "**Work-Item Lifecycle Skills**",
            "thirteen **Work-Item Lifecycle Skills**",
            "thirteen-skill **Work-Item Lifecycle Skills**",
            "reconcile-work-items",
            "detailed-operator-steps",
            "S1",
            "Origin`/`Why`/`If you reply yes",
            "Action state: pending",
            "Status: obsolete",
            "Action state: obsolete",
            "4 grouped work items",
            "never omit `--count`",
            "no longer claim-free",
            "read this thread's own ID from T3 tooling",
            "release-own",
            "$list-operator-decisions [count | #<id> ...]",
            "Usage: list-operator-decisions [count | #<id> ...]",
            "filtering to pending operator requests ranked via `conflict-cache rank`",
            "multi-round",
            "before presenting Round N+1",
            "Status: pending",
            "same originating item body",
            "$complete-pending-work [count | #<id> ...] [deploy]",
            "Usage: complete-pending-work [count | #<id> ...] [deploy]",
            "claim-ids --select open --ids <n,...>",
            "fail-all pre-claim check",
            "no redirect to a retired skill",
            "shared run-wide `count` cap across both phases",
            "whose required code failed to merge in Phase 1 keeps `waiting-for-deployment`",
            "standalone or cross-item decisions with no single owning open item",
            "list-operator-decisions` asks the operator",
            "**Stop message and in-hand work (`complete-pending-work`).**",
        ),
        "readme.md": (
            "**Work-Item Lifecycle Skills**",
            "thirteen **Work-Item Lifecycle Skills**",
            "reconcile-work-items",
            "detailed-operator-steps",
            "S1",
            "Origin`/`Why`/`If you reply yes",
            "Action state: pending",
            "4 grouped work items",
            "never omitting `--count`",
            "no longer claim-free",
            "release-own",
            "$complete-pending-work [count | #<id> ...] [deploy]",
            "Usage: complete-pending-work [count | #<id> ...] [deploy]",
            "$list-operator-decisions [count | #<id> ...]",
            "Usage: list-operator-decisions [count | #<id> ...]",
            "filter to items with pending operator requests first",
            "multi-round",
            "Status: pending",
            "same originating item body",
            "claim-ids --select open",
            "run-wide hard cap",
            "standalone or cross-item decisions with no single owning open item",
            "clear user stop message",
        ),
        "docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md": (
            "Merge Create Pending Work Into Complete Pending Work",
            "$complete-pending-work [count | #<id> ...] [deploy]",
            "claim-ids --select open",
            "walk --select open --order oldest",
            "list-operator-decisions",
            "No new separate decision issues are created",
            "## Amendment: multi-round chat, per-round saving, and bounded selection for list-operator-decisions (2026-12-31)",
            "### Follow-up amendment (2026-12-31): detailed-operator-steps",
            "### Follow-up amendment (2027-01-01): shared reconciliation, claiming, and four-item batches (Q1–Q9)",
            "reconcile-work-items",
            "detailed-operator-steps",
            "Action state: pending",
            "### Follow-up amendment (2027-01-01): calling thread id from T3 tooling",
            "$list-operator-decisions [count | #<id> ...]",
        ),
        "docs/adr/0243-one-owner-per-agent-skill-rule-and-mechanical-skill-checks.md": (
            "## Amendment: add detailed-operator-steps as single owner of operator-step confirmation (2026-12-31)",
            "## Amendment: add reconcile-work-items as single owner of per-item reconciliation (2027-01-01)",
            "detailed-operator-steps",
            "reconcile-work-items",
            "11 -> 12",
            "12 -> 13",
            "flowchart TD",
            "no `sandboxes/shared/skills/` mirror",
            "no `app-template/skills.json` entry",
        ),
        "docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md": (
            "## Amendment: shared read-only verification via reconcile-work-items (2027-01-01)",
            "reconcile-work-items",
            "Q6",
            "approved-action-pending",
        ),
        "VISION.md": (
            "detailed-operator-steps",
        ),
        "docs/adr/index.md": (
            "detailed-operator-steps",
            "reconcile-work-items",
            "11 -> 12",
            "12 -> 13",
            "Q1",
            "Q9",
        ),
        "docs/adr/0237-pending-work-counts-bound-the-queue-and-labels-are-the-handoff.md": (
            "## Amendment: targeted `#<id>` selection and Work-Item Lifecycle Skills (2026-12-30)",
            "## Amendment: additive deploy phase (2026-12-30)",
            "## Amendment: stop-message drain and in-hand work (2026-12-31)",
            "## Amendment: four-item batch cap, processed gate, and multi-batch loop (2027-01-01)",
            "Work-Item Lifecycle Skills",
            "claim-ids",
            "ready-or-deploy",
            "Q1",
            "Q4",
            "Q7",
            "Q9",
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
        path = ROOT / relative
        assert path.is_file(), f"missing contract file {relative}"
        text = path.read_text(encoding="utf-8")
        for phrase in phrases:
            assert phrase in text, f"{relative} lost targeted-ID / lifecycle-skills contract: {phrase}"
    assert not (ROOT / ".agents/skills/create-pending-work").exists(), "retired create-pending-work skill directory remains"

    # detailed-operator-steps helper skill contract (factory-repo only, model-invocable).
    steps_skill_path = ROOT / ".agents/skills/detailed-operator-steps/SKILL.md"
    assert steps_skill_path.is_file(), "missing detailed-operator-steps SKILL.md"
    steps_text = steps_skill_path.read_text(encoding="utf-8")
    assert "disable-model-invocation" not in steps_text
    assert not (ROOT / ".agents/skills/detailed-operator-steps/agents/openai.yaml").exists()
    assert not (ROOT / "sandboxes/shared/skills/detailed-operator-steps").exists()
    app_skills = json.loads((ROOT / "app-template/skills.json").read_text(encoding="utf-8"))
    assert "detailed-operator-steps" not in app_skills.get("skills", [])
    assert "detailed-operator-steps" not in app_skills.get("factorySkills", [])
    assert "AskUserQuestion" not in steps_text
    ordered_markers = [
        "1. **Origin:**",
        "2. **Why:**",
        "3. **Mermaid diagram:**",
        "4. **S1 — Descriptive title:**",
        "5. **If you reply yes:**",
        "6. **If not done yet / skipped:**",
    ]
    positions = [steps_text.index(marker) for marker in ordered_markers]
    assert positions == sorted(positions), "detailed-operator-steps six-part order drifted"
    # reconcile-work-items helper skill contract (factory-repo only, model-invocable).
    reconcile_path = ROOT / ".agents/skills/reconcile-work-items/SKILL.md"
    assert reconcile_path.is_file(), "missing reconcile-work-items SKILL.md"
    reconcile_text = reconcile_path.read_text(encoding="utf-8")
    assert "disable-model-invocation" not in reconcile_text
    assert not (ROOT / ".agents/skills/reconcile-work-items/agents/openai.yaml").exists()
    assert not (ROOT / "sandboxes/shared/skills/reconcile-work-items").exists()
    assert "reconcile-work-items" not in app_skills.get("skills", [])
    assert "reconcile-work-items" not in app_skills.get("factorySkills", [])
    assert "AskUserQuestion" not in reconcile_text
    for phrase in (
        "flowchart TD",
        "Status: resolved-by-agent",
        "Status: obsolete",
        "Action state: obsolete",
        "Action state: done",
        "Completed / outdated",
        "(merged #<PR>, <sha>)",
        "approved-action-pending",
        "waiting-for-deployment",
        "waiting-on-issue",
        "needs-operator",
    ):
        assert phrase in reconcile_text, f"reconcile-work-items lost rule: {phrase}"
    for phrase in (
        "../detailed-questions/SKILL.md",
        "../reconcile-work-items/SKILL.md",
        "unique across rounds",
        "Q1",
        "Qn",
        "flowchart TD",
        "Action state: pending",
        "Yes, but",
        "Not yet",
        "missing evidence",
        "never invent",
        "capability boundary",
        "shared 5-prompt-per-round cap (`Q` + `S` ≤ 5)",
        "**Round intro:** emit the disclaimer **once** before the first `Sn` block",
        "rather than repeating it inside every step block",
        "Do not repeat the round-intro disclaimer inside individual step blocks",
        "underlying step itself matters",
        "Do not restate capability-boundary boilerplate inside `Why:`",
        "concrete read-only verification next steps via `reconcile-work-items`, matching `5. If you reply yes:`",
        "exact, step-specific actions the calling skill (`list-operator-decisions` or `complete-pending-work`) will perform through",
        "when no automated check exists",
        "never invent commands",
        "Phase 1",
        "Phase 2",
    ):
        assert phrase in steps_text, f"detailed-operator-steps lost rule: {phrase}"
    assert "### Follow-up amendment (2026-12-31): shared 5-per-round cap and action-focused operator steps" in (
        ROOT / "docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md"
    ).read_text(encoding="utf-8")
    for relative in (
        ".agents/skills/list-operator-decisions/SKILL.md",
        "docs/agents/pending-work.md",
        "readme.md",
        "docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md",
        "docs/adr/index.md",
    ):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "`Q` + `S` ≤ 5" in text, f"{relative} missing shared Q + S <= 5 cap"
    for relative in (
        ".agents/skills/list-operator-decisions/SKILL.md",
        ".agents/skills/detailed-operator-steps/SKILL.md",
        "docs/agents/pending-work.md",
        "readme.md",
    ):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "uncapped" not in text.lower(), f"{relative} kept stale uncapped wording"
        assert "once in Round 1" not in text, f"{relative} kept stale once-in-Round-1 wording"
        assert "outside `detailed-questions`' 5-question cap" not in text, (
            f"{relative} kept stale outside-5-question-cap wording"
        )
    assert "eleven **Work-Item Lifecycle Skills**" not in (ROOT / "docs/agents/pending-work.md").read_text(encoding="utf-8")
    assert "eleven-skill **Work-Item Lifecycle Skills**" not in (ROOT / "docs/agents/pending-work.md").read_text(encoding="utf-8")
    assert "eleven **Work-Item Lifecycle Skills**" not in (ROOT / "readme.md").read_text(encoding="utf-8")
    assert "twelve **Work-Item Lifecycle Skills**" not in (ROOT / "docs/agents/pending-work.md").read_text(encoding="utf-8")
    assert "twelve-skill **Work-Item Lifecycle Skills**" not in (ROOT / "docs/agents/pending-work.md").read_text(encoding="utf-8")
    assert "twelve **Work-Item Lifecycle Skills**" not in (ROOT / "readme.md").read_text(encoding="utf-8")

    # Processed-gate flow and explicit count > 4 batching (Q7/Q8 repair round).
    complete_text = (ROOT / ".agents/skills/complete-pending-work/SKILL.md").read_text(encoding="utf-8")
    complete_flow = complete_text.split("```mermaid", 1)[1].split("```", 1)[0]
    assert not any(line.strip().startswith("H -->") and line.rstrip().endswith("| B") for line in complete_flow.splitlines()), (
        "complete-pending-work flowchart bypasses step 7 from H to B"
    )
    assert 'G -->|"Omitted count, free open work and durable progress"| B' in complete_flow
    assert 'G -->|"Explicit count, total_claimed < count, prior walk claimed >= 1, and free open work (--count min(4, remaining))"| B' in complete_flow
    assert "at the end of each batch (and when a walk claims nothing)" in complete_text
    assert "With an explicit `count`, start another Phase 1 claim round in the same invocation at step 1 with `--count <batch>`" in complete_text
    assert "chunks of at most 4 grouped items as well" in complete_text
    implement_text = (ROOT / ".agents/skills/implement-work/SKILL.md").read_text(encoding="utf-8")
    assert "capped at 4 grouped work items per round via `--count <batch>`" in implement_text
    assert "claim every currently free open item when `count` is omitted" not in implement_text


def test_list_operator_decisions_ambiguous_reply_investigation_contract():
    skill = (ROOT / ".agents/skills/list-operator-decisions/SKILL.md").read_text(encoding="utf-8")
    contract = (ROOT / "docs/agents/pending-work.md").read_text(encoding="utf-8")
    readme = (ROOT / "readme.md").read_text(encoding="utf-8")
    adr_0254 = (
        ROOT / "docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md"
    ).read_text(encoding="utf-8")
    row_0254 = next(
        line
        for line in (ROOT / "docs/adr/index.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| **0254**")
    )

    for relative, text, phrases in (
        (
            ".agents/skills/list-operator-decisions/SKILL.md",
            skill,
            (
                "in-session investigation",
                "ambiguous, uncertain, or factual-premise",
                "unambiguous outcome conditional on a discoverable fact",
                "Status: resolved-by-agent",
                "Action state: done",
                "override an accepted ADR",
                "no per-item clarifying-follow-up round cap",
                "Do not write a new `Status: pending` block for a clarifying follow-up `Q`",
                "from Round N's **clear** answers",
                "Step 4 chat report only",
                "skipped/unanswered items, or clear declines",
                "waiver/obsolescence `Q`",
                "Action state: pending",
                "date and exact quote",
            ),
        ),
        (
            "docs/agents/pending-work.md",
            contract,
            (
                "in-session investigation",
                "ambiguous, uncertain, or factual-premise",
                "unambiguous outcome conditional on a discoverable fact",
                "Status: resolved-by-agent",
                "Action state: done",
                "overriding an accepted ADR",
                "no per-item round cap",
                "from Round N's **clear** answers",
                "no new `Status: pending` block",
                "Step 4 chat report only",
                "skipped/unanswered items or clear declines",
                "waiver/obsolescence `Q`",
                "Action state: pending",
                "date and exact quote",
            ),
        ),
        (
            "readme.md",
            readme,
            (
                "in-session investigation",
                "Ambiguous, uncertain, or factual-premise",
                "unambiguous conditional reply",
                "Status: resolved-by-agent",
                "Action state: done",
                "overriding an accepted ADR",
                "no per-item round cap",
                "from clear answers",
                "no new `Status: pending` block",
                "Step 4 chat summary only",
                "skipped/unanswered items and clear declines",
                "waiver/obsolescence `Q`",
                "Action state: pending",
                "date and exact quote",
            ),
        ),
        (
            "docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md",
            adr_0254,
            (
                "### Follow-up amendment (2027-01-01): in-session investigation of ambiguous replies",
                "Q1 (A)",
                "Q2 (A)",
                "Q3 (A)",
                "unambiguous outcome conditional on a discoverable fact",
                "Status: resolved-by-agent",
                "Action state: done",
                "override an accepted ADR",
                "Single clarification bound",
                "Step 4 chat report only",
                "waiver/obsolescence `Q`",
                "changes no labels",
                "verifies nothing",
            ),
        ),
    ):
        for phrase in phrases:
            assert phrase in text, f"{relative} missing ambiguous-reply investigation rule: {phrase}"

    for phrase in (
        "2027-01-01",
        "Q1 A, Q2 A, Q3 A",
        "in-session investigation",
        "unresolved clarifications",
        "Action state: pending",
    ):
        assert phrase in row_0254, f"docs/adr/index.md row 0254 missing: {phrase}"

    # No stale blanket "never re-ask ambiguous" wording remains in active rules.
    assert "no re-asking unanswered, ambiguous, or declined" not in skill
    assert "already answered, declined, unanswered, or ambiguous" not in skill
    assert "re-asks unanswered/ambiguous/declined" not in contract
    assert "already answered, declined, unanswered, or ambiguous" not in contract
    assert "ambiguous replies stay pending" not in readme

    # Helper skill mirror parity remains intact (helpers untouched by this amendment).
    owner = (ROOT / ".agents/skills/detailed-questions/SKILL.md").read_bytes()
    mirror = (ROOT / "sandboxes/shared/skills/detailed-questions/SKILL.md").read_bytes()
    assert owner == mirror


def test_verification_contradiction_followup_contract():
    paths = (
        ".agents/skills/list-operator-decisions/SKILL.md",
        "docs/agents/pending-work.md",
        "readme.md",
        "docs/adr/0254-merge-create-pending-work-into-complete-pending-work.md",
    )
    texts = {path: (ROOT / path).read_text(encoding="utf-8") for path in paths}
    for path, text in texts.items():
        for phrase in (
            "verification-contradiction follow-up `Q`",
            "positively contradicts",
            "distinct from missing or inconclusive evidence",
            "Action state: pending",
            "no new `Status: pending` block",
            "`Q` + `S` ≤ 5",
            "decision/waiver note",
            "date and exact quote",
            "recommended",
            "explicit waiver",
            "no per-step, per-run cap",
            '"keep pending"',
            "newly supplied facts/evidence claiming completion",
        ):
            assert phrase in text, f"{path} missing verification-contradiction rule: {phrase}"
    assert "single-clarification bound" in texts[paths[3]] and "per contradicted step per run" in texts[paths[3]]
    for active in (paths[0], paths[1], paths[2], "docs/agents/triage-labels.md", ".agents/skills/reconcile-work-items/SKILL.md"):
        body = (ROOT / active).read_text(encoding="utf-8")
        for removed in ("single-clarification bound", "single clarification bound", "per contradicted step per run", "at most one clarifying", "files no bug issues", "creates no decision issues", "runs no conflict check", "never files bug issues", "never creates decision issues", "never runs conflict checks"):
            assert removed not in body, f"{active} kept removed constraint: {removed}"
    skill = texts[paths[0]]
    for phrase in ("never mark `Action state: done` or `obsolete` directly from chat", "no new question template", "original action record as the single record", "Missing or inconclusive evidence never triggers this `Q`", "correct facts or supply evidence for re-verification", "Step 4 chat only"):
        assert phrase in skill, f"list-operator-decisions lost contradiction rule: {phrase}"
    reconcile = (ROOT / ".agents/skills/reconcile-work-items/SKILL.md").read_text(encoding="utf-8")
    for phrase in ("positively contradicted", "record the exact contradiction and gap", "mark the step as contradicted in the report", "explicitly distinguishing contradicted reports from missing or inconclusive evidence", "queue a verification-contradiction follow-up `Q`"):
        assert phrase in reconcile, f"reconcile-work-items lost contradiction distinction: {phrase}"
    create_issue = (ROOT / ".agents/skills/create-issue/SKILL.md").read_text(encoding="utf-8")
    assert "standalone or cross-item decisions with no single owning open item" in create_issue and "`complete-pending-work` and `reconcile-work-items` never create decision issues" in create_issue
    row_0254 = next(line for line in (ROOT / "docs/adr/index.md").read_text(encoding="utf-8").splitlines() if line.startswith("| **0254**"))
    for phrase in ('Ninth follow-up amendment (2027-01-01', "verification-contradiction follow-up `Q`", "positively contradicts", "`Q` + `S` ≤ 5", "Action state: pending", "standalone or cross-item decisions"):
        assert phrase in row_0254, f"docs/adr/index.md row 0254 missing: {phrase}"
