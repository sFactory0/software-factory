# Routine Engineering Decisions Belong to Agents

**Status**: Accepted (operator confirmation of the decision-authority design, 2026-12-22); implemented in the pending-work instructions and VISION principles 8, 9 and 11. Builds on [ADR 0228](0228-blocked-issues-carry-a-blocked-label.md), [ADR 0230](0230-complete-pending-work-batches-live-verification.md) and [ADR 0233](0233-core-factory-stack-acceptance-drives-redeployment-and-rollback.md); their operational limits and acceptance gates remain binding. **Amended by** [ADR 0254](0254-merge-create-pending-work-into-complete-pending-work.md): `create-pending-work` retires into `complete-pending-work`, which resolves routine choices and records requests in item bodies.

The pending-work classifiers treated choices not already prescribed by documentation as operator decisions. Routine cleanup, backup safeguards and recovery documentation could therefore block authorized work across several skill invocations. The operator chose to delegate routine engineering judgment and reserve consequential choices and explicitly required approvals.

## Decision

1. **Agents decide routine engineering choices within authorized work.** Investigate the evidence, honor accepted ADRs and recorded operator decisions, follow repository conventions, and use sound engineering practice where they leave an implementation choice. Choose a proportionate solution and record concise rationale and evidence. Missing documentation or an unfamiliar implementation is a reason to investigate, not an approval gate.
2. **Escalate consequential choices and reserved approvals.** This includes material product, public-contract or architectural choices, substantive amendment or reversal of an accepted ADR, overriding a recorded operator decision, significant new cost or data/security/recovery risk, and irreversible actions beyond existing authorization. Identify the concrete consequence or authority boundary in each question. Recording an already-approved decision in an ADR does not itself need another approval.
3. **Apply the same boundary throughout both skills.** The shared [decision-authority policy](../agents/pending-work.md#decision-authority) governs candidate selection, classification, implementation, repair and merge. `create-pending-work` resolves routine choices during triage while retaining its issue-only write scope. `complete-pending-work` implements agent-settled work in the same invocation. Independent safe work proceeds while the part requiring an operator decision waits.
4. **Keep attribution and remaining work truthful.** Reassess existing pending questions before routing them. A routine question may be resolved in place as `Status: resolved-by-agent`, retaining its question, origin, rationale, evidence and remaining required outcomes. Preserve real operator answers and rejections. An agent resolution clears only the decision gate; implementation, review and live acceptance still need their own evidence.
5. **Existing authorization and operational gates still apply.** Unavailable credentials or infrastructure, missing live evidence and failed checks remain blockers. An authorized retirement is not re-approved merely because it deletes data, and a routine safeguard uses an established authorized location and procedure. This policy grants no new access, provisioning, deployment, spending, retention or recovery authority.

```mermaid
flowchart TD
    A[Pending work] --> B[Investigate requirements and evidence]
    B --> C{Decision belongs to operator?}
    C -->|Routine engineering| D[Agent chooses and records rationale]
    D --> E[Continue within skill scope]
    C -->|Consequential or explicitly reserved| F[Record focused operator question]
    F --> G[Continue independent work]
```

## Trade-offs

- Agents may choose among reasonable implementations instead of waiting for the operator's preferred one. Focused review, validation and recorded rationale make those choices assessable.
- Escalating every undocumented choice preserves operator control at the cost of blocking routine progress. Unrestricted agent discretion would weaken explicit decisions and operational gates. The chosen boundary avoids both.
- GitHub issue bodies remain the durable decision record. No new Factory state store, dashboard surface or automatic workflow is added.
