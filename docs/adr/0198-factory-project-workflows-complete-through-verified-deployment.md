# Factory Project Workflows Complete Through the Commit They Verified

**Status**: Accepted; implemented 2026-12-12 (builds on [ADR 0135](0135-app-template-as-separately-versioned-factory-features.md), [ADR 0138](0138-connecting-an-existing-repository-to-the-factory.md), [ADR 0177](0177-hosted-apps-are-deployed-from-an-image-built-once-in-ci.md), [ADR 0196](0196-vercel-hosting-deploys-only-when-requested.md), and [ADR 0180](0180-factory-project-records-live-in-the-host-project-store.md)). **Superseded by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — Project Adoption, Implementation Comparison, Project Absorption and Factory Feature ownership are removed; existing rows remain untouched.

## Context

Creation, modification, and deployment each had a complete happy path, but the handoffs between them could lose work or evidence:

- `projects status`, the starting report every workflow skill names, crashed on a repository because the command called an undefined helper and read the raw Project Record Store as if it were a Project Manifest Store.
- `create-app --github` committed the scaffold, then created and pushed the repository. A failure after repository creation left a committed checkout with no safe continuation; rerunning with `--force` regenerated project files.
- `projects verify` checked one commit and then let `deploy-app` resolve the branch head independently, so a push during verification could deploy a commit the gate never checked.
- A Vercel-hosted project skipped the Factory Host deploy, and `projects status` reported only that a link existed: no deployed commit, no deployment state, and no health evidence.
- `mobile` and `agent-skills` were recorded at creation but could not be passed to `projects verify`, so a later change to either had no completion path.

## Decisions

1. **One status report works everywhere.** `projects status` reads the Project Record Store through the Project Manifest Store, treats a Vercel-linked project's Factory Host image workflow as optional payload, and never fails because one source is unreachable. Its next action names the command or Dashboard action that resolves the reported state.
2. **Creation resumes from the committed scaffold.** `create-app --resume` requires a clean, committed checkout and `--github`. It derives the adopted features from the installed packages and the registry presence markers, re-runs the same verification gate, then repeats only repository creation, push, and registration. It never regenerates or commits project files; a dirty or uncommitted checkout is refused with the recovery step. Registration of an existing repository is permitted only on this explicit resume path.
3. **Deployment uses the verified commit.** `projects verify` passes the checked commit to `deploy-app` as `--commit`; `deploy-app` builds the GHCR image reference from that SHA, checks out that revision on the Factory Host, reports the deployed commit, and refuses to claim a different one. The default-branch head is still rechecked before deploy and before recording, so a moved branch stops the run.
4. **Every Factory Feature has a verification path.** Features without a package declare project-relative `markers` in `app-template/features.json`. Verification checks those markers, records the version already in the manifest or the registry version on first verification, and fails with the missing paths rather than keeping a stale record. Package features keep the installed-version and release-URL checks.
5. **Vercel evidence is read, not assumed.** The Factory Host status includes the latest deployment from its own Vercel deployment store: commit, state, URL, and, once `READY`, `/api/health` with the recorded features' required checks. A queued or building deployment is `pending`; a failed build or degraded health is `degraded`; a linked project with no deployment is `absent` and points at the Dashboard deploy action. A Development Sandbox reports the link and says the deployment history lives on the Factory Host, rather than guessing. Vercel does not run the Factory Host `migrate` service, so the deploy guidance says migrations must be applied separately when the database or auth feature is recorded.

## Alternatives

- **Make resume automatic whenever the target directory looks scaffolded.** Rejected: it would silently change what an explicit `create-app` invocation does. `--resume` keeps the operator's intent visible.
- **Let deploy re-resolve the branch and compare afterward.** Rejected: the image and remote checkout could already belong to another commit. Passing the checked SHA makes the deployed revision exact.
- **Leave `mobile` and `agent-skills` unverifiable and document the limitation.** Rejected: the operators already record them at creation; a later change needs the same supported path as every packaged feature.
- **Store a scaffold manifest in the project repository for resume.** Rejected: the recorded feature state already belongs to the Project Store (ADR 0180), and installed packages plus presence markers are sufficient evidence for a continuation.

## Consequences

- A failed push or registration no longer requires regenerating a scaffold. The operator fixes the cause, commits any pending change, and runs `create-app --resume`.
- A branch that moves after verification cannot change the deployed image or checked-out source. Verification may still fail its final head check and record nothing, which is the existing policy.
- `features.json` gains an optional `markers` field; package-less features must declare one, and the registry schema test enforces it.
- The status report distinguishes a Factory Host deployment from Vercel and shows the Dashboard as the next action instead of claiming success.
- A Vercel deployment that is healthy but whose migrations were never applied reports the database check as `unavailable`, and the guidance names migrations as the missing step.

## Verification

`sandboxes/tests/test_projects/test_status.py` covers the CLI status crash, an unavailable Project Store, recorded features, and the Vercel section's absent, pending, ready, degraded and unreadable states. `test_verify.py` covers marker-based `mobile` verification, a missing marker failure, the checked commit passed to `deploy-app`, and a deploy that reports a different commit. `test_app_ownership/test_deploy.py` covers `--commit` image selection and request validation. `test_app_scaffolder/test_resume.py` covers feature reconstruction, reuse without rewriting, and refusal of dirty or uncommitted checkouts; `test_cli_and_operations.py` covers registration on the resume path. Live verification remains operator-run: interrupt a push, resume it, deploy a commit while the branch moves, and read Vercel deployment and health evidence from the Factory Host.
