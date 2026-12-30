# Sandbox Tooling Follows the Admin Sandbox

**Status**: Accepted and implemented (amends [ADR 0049](0049-launch-fresh-sandboxes-from-web-control-plane.md); builds on [ADR 0150](0150-launch-options-are-declared-once.md) and [ADR 0154](0154-staging-credentials-are-encrypted-to-a-key-project-sandboxes-do-not-hold.md)). Amended 2026-12-30: tooling defaults follow the Admin Sandbox Launch Option, not the target repository.

The **Launch Fresh Sandbox** dialog offered **Modal SDK** and **SOPS** checkboxes, both checked. The form sent both fields on every launch, and the fresh-launch API defaulted both to `true`. Every repository therefore paid for the Modal tooling image layer, configured Modal credentials, and retained the SOPS Age key. Those toolings are needed to develop the factory itself, not to develop a project. The factory already scopes the Staging Key and Resource Plane admin token to launches whose target repository is the factory repository (ADR 0154).

## Decisions

The snapshot-dialog exclusion below is amended by [ADR 0166](0166-dashboard-launch-dialogs-share-launch-options.md): the Snapshot launch dialog now also omits Integrated Tooling controls and displays the captured sandbox's retained launch configuration read-only.

1. **The fresh-launch form asks only for the target and its runtime options.** The Sandboxes tab's **Launch Fresh Sandbox** dialog shows no Modal SDK or SOPS controls and sends neither field. The Central Config Store blocked notice stays: it reports a missing decryption key, not a launch switch.
2. **The repository decides the default.** A fresh launch whose target repository's bare name is `software-factory` (case-insensitive, so `owner/software-factory` matches) gets `modal` and `sops` when the request omits them. Every other repository and every standalone launch gets neither. The rule uses the same bare-name factory-repository scope as the Staging Key.
3. **Explicit choices still win.** `modal` and `sops` remain in the fresh-launch payload. A field the request sends, including `false`, is not overridden. A request that omits them follows the repository rule. The CLI keeps `--modal` and `--sops` as explicit flags; this decision changes no command-line default.
4. **Other launch surfaces are unchanged.** The Builder's **Required Sandbox Features** switches still filter and configure Builder sandboxes, and the Snapshot launch dialog keeps its own switches. This decision is about the Sandboxes tab's fresh-launch form.
5. **The rule is declared once.** `sandbox/launch_options/_defaults.py` names the factory-repository toolings and resolves them from the repository; the Factory Backend applies that table only to omitted fields.

## Rejected

- **Removing only the checkboxes.** The form still sent both fields, and the API defaulted them to `true`; every launch would still receive both toolings.
- **A dashboard-only rule.** Duplicating the factory-repository name in the browser would make the UI and API disagree and leave direct API callers with the old defaults.
- **Removing the payload fields.** Older dashboard bundles and API clients still send them; keeping them as explicit overrides preserves their behaviour and lets a client opt in for another repository.
- **Applying the rule to the Builder and snapshot dialog.** Those surfaces use the same switches to match existing sandboxes and to choose resume behaviour; changing them is a separate decision.

## Consequences

- Fresh launches of other repositories no longer build the Modal tooling layer, install the Modal virtual environment, or retain SOPS keys. They start with the default ephemeral credential posture.
- Fresh launches of the factory repository keep both toolings, and SOPS retention is now the default for that repository. That is deliberate: developing the factory needs the Modal SDK and the Staging Key, and the sandbox already holds factory-scoped credentials.
- A request that omits the fields follows the repository; a request that sends them keeps its explicit choice.

## Implementation record

`sandbox/launch_options/_defaults.py` holds `FACTORY_REPOSITORY_TOOLING` and `factory_tooling_defaults()`. `FreshSandboxLaunchPayload` defaults both fields to `false`, and `_build_fresh_launch_request` applies the table only when `payload.model_fields_set` does not contain the field. The fresh-launch dialog no longer has the integrated-tooling state, request fields or block, and the Central Config Store notice moved beside the remaining launch controls. The dashboard payload schema defaults both fields to `false`; the Builder and snapshot schemas are unchanged.

**Verification.** The Python suite passed (3,668 tests, 4 skipped), the dashboard suite passed (551 tests), and the dashboard typecheck, lint and production build passed. The documentation contract tests and `zensical build --strict` passed. No live sandbox launch was run; the route tests cover the repository rule and explicit overrides with a stubbed launcher.

## Amendment (2026-12-30): tooling defaults follow the Admin Sandbox

Operator confirmation on issue #1119 replaced decision 2's repository rule. A fresh launch whose request omits `modal` and `sops` gets both defaults when it is an **Admin Sandbox** (`admin: true`; CLI and API default false, the Dashboard checkbox "Is this admin sandbox?" starts checked), preserving the existing rule that SOPS is not enabled on Docker Cloud or OpenShell. Every non-admin launch gets neither default, even when its target repository is named `software-factory`. Explicit payload fields still win and the CLI keeps `--modal` and `--sops` off by default. Decision 5's declaration is now `ADMIN_TOOLING` and `admin_tooling_defaults(admin)` in `sandbox/launch_options/_defaults.py`; repository identity is not consulted. The retained snapshot configuration records the resolved admin setting read-only (ADR 0166).
