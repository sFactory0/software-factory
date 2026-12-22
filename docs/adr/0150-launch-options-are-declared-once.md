# Launch Options Are Declared Once

**Status**: Accepted and implemented. Applies [ADR 0148](0148-factory-facts-are-declared-once-in-tables.md) (principle 12 of `VISION.md`) to what a Development Sandbox can be launched with. Builds on [ADR 0013](0013-unified-sandbox-runner.md) and [ADR 0121](0121-explicit-sandbox-selection-replaces-prime-sandbox.md) (Sandbox Features). **Amended by**: [ADR 0239](0239-retire-builder-and-model-fallback-from-the-core-factory-stack.md) — the Builder's matching rule is retired; the launch-option table and Sandbox Feature registry stay for the launch paths that remain.

A switch such as T3 Code, XFCE or React Native is written in many places:

- the command line parser (`cli.py`, 27 options);
- the request model (`LaunchRequest` in `core.py`) and the response model;
- the launcher's mapping from the request to environment variables, tunnel ports and volumes (`launcher.py`, 490 lines and close to the 500-line budget);
- the Builder's matching set `FEATURE_FLAGS` and the `SandboxFeatures` and `FeatureRequirements` models (`apps/_features.py`), which repeat the same booleans;
- one `ENABLE_*` block (some in several phases) in the 1,390-line `startup.sh`;
- the image build for options that add layers;
- the hand-written option list of `docs/guides/cli.md`, kept honest by a documentation test.

## Decisions

1. **`sandbox/launch_options/` holds the registry**: `LAUNCH_OPTIONS`, a tuple of `LaunchOption` entries. An entry declares:
   - `name` (the `LaunchRequest` field) and `flag` (the command line option);
   - `kind` (a switch or a value), its default and its one-line help text;
   - `env`: the variables the launcher sets when the option is active, each as a constant or the option's value;
   - `ports`: where the option takes its encrypted tunnel port, if it has one;
   - `requires` and `implies`: the options it depends on or turns on;
   - `matched`: whether the Builder matches on it, which makes it a Sandbox Feature (the glossary term is unchanged; the Sandbox Features are the matched options);
   - `stage` and `image_layers`: the startup stage it enables and the optional image layers it adds, used by the second slice (decision 5).
2. **Models stay explicit.** `LaunchRequest`, `LaunchResponse`, `SandboxFeatures` and `FeatureRequirements` remain written classes. An agreement test asserts that the registry names equal the `LaunchRequest` fields and that `FEATURE_FLAGS` equals the options marked `matched`.
3. **The parser and launcher interpret the registry.** The command line builds its launch-option arguments from it; options that are not launch options (`--remote`, `--snapshot`, `--from-snapshot`, `--endpoint-url`, `--terminate`, `--snapshot-ttl`, `--snapshot-timeout`, `--no-ssh-config`) stay written. The launcher applies every option whose effect is a plain environment variable, tunnel port or volume from the registry, and keeps a small named hook for each effect that is not (the derived T3 persistence setting, the VM memory and swap values, the Cloudflare decision). `launcher.py` ends smaller than it is now.
4. **The CLI reference derives from the registry.** `docs/guides/cli.md` holds a Generated Block `launch-options` with each flag, default and help text, and the launch-options part of `test_cli_options_have_reference_entries` is deleted ([ADR 0148](0148-factory-facts-are-declared-once-in-tables.md) decision 4).
5. **Startup stages and image layers come second.** `startup.sh` stays bash, but each optional block moves to a stage script under `sandboxes/shared/startup.d/`, selected and ordered by the registry through the same `ENABLE_*` variables the launcher sets today, so existing launches and Filesystem Snapshots behave as before. Phase names and their order (for example `prepare`, `services`, `finish`) are declared once, and an option may contribute a script to several phases, as T3 Code does today. The image build adds each option's `image_layers` from the registry. This slice waits for the image-tools slice of [ADR 0148](0148-factory-facts-are-declared-once-in-tables.md), because both edit the image build.
6. **No external change.** Command line flags and defaults, environment variable names, the request and response JSON, and startup behavior are unchanged. A characterization test pins the launcher's environment, ports and volumes for the combinations of options before the refactor. The startup slice is verified by `bash -n`, stage-order tests and one live `modal-sandbox --testing --repo software-factory` launch, terminated at once.

## Rejected

- **Generating `LaunchRequest` from the registry** (see [ADR 0148](0148-factory-facts-are-declared-once-in-tables.md) decision 5).
- **Replacing `startup.sh` with a Python boot sequence.** It runs inside the sandbox before Python tooling can be assumed, and it must keep working for historical snapshots.

## Not decided here

The dashboard keeps its own copies of the flag lists in `dashboard/packages/types` and the Builder draft files. Serving the registry to the dashboard, as [ADR 0149](0149-one-provider-registry.md) does for Providers, is a follow-up.

## Implementation record

**Decisions 1 to 4 and 6.** `sandbox/launch_options/` holds `LAUNCH_OPTIONS`. A `LaunchOption` declares `name`, `flag` and `aliases`, `kind`, `default`, `help`, `metavar` and `type`, the `env` it sets (an `EnvVar` takes a constant or the option's own value), a `tunnel` (the option whose value is the port, its `rank`, and a `skip_port`), a named `hook` for an effect a table cannot express (`vm_swap`, `t3_persistence` and `gradle_volumes` in `_hooks.py`), `requires` with its `requires_error`, `conflicts`, `implies`, `match_rank` (the Builder matches on the option, so it is a Sandbox Feature) and `feature`, `check_rank` (which error is reported first), and the `doc` and `doc_default` of the CLI reference. The registry validates itself when it loads. The command line builds its launch-option arguments from it (`_cli.py`), `_effects.py` computes the environment, ports and volumes the launcher applies, `_rules.py` checks combinations with the old semantics (a value option counts as set when it is truthy, and the first error reported is the one the old checks reported), and `FEATURE_FLAGS` is derived from `match_rank`. The models stay explicit, and agreement tests pin them to the registry. `launcher.py` fell from 490 to 447 lines. The `launch-options` Generated Block of `docs/guides/cli.md` is rendered by `_docs.py`, with the columns and wording of the hand-written table. A matrix of 20 launch cases, the command-line parse results and the `--help` text were pinned before the refactor.

**Decision 5, as built.** The phases are declared once in `launch_options/_stages.py` (`STARTUP_PHASES`): `daemons` (before the repository is cloned), `tooling`, `credentials` and `services`. A stage is the file `shared/startup.d/<phase>/<rank>-<name>.sh`; it holds the option's block of the old script unchanged, including its guard on the `ENABLE_*` variable the option sets, so an option that is off runs nothing. The ADR text above said one `stage` per option; it is a tuple of `Stage(phase, name, rank)`, because T3 Code contributes to two phases (twice to `tooling`, once to `services`), and so do Cloudflare and XFCE. `startup.sh` calls `run_startup_phase <phase>` at four points and sources the phase's files in file order. It refuses to start, with a message, if `startup.d` or the scripts of a phase are missing. What stays in `startup.sh` reads several options at once or is not an option block: the argument block of `setup.sh`, the `requirements.txt` install, the swap allocation and `cleanup_t3`. `image_layers` and an explicit layer rank drive `build_sandbox_image`, whose optional layers and their order are byte-identical to before (32 combinations pinned as literals before the change). The base image gains `startup.d` through one `add_local_dir`, so the layers after `startup.sh` rebuild once, and `pyproject.toml` ships `startup.d/**/*` with the package.

**Compatibility.** A fresh launch and a launch from a snapshot taken after this change run the new script with its `startup.d`, which are baked into the image together. A snapshot taken before it holds its own monolithic script, which needs no `startup.d` and runs unchanged, because nothing in the launcher copies a new `startup.sh` over a snapshot's.

**Verification.** Re-inlining the stage files at the four call points reproduces the old 1,391-line script byte for byte (checked by the slice's split proof and again by the coordinator), every script passes `bash -n`, and the tests that read the script now read the main script plus its stages through one helper, with every assertion unchanged. On 2026-12-03 `sandboxes/scripts/test_live_sandbox.py` passed against the merged code twice: a standard sandbox with a snapshot capture and restore (the restored workspace was intact), and a VM sandbox with a running Docker daemon, with no sandbox left running. The T3 Code, XFCE, React Native, Modal tooling, browser, SOPS and Cloudflare Tunnel stage bodies were not run live: the script has no option that reaches them. They are byte-identical to the old blocks, and the existing tests that read them still pass.

## Amendment: the T3 usage grant after the startup split (2026-12-11)

T3 Code 0.1.15 scans a provider's transcripts only once its instance has `usageAccess`, and the Factory collects that usage ([ADR 0156](0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md)). Each writer of T3 provider instances therefore sets `usageAccess` to `allowed` for `claudeAgent` and `codex`, unless the entry already says `denied` (the Provider Plan interpreter extends this to every instance it writes, see the 2026-12-16 amendment):

- the startup stage `shared/startup.d/services/20-t3-server.sh`, which runs before the factory defaults;
- `sandboxes/scripts/setup.sh`, after its Claude and Codex entries;
- the automation runtime's `RuntimeCredentials._instance_config`, which grants every Claude and Codex instance it writes. Its settings are built fresh for each run and never read the operator's T3 Code choices, so it has no denial to keep.

`opencode` and `antigravity` get no grant from these writers, and the 2026-12-16 amendment gives them one through the interpreter. `test_usage_access_writers.py` and `test_startup_usage_access.py` pin the three writers. The grant is a T3 Code settings rule, not a launch option, so it stays out of the registry.

**Not decided here (as of the 2026-12-11 amendment).** The rule was written in three places, which the registry principle (VISION principle 12) would count as one fact in two places. The 2026-12-16 amendment below moves the plan path into the interpreter; consolidating the rest is open.

## Amendment: the Provider Plan grants usage to every instance it writes (2026-12-16)

The grant above reached `claudeAgent` and `codex` only, so a new sandbox still asked the operator to allow `opencode` and each Antigravity account. The Provider Plan interpreter (`shared/provider_setup.py`) now grants usage access to every provider instance it writes: the primary instances, each Antigravity account, each OpenCode account, and each extra Codex or Claude account of a launch ([ADR 0214](0214-sign-ins-are-held-on-the-factory-host-and-leased.md)). Each writer in the interpreter goes through `_put_instance`, which sets `usageAccess` to `allowed` unless the saved entry says `denied`. A denial saved in T3 Code now survives every later plan; before this amendment the `claudeAgent` and `codex` writers overwrote it. Modal, OpenShell and Docker launches all apply the Provider Plan, so a new sandbox from an image that carries this change needs no manual approval for the providers it configures. No account name is hardcoded.

Two writers run before the interpreter and keep their earlier scope:

- `sandboxes/scripts/setup.sh`, which the startup script runs just before the credentials phase, still grants `claudeAgent` and `codex`. Its Antigravity writer now merges over the saved entry instead of replacing it, so a denial saved for an Antigravity account survives until the interpreter reads it in the services phase.
- The inline startup fallback in `20-t3-server.sh` runs only when a launch has no Provider Plan or its image has no interpreter. It keeps the `claudeAgent` and `codex` grant.

The automation runtime's `RuntimeCredentials._instance_config` is unchanged: it configures Automation Runs, not Development Sandboxes.

`test_provider_setup.py` pins the grant and the preserved denial for every instance of a launch with extra accounts, and `test_t3_startup.py` pins the Antigravity denial through `setup.sh`.

**Not decided here.** The rule now sits in the interpreter, the setup script, the startup fallback and the automation runtime, which the registry principle would count as one fact in four places. Consolidating them into the interpreter, and removing the startup fallback once no image lacks the interpreter, is open.
