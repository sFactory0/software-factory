# Live Verification Runs From Factory-Repository Sandboxes Through the Factory Host

**Status**: Accepted; implemented in the repository on 2026-12-18 (builds on [ADR 0153](0153-provisioning-has-one-path-and-staging-credentials-have-one-home.md), [ADR 0185](0185-factory-host-connection-in-the-factory-dashboard.md), [ADR 0189](0189-workstation-context-and-openshell-sandboxes.md), [ADR 0194](0194-sandbox-access-is-repository-scoped.md), [ADR 0202](0202-development-sandboxes-read-one-repository-through-a-factory-github-app.md), and [ADR 0210](0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md); amends the 2026-12-09 amendment of ADR 0153, ADR 0185 decision 4, the 2026-12-14 amendment of ADR 0189, ADR 0194's consequences, and ADR 0210 decisions 1 and 6 and Verification; applies principles 1, 8, and 12 of `VISION.md`). **Amended by** [ADR 0247](0247-remove-the-core-deployment-stack.md) (Core Deployment Stack removal).

Live verification and staged or Live deploys were reserved to the operator machine or the Factory Host. That rule kept work off the factory's own short-lived environments and assumed the operator's laptop was the normal terminal. Yet a Development Sandbox launched for the factory repository already holds the repository, the tools, and, on Modal, the Factory Host SSH connection. The operator decided that the factory-repository sandbox is the place from which live verification and deploys run, reaching the Factory Host over SSH rather than holding the Factory Host's credentials.

## Decisions

1. **A factory-repository Development Sandbox is a sanctioned verification and deploy runner.** A Development Sandbox launched for the exact Factory repository (`FACTORY_REPOSITORY_SANDBOX=1`) may run live verification and staged or Live deploys. The operator machine is no longer named in those rules; it remains for fresh-host onboarding, Local Factory and local-only fallbacks. Project and standalone sandboxes remain refused and never receive the Factory Host Connection.
2. **Through the Factory Host means SSH into it, not copying its credentials.** The sandbox receives the saved Factory Host Connection (SSH host, user, port, private key material, and pinned host keys) at launch and opens a strict host-key-checked SSH session to the Factory Host. The privileged verification or deploy command runs on the Factory Host with the credentials held there. This decision adds no `WEB_UI_*` login, deployment `GH_TOKEN`, Cloudflare token, Docker OAuth session, or new age key to a sandbox.
3. **Every Sandbox Backend delivers the same scoped connection.** Modal, Docker Cloud, and OpenShell factory-repository launches deliver the Factory Host Connection and the marker. A project, standalone, or lookalike-repository launch receives neither. Workstation Context reports `factory_host: available` only when the launch actually delivered the host and private key material, and `factory_host: none` otherwise. OpenShell's policy adds one native-TCP rule for `ssh` and `scp` to the configured Factory Host and port for those launches; Modal and Docker Cloud need no policy allowance.
4. **One declaration drives the delivery.** `factory_repository_launch_env` derives the marker from the declared `factory-repository` launch scope and the saved connection from the Factory Host Configuration; the three backends call it rather than copying an allowlist. The credentials reference is generated from its registry and the policy statements name the Factory Host and factory-repository sandboxes.

## Alternatives

- **Give the sandbox the operator's full credential set.** Rejected: it reopens the repository-scoped boundary of ADR 0194 and would put the dashboard login, deployment tokens, and Docker session into every factory-repository sandbox. The Factory Host already holds them and is reachable over SSH.
- **Only amend the policy documents.** Rejected: Docker Cloud and OpenShell launches currently hard-code `factory_host: none`, so the documentation would promise access the sandbox does not have and this Docker Cloud session could not reach the Factory Host.
- **Keep the operator machine as the only remote runner.** Rejected by the operator: factory-repository sandboxes are the chosen terminal, and the operator machine stays for onboarding and local work only.
- **Add host API proxy routes for every privileged command.** Rejected for this change: the existing strict SSH connection plus host-side CLI already carries reservations, `projects verify`, and deployments; a proxy would duplicate those commands and expose more HTTP surface.

## Consequences

- Live verification no longer needs the operator machine. It runs on the Factory Host or from a factory-repository Development Sandbox through the Factory Host.
- Docker Cloud and OpenShell factory-repository sandboxes now hold the Factory Host SSH connection for their lifetime, scoped to the exact Factory repository. A running sandbox must be relaunched to receive the delivery; project and standalone launches never receive it.
- OpenShell's initial policy still allows only its listed destinations; a factory-repository launch adds the configured Factory Host SSH endpoint for `/usr/bin/ssh` and `/usr/bin/scp`.
- Docker Cloud and OpenShell still do not receive the other Modal-delivered factory-repository scope (the age keys and Resource Plane admin token). This decision does not widen those secrets.
- The credentials map no longer names the operator machine as a holder of Factory Host runtime credentials; fresh-host onboarding and local-only fallback wording stays explicit.

## Verification

- `sandboxes/tests/test_host_config/test_hc_launch.py` covers `factory_repository_launch_env`: bootstrap delivery of only the marker and Factory Host Connection, the saved connection overriding bootstrap values on the Factory Host, and refusal for project, standalone, and lookalike repositories.
- `sandboxes/tests/test_docker/test_launch.py` covers a Docker Cloud factory-repository launch delivering the marker and connection, reporting `factory_host: available`, and a project launch reporting `factory_host: none` with no host variables.
- `sandboxes/tests/test_openshell/test_launch.py` and `test_policy.py` cover the same delivery in an OpenShell launch and the native-TCP SSH policy rule; `test_workstation/test_injection.py` covers the Modal access label.
- `python -m sandbox.docgen --check` and `test_documentation_contracts.py` guard the regenerated credentials reference.
- Live verification from a Docker Cloud factory-repository sandbox remains pending until the Factory Host runs this revision, the environment image is republished, and the sandbox is relaunched. Then the sandbox verifies it can SSH into the Factory Host with strict host-key checking, that a project sandbox receives no connection, and runs the Docker Cloud live checks recorded in ADR 0210.
