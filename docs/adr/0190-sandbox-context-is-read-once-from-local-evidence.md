# Sandbox Context Is Read Once From Local Evidence

**Status**: Accepted; implementation present. Amended on 2026-12-18: View context also reads a running Docker Cloud sandbox ([ADR 0210](0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md)). Builds on [ADR 0059](0059-sandbox-software-factory-commit-provenance.md), [ADR 0165](0165-snapshot-workspace-target-persistence-and-venv-preservation.md), [ADR 0174](0174-worktree-python-environments.md), [ADR 0185](0185-factory-host-connection-in-the-factory-dashboard.md), and [ADR 0189](0189-workstation-context-and-openshell-sandboxes.md); applies [ADR 0148](0148-factory-facts-are-declared-once-in-tables.md).

A Development Sandbox presents several contexts at once: the Sandbox Virtualenv and main checkout, the T3 Worktree a conversation edits, the image it was launched from, and the Factory Host. An agent had to reconstruct the boundaries from environment variables, startup scripts, ADRs, and several diagnostics, and two diagnostics actively misled it. `check-modal` hardcoded the main checkout's virtualenv even when the resolver selected a worktree environment. The provenance writer assigned `target_dir` before initialising its dictionary and then hid the failure, so the structured fallback described by ADR 0165 was absent. A rejected Resource Plane token in a Dashboard-launched sandbox was explained as an environment problem because the sandbox held a copy, not the saved connection.

## Decisions

1. **One read-only report, installed with the image.** `shared/sandbox_context.py` is staged as `check-software-factory` and linked as `check-sf`, with its presentation module beside it, following the tool table in the image manifest. Plain `check-sf` keeps the provenance summary; `--context` prints the full report, `--json` prints the same data, and `--python` is the environment view `check-modal` delegates to. The report imports only the standard library and is executable before a Worktree Virtualenv exists.

2. **Reuse the Workstation Context and read local evidence; never bootstrap while inspecting.** The report reads `/etc/factory/workstation.json` (or the path named by `WORKSTATION_CONTEXT_FILE`) for the kind, backend, isolation, capabilities, access, and unknowns that [ADR 0189](0189-workstation-context-and-openshell-sandboxes.md) defines. It also reads the launch record, the workspace marker, Git worktree metadata, the nearest `.venv` above the working directory (stopping at the repository boundary), the selected interpreter's version, the preview port, and the T3 storage path. It does not run `repo-bootstrap`, create a virtualenv, or contact an external service. A loopback connection may report whether the preview port is listening. Facts that cannot be established are listed as **Unknowns** instead of inferred.

3. **Distinguish the launch record from the current worktree.** The report shows the recorded launch commit, origin and resumed commits, the current worktree and its main checkout, the current branch and dirty state, and the launch flags. This makes a snapshot or a stale worktree visible without reading startup implementation.

4. **Carry credential provenance without values.** A launch from the Factory Dashboard adds the non-secret `FACTORY_CREDENTIAL_SOURCES` map, which names the variables delivered from saved settings. The sandbox report and `modal-sandbox doctor credentials` use it to say that a value is a launch-time copy of a connection saved in **Factory Settings > Connections**. A rejected Resource Plane token points back to that surface and says to relaunch, rather than suggesting a manual `.env` edit. Values are never printed.

5. **Fix the launch record at its writer.** `startup.sh` initialises the record, then writes `target_dir`, and no longer suppresses the writer's error. A failure remains non-fatal for startup but is visible in the launch log.

## Alternatives

- **Extend the existing shell heredoc.** Rejected: the report needs parsing, Git inspection, and JSON output; a shell-only version duplicates logic and is harder to test.
- **Run `modal-sandbox doctor context`.** Rejected: the worktree resolver may bootstrap the repository before the command runs, which is exactly the first-use behavior the report must avoid.
- **Report credential values or hashes.** Rejected: the report belongs in logs and screenshots. Names, states, and owning surfaces are sufficient.
- **Infer the source from environment presence.** Rejected: a Dashboard-delivered value and a local `.env` value look identical in the sandbox; the launcher must record the distinction.

## Consequences

- A new agent can identify its environment, selected code and interpreter, preview, credentials, and persistence boundaries without reading startup implementation or accidentally installing dependencies.
- A snapshot refresh is visible: the recorded origin commit and the resumed commit are both present, and a missing `target_dir` is an explicit unknown.
- An image built after this change provides the report. A Filesystem Snapshot captured earlier keeps its older `check-sf`; the new tool is available in newly built images.
- The image tool table changes, so the next image build is not cache-identical.

## Verification

`tests/test_sandbox/test_sandbox_context.py` creates real temporary Git repositories and linked worktrees, exercises the report with and without a Worktree Virtualenv, proves that a missing virtualenv is not created and `repo-bootstrap` is not called, checks that secret values never reach the human or JSON output, covers snapshot lineage and the old-record unknown, reuses a Workstation Context document, and pins the `check-modal` delegation. `test_snapshots_startup.py` runs the startup resume path and reads the written launch record, which fails on the original `target_dir` defect. `test_startup_split_proof.py` records the two script deltas. `test_rejected_token.py` and the host-configuration tests cover the Dashboard-launch source and the non-secret marker.

## Amendment (2026-12-15): the Factory Dashboard reads the report from a running Modal sandbox

The Factory Dashboard's **View context** action on a running Modal or Docker Cloud sandbox reads the same local evidence through the Factory Backend. For a Docker Cloud sandbox the same two read-only commands run through its Docker exec. A file the reader expects but the sandbox lacks is reported as not installed, as for a Modal sandbox. One read-only exec reads the installed `workstation.json` and `workstation.md` and the Workstation Context block in each managed agent instruction file; a second runs `check-sf --context --json` from the sandbox's main checkout. The read happens when a user opens the viewer or presses Refresh, and nothing polls it. Each instruction copy is compared with the stored context, so a copy left by an earlier launch is shown as different rather than assumed current. The decisions above still hold: the read never bootstraps, creates a virtualenv, or prints a credential value. OpenShell and Trusted Device sandboxes are not read this way, and a sandbox launched before the context files were written reports them as not installed. Implementation: `sandboxes/sandbox/workstation/_installed_context.py`, verified by `sandboxes/tests/test_workstation/test_installed_context.py`.
