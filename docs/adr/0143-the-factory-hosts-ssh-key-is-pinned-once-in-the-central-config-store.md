# The Factory Host's SSH Key Is Pinned Once in the Central Config Store

**Status**: Accepted (Builds on [ADR 0093](0093-central-config-store-and-dashboard-scratchpad.md); leaves [ADR 0041](0041-automatic-ssh-config-registration-for-sandboxes.md) unchanged; **amended by** [ADR 0185](0185-factory-host-connection-in-the-factory-dashboard.md) for a pin saved in the Dashboard connection). Part of issue #241.

The factory's SSH commands to the Factory Host (`deploy-app`, `projects verify`, `infra deploy`, the admin-token sync, Host Ingress) went through `build_ssh_cmd`, which set no host-key option. A new sandbox has an empty `known_hosts`, so every command failed with `Host key verification failed`, and the failure hid its cause. Other code chose differently (`accept-new` in the headless deployment worker, `no` for throwaway Modal sandboxes), so there was no one policy.

## Decisions

1. **The operator confirms the host key once.** `modal-sandbox host pin` fetches the Factory Host's public host keys without trusting them (`ssh-keyscan`), prints each key's type and SHA256 fingerprint with the host and port, and writes nothing until the operator confirms: they type `yes` at a terminal, or pass `--confirm SHA256:<fingerprint>`, which must equal a fingerprint fetched by that same run (the same idea as `projects compare file --confirm`). Without a terminal and without `--confirm` it writes nothing, exits non-zero and prints the exact next command. Confirming a fingerprint pins that key only.
2. **The pin lives in the Central Config Store**, as `factory-host/known_hosts` beside `env/`, `caddy/` and `scratchpad/`. It holds only public key lines, one `known_hosts` line per key, and a pin replaces only its own host's lines. It is written with a conditional write, so a concurrent change fails instead of overwriting.
3. **Every Factory Host SSH command is strict.** `build_ssh_cmd` adds `-o StrictHostKeyChecking=yes -o UserKnownHostsFile=<dedicated file> -o GlobalKnownHostsFile=/dev/null`. The dedicated file is `$XDG_CONFIG_HOME/software-factory/known_hosts` (else `~/.config/software-factory/known_hosts`), mode 0600 in a 0700 directory. It is a copy of the store's file, made the first time a machine needs it.
4. **A missing local pin is refreshed from the store; a mismatch never is.** A local file that has a line for the host is used as it is, without asking the store. A key that differs from the pin is refused by ssh; the factory reports that the host key changed (the host may have been rebuilt, or someone may be intercepting the connection), does not refresh the pin, and tells the operator to check the fingerprint another way and re-pin.
5. **Nothing pinned means nothing runs (except in headless workers, decision 6).** With no pin locally or in the store, `build_ssh_cmd` raises before any connection and names `modal-sandbox host pin`. If the store cannot be read (no token, no network), the message says that, not "unpinned".
6. **Headless deployment workers keep their previous `accept-new` behavior for now.** The Deployment Backend workers and API (containers on the Factory Host) and the Modal deploy functions have a fresh home directory and their own environment, and cannot be assumed to read the Central Config Store. `build_ssh_cmd` therefore has an explicit host-key policy, `strict` by default and `headless` for these processes. Each headless entry point selects `headless` once at its start (`deployment_host._worker`, `deployment_host._server`, `deployment_host._recovery`, and the Modal functions `run_dashboard_deploy` and `run_resources_deploy`); no call site chooses per command. Under `headless`, `build_ssh_cmd` returns exactly the argv it returned before this ADR, no host-key option is added, and the `accept-new` default that `ensure_headless_ssh_config` writes into `~/.ssh/config` applies. **This is an exception to "nothing accepts an unverified key silently": those workers still trust the first key they see.** The follow-up is to carry the pinned key in the configuration snapshot that the Deployment Backend already passes to each job, so the workers become strict too (tracked as a separate issue, part of #241).
7. **Throwaway sandboxes are out of scope.** The `StrictHostKeyChecking no` of Modal sandbox SSH (ADR 0041) is unchanged: those hosts are created and destroyed per launch and have no stable key to pin.
8. **`modal-sandbox doctor credentials`** lists each credential the factory needs to reach the Factory Host and the Resource Plane as `set` or `unset`, checks the admin token with one read-only authenticated call (`accepted`, `rejected` or `unreachable`) and the host key (`pinned` from the local file or the store, or `unpinned`). It never prints a value.

## Consequences

- After this change every machine that talks to the Factory Host needs the pin once: run `modal-sandbox host pin`, or let the machine read the pin that another machine stored (it needs `GH_TOKEN` and `GH_ORG_NAME`). Before that, the SSH commands stop with the message above instead of connecting.
- A rebuilt Factory Host changes its key; re-pinning is one command and a deliberate act.
- Headless deployment workers are unchanged by the pin (decision 6): they need no pin and do not fail when none exists. The operator-visible effect is limited to operator CLI paths and Development Sandboxes.
- The store holds one more file, public keys only.

## Considered Options

- **`accept-new` everywhere.** Rejected: it accepts whatever key answers first, which is the interception the check exists to stop.
- **A setting in `.env` holding the key.** Rejected: every new sandbox would need it copied by hand; the store is already how a sandbox gets the rest of the factory's shared state.
- **Strict pinned checking in the headless workers now.** Rejected for this change: a worker that cannot read the store would stop every dashboard-driven deploy until its environment is changed, which could not be tested here; the snapshot-carried pin is the follow-up.
- **Refreshing the pin from the store when ssh reports a changed key.** Rejected: it would turn a possible interception into a silent re-trust whenever the store could be reached.

## Amendment: a pin saved in the Dashboard connection

**Status**: Accepted. Amends decisions 1, 3, and 4 for the Factory Host connection in [ADR 0185](0185-factory-host-connection-in-the-factory-dashboard.md).

An operator may now confirm the Factory Host's fingerprints under **Settings → Connections → Factory Host**. Activation stores the confirmed public keys in the connection and tests SSH against a temporary strict `known_hosts`. On a Factory Host, and in factory-repository sandboxes carrying `FACTORY_HOST_KNOWN_HOSTS`, that saved pin is authoritative: `ensure_known_hosts` replaces the local lines for the host, so activation is a deliberate re-trust. Outside a configured connection, the rule is unchanged: a local pin is used as it is, a changed key is never refreshed from the Central Config Store, and `modal-sandbox host pin` remains the CLI path. `doctor credentials` reports the saved-connection pin as pinned.
