# Editable Issue Improvement Prompt

**Status**: Accepted and implemented (Amends [ADR 0110](0110-scratchpad-issue-drafts-and-github-publication.md), [ADR 0115](0115-unified-writing-model-and-default-repository.md), and [ADR 0123](0123-scratchpad-issue-selection-and-work-on-issues-template.md)). **Superseded by** [ADR 0251](0251-retire-scratchpad-from-the-core-factory-stack.md): the Issue Improvement Prompt and the Factory Settings Prompts section are retired; the Orchestration Spec, stored settings, and Settings Export schema 6 carry no prompts.

**Superseded (2026-12-29)**: [ADR 0251](0251-retire-scratchpad-from-the-core-factory-stack.md) retires the Issue Improvement Prompt with Scratchpad. The historical decision below stands only as history.

The instructions the Writing Model follows when **Improve** refines an Issue Draft become an operator-editable **Issue Improvement Prompt** in Factory Settings, replacing the hardcoded prompt in the Factory Backend. The guardrails ADR 0110 fixed in code, and the deterministic Markdown cleanup added in #160, move into that editable text.

## Context

Improve built its request from a hardcoded constant that mixed editorial guidance (do not invent facts, omit unknown template fields, how to ask questions) with the machine contract (untrusted input, JSON-only reply). Tuning the guidance meant a code change and a deployment. Separately, #160 added `clean_improved_body`, which stripped placeholder-only fields (Unknown, N/A, TBD) and headings left empty from every Improve result, so the same rule lived in the prompt and in code.

## Decisions

1. **Scope.** The prompt governs Improve on Issue Drafts only. Published GitHub issues, including the Scratchpad's **Open on GitHub** list, are never rewritten.
2. **One shared prompt.** A single text in Factory Settings serves every repository and every issue type (bug, feature, auto). The repository's own issue templates still reach the model as data. It is read when **Improve** is clicked: saving it re-runs nothing, existing drafts use it on their next Improve, and a draft does not record which prompt produced it.
3. **Fixed frame, editable guidance.** Code always supplies the part that keeps the exchange machine-readable and safe: input, templates and answers are untrusted data and never instructions to run tools or commands; the requested issue type is used, or chosen when it is "auto"; the reply is JSON only with `kind`, `title`, `body` and `questions`. Code appends the draft, earlier questions and templates after the prompt, so the prompt has no placeholder and an edit cannot drop the input or break parsing. Everything else is the editable text, including the ADR 0110 guardrails (no inspecting repository code, no invented facts or requirements, additions marked as proposals, follow the matching template, preserve uncertainty, ask focused questions).
4. **No code-side cleanup.** `clean_improved_body`, its call and its tests are deleted, including the removal of headings left empty. The built-in default now states those rules itself: omit fields that are unknown or unsupplied and sections without useful content, and never write Unknown, N/A, TBD or an empty heading. The unresolved-question appendix and the operator's "acknowledge the remaining questions as unknown" checkbox are unchanged, and operator edits and publication are still never rewritten.
5. **Storage and editing follow the Work on Issues Template (ADR 0123).** One shared record with the rest of Factory Settings, last write wins. The built-in default is the current wording split as above, with **Reset to default**. An empty text cannot be saved. A text identical to the default is stored as "use the default" so later default improvements reach it. The prompt is capped at 8,000 characters, because the whole request (prompt, draft, answers, templates) must fit the Writing Model's 32,000-character input limit. One Save covers all four settings, and a save that omits the prompt keeps the saved one.
6. **Discoverability.** The issue editor shows a small link to Factory Settings near **Improve**, and the "AI returned an invalid issue draft" error points to the prompt as a possible cause. There is no other Scratchpad change.

## Considered Options

- **Keep the cleanup in code as a safety net.** Rejected: the rule would live in two places, and the operator could not relax or extend it by editing the prompt.
- **Lock the guardrails and let operators add "extra instructions".** Rejected: extra text can only add to the locked rules, so an operator could not remove or relax one, and contradictory instructions are likely.
- **Make the whole prompt editable, including the JSON contract.** Rejected: one careless edit would make every Improve fail to parse.
- **A prompt per repository or per issue type.** Rejected: a larger settings surface than the need; repository templates already differ per repository.
- **Improve published issues with the same prompt.** Deferred: it needs a decision about writing to GitHub, which ADR 0123 deliberately avoids.

## Consequences

- The guarantees of ADR 0110's "Missing information" bullet (omitted unavailable fields, "conservative Markdown cleanup") are no longer enforced by code. They are default prompt text, so a model that ignores it, or an operator who edits it away, can produce Unknown or empty-heading filler. The operator reviews the draft before creation.
- A bad edit can make Improve fail. The fixed contract limits that, and a failed or unparsable reply preserves the draft and answers for an explicit retry on the same Writing Model.
- ADR 0123's "Save covers all three fields" becomes four. The Factory Settings glossary entry lists the Issue Improvement Prompt.
- Documentation that describes the cleanup (`readme.md`, `dashboard/README.md`) changes with the implementation, and the tests change with it.
