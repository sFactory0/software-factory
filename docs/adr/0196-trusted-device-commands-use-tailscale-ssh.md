# ADR 0196: Trusted Device Commands Use Tailscale SSH, and OpenShell Launches Are Tracked

**Status**: Accepted; implementation present; live verification pending (amends decision 2 of [ADR 0195](0195-tailscale-ssh-connect-and-device-t3code-links.md); extends [ADR 0189](0189-workstation-context-and-openshell-sandboxes.md) and [ADR 0192](0192-openshell-environment-images-are-published-and-pulled-by-digest.md); builds on [ADR 0186](0186-trusted-devices-reach-the-factory-host-and-github.md)).

An OpenShell launch on a Trusted Device showed only a few backend messages in the Factory Dashboard: image-pull progress was discarded, device output arrived only when the whole command finished, and T3 startup logs stayed inside the sandbox. The launch had no durable identity, so a refresh lost the transcript, and **Cancel** closed the dialog but could not stop the work. ADR 0195 also made later device management depend on the parent device's T3 terminal session, which is the wrong transport for a long-running local operation: T3 exposes no cancellation signal, and the operation must still work while the parent's T3 server is stopped.

The operator chose one transport for device control: the Tailscale network, not T3 Code. The existing T3 pairing connection remains for enrollment and T3Code links, and as the fallback for a device whose Tailscale address is not known.

## Decisions

1. **Tailscale SSH is the command transport.** The Factory Backend runs a command on the Factory Host over the saved, host-key-verified SSH connection; the host runs `ssh <device-user>@<tailscale-ipv4>` to the device using Tailscale's identity-based policy. The device user is the operating-system user reported by the T3 probe. No device SSH key is stored in `factory.db`. The host command merges stdout and stderr, so output is available as it is produced.
2. **Readiness requires Tailscale SSH.** The installer and the T3 probe report `tailscale_ssh` from the device's `tailscale status --json` SSH capability. OpenShell readiness requires Linux x86_64, a running Docker daemon, the OpenShell CLI, Landlock, and Tailscale SSH. The Dashboard names the missing item; a launch refuses rather than silently falling back to T3.
3. **OpenShell launches are tracked by ID.** A launch record persists its device, phase, redacted transcript, sandbox name, device port, response, and terminal state in `factory.db`. The Dashboard sends a client-generated launch ID, receives a `started` event, and can reopen the record or its SSE stream after a refresh. Logs are capped for storage, and pairing tokens, bearer values, GitHub tokens, and credential fields are redacted before storage or display.
4. **Cancellation is explicit and cleans up.** `POST /api/sandbox-launches/{id}/cancel` marks the record `cancelling`, stops the current device command, waits for the sandbox name the worker recorded, and deletes the sandbox, its forward, and its PID file over Tailscale SSH. Success settles on `cancelled`; an unreachable device settles on `cleanup_pending` with the reason. A finished launch is not cancellable; its sandbox is terminated from the Sandboxes list. A cancelled worker never overwrites the terminal record.
5. **T3 remains the enrollment and coding interface.** The initial Pairing URL probe, the T3Code link, and the T3 session stored on the device are unchanged. A device whose Tailscale IPv4 address cannot be derived still uses its saved T3 session for test, refresh, install, remove, and OpenShell control until it is connected through the Tailscale scan. The T3 connection is no longer the primary command path.
6. **The parent T3 server is not a prerequisite for an OpenShell launch.** A launch, its complete transcript, and cancellation use the Factory Host's SSH path only. The acceptance test stops the parent device's T3 server before exercising them.

## Routes

| Method | Route | Purpose |
| --- | --- | --- |
| POST | `/api/sandboxes/stream` | Start a tracked OpenShell launch; returns `started`, `log`, `done`, `error`, or `cancelled` SSE events |
| GET | `/api/sandbox-launches/{id}` | Read the durable record and its transcript |
| GET | `/api/sandbox-launches/{id}/stream` | Replay the transcript and follow the launch |
| POST | `/api/sandbox-launches/{id}/cancel` | Stop the launch and clean up what it created |
| GET | `/api/sandbox-launches/active` | List launches that have not reached a terminal state |

All remain behind the Dashboard Basic gate and return `Cache-Control: no-store`.

## Alternatives

- **Keep the T3 terminal transport and stream its output.** Rejected. T3 has no cancellation operation for a running command, and the transport depends on the parent device's T3 server. The operator asked for fewer dependencies.
- **Run `docker pull` and `openshell create` with output redirected to a file and read it afterwards.** Rejected. It is the current behavior: a quiet launch, no progress, and no way to see which phase is slow.
- **Cancel by killing the T3 session.** Rejected. It would interrupt the operator's other work on the device and still leave the sandbox behind.
- **Keep launch state only in the browser.** Rejected. A refresh loses the transcript and the ability to cancel; the backend already owns `factory.db`.
- **Use a private per-device SSH key.** Rejected, as in ADR 0195. Tailscale SSH is already gated by the tailnet identity and policy, and a stored key adds a long-lived credential.
- **Treat Tailscale SSH as optional readiness.** Rejected. It would show a device as ready and then fail the launch on the transport the operator selected.

## Consequences

- A Trusted Device must enable Tailscale SSH (`sudo tailscale set --ssh`), carry a tag or identity the tailnet policy permits, and allow the Factory Host as the T3 user. Until then OpenShell readiness is false with that reason, and test, refresh, install, and remove still use the saved T3 session.
- The parent device's T3 server can be stopped while an OpenShell sandbox runs. The sandbox's own T3 server is still how the operator codes inside it.
- Launch records, including redacted logs, are retained for 48 hours; terminal records older than that are pruned when a new launch starts. The record is not a second source of truth for a running sandbox: Sandbox Features still own its lifecycle.
- Cancellation is best-effort on a device that goes offline after the request. `cleanup_pending` is visible and the operator can remove the sandbox on the device or retry termination.
- Two Tailscale SSH paths now exist in the repository: the Connect action in `_tailscale_connect` mints a Pairing URL, and `_ssh` runs commands. They share the target address and user rules; merging them is optional cleanup, not required for this decision.

## Verification

- `test_trusted_devices/test_ssh.py` covers the tailnet address and user derivation, the Tailscale origin fallback, refusal without a target, command quoting, refusal wording, and the injected-client seam.
- `test_openshell/test_launch_script.py` runs the generated device scripts in bash against fake Docker and OpenShell binaries: a cold pull, a cached image, the shared policy, and a failed pull that stops before creation.
- `test_openshell/test_launch.py` covers the launch decision, package resolution, progress output, names, refusal paths, and termination.
- `test_openshell/test_launch_store.py` covers record persistence, redaction, replay, terminal-state protection, and pruning.
- `test_openshell/test_launch_api.py` covers SSE replay for success, failure, cancellation, and a missing launch.
- `test_openshell/test_cancel.py` covers the cancellation transition, cleanup, cleanup-pending, and a finished launch.
- Live verification is operator-run: enable Tailscale SSH on a qualified device, stop the parent T3 server, launch a repository-backed OpenShell sandbox, follow the pull, creation, T3 readiness, and Pairing URL logs, open the Pairing URL, confirm the Workstation Context, cancel a second launch during its pull and during startup, and confirm the sandbox, forward, and PID file are gone. A Dashboard refresh during the launch must retain the transcript and the cancel control.
