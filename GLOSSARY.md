# Software Factory

Cloud development environments, persistent application resources, and the application starter shared across the factory.
Resource-specific terms are defined in the [Resource Plane glossary](https://github.com/YoungMahesh/software-factory/blob/main/resource-plane/GLOSSARY.md).

## Language

### Factory and interfaces

**Sandbox Engine**:
The factory subsystem for provisioning and managing Development Sandboxes and their development tooling.
_Avoid_: Execution Plane

**Resource Plane**:
The factory subsystem for persistent application databases, object storage, and their management interfaces.
_Avoid_: Database host, db-host

**Resources Dashboard**:
The factory's browser interface for managing Resource Plane Projects, application databases, object storage, their access credentials, and the Host Ingress Proxy.
_Avoid_: App Workspace, Resource Plane Console, DB Host Control Plane, unqualified control plane

**Resources API**:
The programmatic interface for managing Resource Plane Projects, application databases, object storage, and their access credentials.
_Avoid_: Resource Plane Management API, Resources Backend, unqualified control plane API

**Factory Backend**:
The shared backend for the Factory Dashboard and Modal Sandbox CLI, responsible for managing Development Sandboxes, Launch Requests, and Filesystem Snapshots.
_Avoid_: Hosted Sandbox Control Plane, Hosted Modal Control Plane, Factory Dashboard Backend, unqualified control plane

**Factory Backend Host Service**:
The role-scoped systemd service that runs the Factory Backend on the Factory Host from a verified Official Release source archive, a committed Python dependency lock and checksum-verified pinned host CLIs installed under the release's own `tools` directory on its PATH (`modal-sandbox host-service`). Its `live` role binds `172.24.0.1:8780` for the Production Factory and its `staging` role binds `172.24.0.1:8781` for the Preview Factory, with a 0600 runtime environment file, one uvicorn worker, no Docker socket and no systemd `LoadCredential` or host-key mount; the service runs as the service-manager default user (root) and its process owns its data directory's `factory.db`, which holds the Host Configuration records (`host_settings`/`host_credentials`) and separately the Provider Sign-ins tables (`provider_accounts`/`sign_ins`/`sign_in_leases`), and its runtime environment comes from the 0600 `.env`. `modal-sandbox host-service cutover` switches a role from its old container and container-upstream Caddy routes to the host-service bind, and `cutover --undo` restores the container path; the container-backed Factory Backend stack remains the default until operator cutover (ADR 0248).
_Avoid_: Backend daemon, host-service container, replacement backend

**Deployment Backend**:
Retired (ADR 0247). Removed with the Core Deployment Stack; `modal-sandbox infra` is the only deployment path.

**Core Factory Stack**:
The deployable set of core services and artifacts that make a Factory Dashboard work: the Factory Backend, the Vercel Factory Dashboard release, both Development Sandbox Environment Image variants, and the Host Ingress Proxy route configuration for the apex CLI/API paths and the `api.` origin. It is deployed at one pinned `main` commit with `modal-sandbox infra dashboard` and the Vercel dashboard release command. It excludes the Resource Plane and Resources Dashboard, the Core Secrets Stack, Factory Docs, Preview Factory, the Factory Host T3 server, and fresh-host commissioning (Docker and SSH setup, the host key pin, Caddy wildcard TLS and DNS, and root `.env`). The Factory Host dashboard web fallback is retired.

**Core Factory Stack Acceptance Checklist**:
The standard two-item live checklist that decides whether a Core Factory Stack deployment is operationally ready: a mandatory fresh default Modal Development Sandbox launched from the Factory Dashboard's Sandboxes page with its displayed defaults unchanged, and that sandbox's access to GitHub (`check-sf --context` for `<owner>/software-factory` and launch commit, `gh api repos/<owner>/software-factory --jq .full_name` read, and conditional temporary-branch push and delete relying on `git push` exit status when GitHub auth, credential delivery, or sandbox access code changed) and to the Factory Host (strict host-key-checked SSH and `modal-sandbox reservation status`), followed by terminating the verification sandbox and confirming absence from `GET /api/sandboxes`. The **deploy-core-factory-stack** skill owns its authoritative contents and records the checklist evidence in its run report.

**Accepted Core Factory Stack Deployment**:
Retired (ADR 0247). The `deploy-core-factory-stack` skill records acceptance evidence in its run report instead of a stored accepted-deployment record or automatic rollback.

**Core Deployment Stack**:
Retired (ADR 0247). Removed with the Deployment Backend and Deployment Dashboard; the retained `modal-sandbox infra` commands deploy each target directly.

**Official Release Channel**:
The maintainer-published Software Factory release stream. `.github/workflows/official-release.yml` (manual dispatch, ADR 0179) publishes an immutable version tag, a checksummed source archive, and an `official-release.json` manifest that pins all 5 required public images by `sha256` digest: three GHCR stack images (`factory-backend`, `t3-host`, `resources-web`) and both Docker Hub environment variants. CI still publishes `dashboard-web` for the Installed Local Factory only, outside the manifest. Consumers resolve and verify a release anonymously and never need a GitHub credential, personal access token, organization name, GHCR login, or GitHub App for deployment (ADR 0218, ADR 0221, ADR 0247).

**Consumer Deployment Mode**:
The deployment mode selected by `FACTORY_DEPLOYMENT_CHANNEL=official-release`: updates resolve and verify a published Official Release, extract its checksummed source archive, and deploy the digest-pinned images from public GHCR and Docker Hub. It requires no GitHub token, organization, registry credential, or GitHub App for deployment. The default is Source Deployment Mode (ADR 0218, ADR 0221).

**Source Deployment Mode**:
The default contributor/fork deployment mode (`FACTORY_DEPLOYMENT_CHANNEL=source`, also the behavior when the variable is unset). It checks out the configured source repository and builds or pulls commit-tagged images with deployment GitHub/GHCR credentials in the Bootstrap Configuration; those credentials are never runtime Connections or sandbox launch variables (ADR 0218).

**Official Release Onboarding Wizard**:
The loopback-only local page and API started by `modal-sandbox onboard` before a dashboard exists. It collects the release, Factory Host SSH access, App Base Domain, dashboard login, and optional Cloudflare DNS token; it rejects GitHub credential fields, keeps secrets in process memory only, verifies and extracts the Official Release source, and runs the existing host deployment commands with GitHub credential variables scrubbed (ADR 0218).
_Avoid_: Factory Dashboard setup page, Local Factory `/setup`

**Deploy Kind**:
Retired (ADR 0247). The deployment job kinds and the Deployment Backend that ran them are removed.

**Factory Dashboard**:
The factory's primary browser interface for Development Sandboxes, Filesystem Snapshots, the read-only Factory Database, Quota Refresher status, Usage, Providers, and Factory Settings. A Factory Host serves it from Vercel at the bare App Base Domain, where its pages call the host's authenticated **Host API origin** and send bulk bytes directly there; a Local Factory serves it on the operator's own machine. The Factory Host web fallback is retired.

**Builder**:
Retired (ADR 0239). The Factory Dashboard no longer has a Builder section, and the Projects integration launcher is removed (ADR 0246). Builder Workspaces are inert records in the `apps` table.

**Providers**:
The **Factory Settings → Integrations** section for managing each Provider's Provider Accounts and their Sign-ins (Codex, Claude, Antigravity, and OpenCode), including the Sign-in Leases that hold them.
_Avoid_: Profiles page, provider accounts page

**Factory Settings**:
The area of the Factory Dashboard, shared by all operators, with eleven sections: **Workspace** holds **General** (Writing Model selection and catalog, Default Repository, and Apply to running sandboxes), **Orchestration** (T3 defaults and the whole-spec Raw YAML editor), **OpenCode**, **Host Defaults** (such as git identity, timezone, and the sandbox SSH public key), and **Factory Test User**; **Integrations** holds **Connections**, **Modal** (Modal Profiles and Modal Apps), **Devices**, **Providers**, and **Quota Refresher** settings (the Ping Settings, Ping Interval, and No-ping Period); **Data** holds **Backup & Transfer** (the Google Drive usage backup and restore and the Settings Export).

**Modal Sandbox CLI**:
The factory's command-line interface for provisioning and managing Development Sandboxes.

**Deployment Dashboard**:
Retired (ADR 0247). Removed with the Core Deployment Stack; `modal-sandbox infra dashboards` remains the manual Vercel Factory Dashboard release and verification path.

**Factory Docs**:
The factory's public documentation site, built strictly with Zensical on the Factory Host by `modal-sandbox infra docs` and hosted on Vercel under the App Base Domain independently of the Factory Backend.
_Avoid_: Documentation Web App, Factory Documentation, Modal docs app

**Factory Backend Provenance**:
The identity of the factory source revision used to deploy the Factory Backend, including whether that source contained local modifications.
_Avoid_: Control Plane Provenance

**Live Dashboard Commit**:
The factory source revision the running Factory Dashboard reports it was deployed from, however it was deployed, and whether that source contained local modifications. It can differ from the commit a CLI deployment pinned.

**Live Resources Commit**:
The factory source revision the running Resources Dashboard reports it was deployed from, however it was deployed, and whether that source contained local modifications. It can differ from the commit a CLI deployment pinned.

**Live Docs Commit**:
The factory source revision the running Factory Docs site reports it was built from in its `deploy-info.json`. It can differ from the commit a CLI deployment pinned.

**Latest Main Commit**:
The newest commit on the `main` branch of the factory source repository that a deployment would pin, as last retrieved from GitHub. It changes only when the operator refreshes it, so it can be behind the actual `main`.
_Avoid_: Head commit, Latest release

**Commits Behind Main**:
The number of commits in the Latest Main Commit's history that a deployed target's live commit lacks, as of the last time the operator refreshed it. It is reported alongside any commits that live commit has that `main` lacks.

**Commit Comparison**:
Retired (ADR 0247). Removed with the Deployment Dashboard.

**Waiting Checkpoint**:
Retired (ADR 0247). Deployments use bounded synchronous CLI commands instead of durable job checkpoints.

**Factory Database**:
The read-only view of the Factory Host's `factory.db` on the Factory Dashboard's Database page: its tables, one bounded page of rows at a time, and one value on request. The Factory Backend masks every credential before it responds, and the view executes no SQL and writes nothing (ADR 0229).
_Avoid_: SQL Scratchpad, database console, Resource Plane database

**Factory Host**:
The persistent VPS hosting the Resource Plane, Host Ingress Proxy, Production Factory, Preview Factory, and Hosted Apps. The Factory Dashboard is hosted on Vercel and reaches the Factory Backend through the `api.` host API origin.

**Production Factory**:
The Factory Backend and host-wide background work that serve the host API/CLI routes on the Factory Host while the Vercel-hosted Factory Dashboard calls the host API. It owns host-wide background work (Quota Refresher, Google Drive backup, T3 Connect, the Factory Host T3 server). Its `factory.db` and `t3-usage/` sit in `/opt/factory-production/.data` after the #765 cutover, separate from the Preview Factory's.

**Preview Factory**:
The isolated Factory Backend and workers on the same Factory Host as the Production Factory, with their own `factory.db`, `t3-usage/`, state directories, Docker labels, and data directory `/opt/factory-preview/.data` (#765). Its Factory Dashboard is the Preview environment of the one Vercel `factory-dashboard` project, served at the Vercel alias `sf-factory-preview.vercel.app` (Hobby cannot attach a custom subdomain, #765) and calling the Preview backend's `preview-api.<APPS_BASE_DOMAIN>` origin. `modal-sandbox infra dashboard --staging --commit <sha>` deploys the Preview backend and owns its Vercel Preview release, alias, and verification steps. It exists to test a candidate change against the real host environment without touching the Production Factory. A Preview Factory is not a Factory Project's **Staging Environment**.

**Local Factory**:
The Factory Dashboard and Factory Backend running on an operator's own machine, with saved settings and credentials kept in that operator's data directory. It launches Development Sandboxes on Modal like a Factory Host does, but hosts no Resources Dashboard or Hosted Apps. The **installed** Local Factory comes from the Factory Installer and runs the Factory Host images under Docker; the **contributor** Local Factory is the `pnpm run dev` checkout of ADR 0131.

**Factory Installer**:
The one-command installer and `software-factory` launcher that installs, starts, upgrades, and removes an installed Local Factory on a Linux x64 computer. It owns the Compose stack, the generated login, the optional callback tunnel, and the optional login autostart; it is not the contributor setup and does not deploy a Factory Host.
_Avoid_: Setup wizard, bootstrap script, local CLI

**Factory Reservation**:
A time-limited, token-protected claim on one part of the Factory Host: the Production Factory, the Preview Factory, or the whole Factory Host. An agent or operator holds it while it deploys, verifies, restores, or changes that part. Production and Preview reservations coexist; a Factory Host reservation conflicts with both. A reservation whose heartbeat has lapsed is **stale**: it still blocks other work until its previous work is confirmed stopped and it is taken over. The ledger is the standalone host file `/opt/factory-reservations/factory-reservations.sqlite3`.

**Setup Checklist**:
The list at the top of the first-run Setup page showing which Connections and settings are still missing and which Factory Dashboard features each one blocks. It never prevents the dashboard itself from loading.

**Factory State Store**:
The Factory Host's `factory.db`, owned through `FactoryStateStore` and `FactoryDatabase`, holding Factory Apps and Launch Requests, Sign-ins and their Sign-in Leases, repository environment records, and the Factory Config Store. A Local Factory keeps its own copy in its data directory.
_Avoid_: Factory store (unqualified), state volume

### Applications and workspaces

**App Template**:
The factory's canonical starter blueprint for new web applications with optional mobile support. `create-app` copies the selected source, glue, compose, Dockerfile, workspace and skill files from it into a generated project as ordinary project-owned files.

**App Scaffolder**:
The factory tool for creating a new application repository from the App Template. It writes every selected file as ordinary project-owned source.
_Avoid_: Create-base-app, bootstrap script

**Target Repository**:
The source repository selected for sandbox work.

**Default Repository**:
The repository preselected in the Launch Sandbox form until the operator chooses another. It is stored in Factory Settings and chosen from the Repository Catalog; it is a convenience preselection, not itself a Target Repository.
_Avoid_: Default Target Repository, Home repository

**Factory Project**:
A repository generated from the App Template or otherwise worked on with the factory's tools. Its repository files are project-owned; its repository environment records live on the Factory Host.
_Avoid_: Unqualified project

**Repository Environment Records**:
The Factory Host's private records under `env/<repo>/` in `factory.db`, holding a repository's `default.env`, `env.map`, `staging.env` and authored Git identity (ADR 0182, ADR 0241). They are separate from any project repository and retired feature, comparison, adoption and per-app Vercel rows are never read or written.
_Avoid_: Project Store (the retired term), project cache, project database, config store

**Builder Workspace**:
Retired (ADR 0239). Its record stays inert in the `apps` table, and the Factory Dashboard neither creates nor shows it. A running one is settled before the upgrade by `modal-sandbox state settle-builder-workspaces`, which leaves the Target Repository, its worktree, and every other conversation in the sandbox untouched. Existing UI and API terminology calls it a Factory App.
_Avoid_: Factory App (except existing UI/API names), Builder project, prompt project

**Scratch Workspace**:
A retired Builder Workspace (ADR 0239) created without a Target Repository, from the Next.js starter. It starts without a database and is never enrolled as a project.
_Avoid_: Scratch app (except existing code and UI names), blank workspace

**Resource Plane Project**:
A named grouping of application databases and object storage managed by the Resource Plane.
_Avoid_: Unqualified project

**T3 Project**:
A repository checkout or workspace registered with T3 Code to group coding conversations. Multiple Builder Workspaces for the same Target Repository can share one T3 Project.
_Avoid_: Unqualified project

**Hosted App**:
An application deployed to the Factory Host and exposed through the Host Ingress Proxy. Its deployment identity and lifetime are independent of Builder Workspaces and Development Sandboxes.

**Staging Environment**:
A Factory Project's Hosted App on the Factory Host together with the Resource Plane resources it uses.
_Avoid_: production environment

**Host API origin**:
The authenticated `https://api.<APPS_BASE_DOMAIN>` origin that a Vercel-hosted dashboard uses for bounded host calls and direct transfers. It serves the Factory Backend under `/api`, `/launch*`, `/snapshot*`, and `/health`. The Dashboard Basic-auth password stays in the BFF; browser bulk traffic uses a short-lived **Direct-transfer grant**.

**Direct-transfer grant**:
A short-lived HMAC token bound to one method and one allowlisted bulk route (backup download/upload, test artifact, OpenShell or sandbox launch stream). It is minted by `POST /api/host-grants` through the authenticated BFF and accepted only on the Factory Host API origin. It is not a general browser session.
_Avoid_: API key, host credential, signed URL (when a header is used)

**Agent Session**:
A short-lived, revocable browser session issued for an Admin Sandbox agent's authorized dashboard testing. A one-time login code from `modal-sandbox agent-session start` exchanges for an HttpOnly cookie; the session lasts 30 minutes, renews automatically only until its Agent Workflow deadline (at most eight hours), and is revoked by `modal-sandbox agent-session end`. It carries normal dashboard permissions while operator confirmations remain in force (ADR 0232).
_Avoid_: Dashboard password, Basic Auth session, sandbox credential

**Agent Workflow**:
The bounded run whose Agent Sessions share one deadline and revocation. `modal-sandbox agent-session start` opens it through the Factory Host SSH connection and returns the workflow ID; `end` revokes every session it issued, and reaching the deadline ends it even if cleanup does not run (ADR 0232).
_Avoid_: Browser session (unqualified), sandbox login, automation run

**Provider snapshot**:
A durable Factory SQLite record of one exact GitHub or Vercel dataset scope, holding the last successful payload and refresh time plus the latest attempt error. Reads never contact the provider; only an explicit Refresh replaces the payload, and a failure keeps the previous one.
_Avoid_: cache entry, live data

**Vercel Connection**:
The single Vercel account sign-in stored on the Factory Host for deploying the factory's own Factory Dashboard and Factory Docs releases. It is managed in Factory Settings → Connections.
_Avoid_: Per-app Vercel hosting, project Vercel link

**Local Environment**:
Where a Factory Project runs against locally run database and object-storage services on the operator's machine or a VM Sandbox, rather than against the Resource Plane.
_Avoid_: Local Factory (the Factory Dashboard and Factory Backend on an operator's machine)

**Staging Credentials**:
The connection details for a Factory Project's Resource Plane resources, consumed only by its Staging Environment. They are kept in repository environment records as `staging.env`, not delivered to Development Sandboxes unless an operator explicitly pulls them, and a Local Environment never uses them.

**Staging Key**:
Retired by ADR 0241, which encrypts `staging.env` under the Secrets Store key. Until the cutover, it is the age key that encrypts and decrypts a Factory Project's `staging.env`, held only by the Factory Host and Admin Sandboxes (ADR 0154).

**Resource Provisioning**:
Creating the Resource Plane resources a project needs through `create-db` and `create-s3`, which print their connection details. The factory does not create resources on a project's behalf or store them automatically.
_Avoid_: unqualified provisioning, creating a database or bucket by hand and copying its credentials into an environment file

**Portable Core**:
The files a project carries so that anyone can build, test and run it without Software Factory: its ordinary project-owned build and run files in standard formats and conventional names, its documented environment variables, and its lockfile.
_Avoid_: Payload (how files used to be delivered, not what they are for)

**Host Overlay**:
The compose file that `deploy-app` adds at deploy time for what only the Factory Host needs, such as its network, the Resource Plane certificate mount and routing. It is never committed to a Factory Project.

**Launch Request**:
A tracked provisioning attempt to create or relaunch a Builder Workspace. Reconnecting to an already running Builder Workspace does not create a Launch Request.

### Developer checks

**Live Verification Task**:
One independently verifiable post-merge check that must pass against a live environment before work is accepted. It is recorded as one `### Task <k>` entry in its origin issue's `## Live checks` section; several issues may share one check.

**Live Verification Issue**:
Retired (ADR 0252). The legacy separate issue for merged-code Live Verification Tasks was replaced by per-origin `## Live checks` sections (ADR 0249), and its label, selection, body format and marker were removed when live verification merged into `complete-pending-work` with `deploy`.

**Operator Action**:
A settled step that agent work or acceptance waits on. Either an agent carries it out after the operator approves it, where the approval is an operator decision that `list-operator-decisions` asks and records in the item body, or only the operator can perform it by hand, such as a sign-in. `complete-pending-work` with `deploy` runs the approved ones; both `complete-pending-work` and `list-operator-decisions` verify a reported-done operator step read-only via `reconcile-work-items` once `list-operator-decisions` saves the operator's completion report. Distinct from an operator decision, which chooses between outcomes; an approval is one such decision ([ADR 0250](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0250-approvals-are-decisions-and-operator-steps-are-the-only-operator-actions.md)).
_Avoid_: operator decision (for this meaning)

**Pending Work Verification Batch**:
Retired (ADR 0252). The live checks and approved actions of a `complete-pending-work` with `deploy` invocation are the carried-over Phase 1 items that enter Phase 2 plus the claimed deploy claim set; checks stay on their origin issues and dependent checks wait for their passing prerequisites.
_Avoid_: pending verification list

**Developer Check**:
One declared automated check of the repository, such as the sandbox Python suite or the Factory Dashboard build, run by `pnpm check`. Each check is in the **regular** tier (inexpensive logic, contract checks and typechecks) or the **on-demand** tier (Docker services, builds, fresh installs and native journeys). By default `pnpm check` selects the checks and test files the branch's changes reach, widening uncertain impact instead of skipping; `pnpm check --all` runs every check once. Its result is passed, failed, incomplete (a declared prerequisite is missing or a test was skipped) or covered (another selected check confirmed in this run that it runs its tests).
_Avoid_: CI job, test script

### Development sandboxes

**Development Sandbox**:
An isolated execution environment for working on source code and running development tools. It runs in the cloud on Modal (`modal` Sandbox Backend), in Docker's cloud (`docker` Sandbox Backend), or locally on a qualified Trusted Device (`openshell` Sandbox Backend). Several Builder Workspaces can share one, and then share its resources and lifetime.
_Avoid_: Prime Sandbox, Persistent container

**Sandbox Backend**:
The system that executes a Development Sandbox: Modal (gVisor or VM), Docker Cloud, or OpenShell on a Trusted Device. The choice is a Launch Option; the same published environment image is shared, but access, isolation, and supported runtime features differ.
_Avoid_: Sandbox provider, runtime

**Admin Sandbox**:
A Development Sandbox launched with the `admin` Launch Option (`--admin`, `ADMIN_SANDBOX=1`) that receives the Factory Host SSH connection and pin, admin-scoped Host Configuration launch secrets, and Modal SDK and SOPS defaults where supported; it is excluded from the `factory-test-user` credential action and `run-project` refuses it. Repository identity grants no sandbox capability: a non-admin Sandbox receives none of these, and the dashboard's **Is this admin sandbox?** checkbox starts checked for every fresh launch. A Filesystem Snapshot retains the setting read-only, and older snapshots without it restore non-admin (ADR 0161, 0185, 0194, 0220, 0234).
_Avoid_: Factory repository sandbox, software-factory sandbox

**OpenShell Sandbox**:
A Development Sandbox created by OpenShell's Docker driver on a Linux x86_64 Trusted Device. It starts from the same published environment image as a Modal sandbox, runs its `/sandbox` home as a non-root user, starts T3 Code there, and reports the parent Trusted Device in its Workstation Context. A launch, its complete redacted log, and cancellation use Tailscale SSH from the Factory Host, so they do not depend on the parent device's T3 server. ARM64, MicroVMs, snapshots, Docker-in-sandbox, XFCE, and React Native are outside its initial scope.
_Avoid_: Local sandbox, device sandbox

**Docker Cloud Sandbox**:
A Development Sandbox managed by Docker's Agentic Platform in Docker's cloud, with no Trusted Device. It pulls the same published environment image as a Modal or OpenShell sandbox by digest, starts T3 Code, and reports the Workstation Context kind `docker-sandbox`; launching, status, the redacted transcript, cancellation, and termination go through Docker's REST API from the Factory Host. It deletes itself 24 hours after launch, and that deadline is shown before launch and while running. Snapshots, the Builder, pause and resume, local Docker sandboxes, and cross-backend migration are outside its scope.

**Workstation Context**:
The identity an agent session receives describing where it runs: workstation kind, Sandbox Backend, isolation, parent Trusted Device where applicable, repository, Image Manifest revision and digest, capabilities, access, and explicit unknowns. Launch-time CPU and memory (`resources`) are not identity fields: they record the limits the launch resolved, claim a burst only for Modal, and report an explicit unknown for any value the launch cannot report. It is written as `workstation.json` and `workstation.md`, exported as `WORKSTATION_*`, and compiled into managed agent instructions; a sandbox's access is separate from its parent device's access.
_Avoid_: Environment info, context prompt

**Standard Sandbox**:
A Development Sandbox with a lightweight container runtime for workloads that do not require a virtual machine.

**VM Sandbox**:
A Development Sandbox with a virtual machine runtime that supports Docker and workloads requiring virtual machine capabilities.

**Standalone Sandbox**:
A Development Sandbox launched without a selected Target Repository. It can use any Sandbox Backend and can host Builder Workspaces when that backend offers them.
_Avoid_: Empty sandbox, blank runner

**Sandbox Termination Evidence**:
The recorded reason and available facts for why a Development Sandbox stopped: a confirmed operator termination, a confirmed lifetime expiry, or **Unknown** with the exit code, timing, and observation source. Evidence is kept on the Factory Host for three days. The Sandboxes page lists only running sandboxes, so the dashboard does not show this evidence; missing evidence is never presented as a confirmed cause.

**Sandbox Features**:
The runtime and tooling a Development Sandbox was launched with, recorded at launch alongside its Sandbox Backend, Modal Profile where applicable, and testing mode. The Builder offers a running Development Sandbox only when its Sandbox Features include everything the operator selected. They are the Launch Options marked as matched.
_Avoid_: Capabilities, Compatibility key

**Launch Option**:
One entry of the table of things a Development Sandbox can be launched with (the Sandbox Backend, the VM runtime, XFCE, React Native, and so on). It declares the option's command-line flag, its effect on the launch environment, ports and startup stage once, and the command line, the launcher, the recorded Sandbox Features and the CLI reference derive from it (ADR 0150).
_Avoid_: Launch flag, Sandbox switch

**Sandbox Launch Configuration**:
The resolved runtime and tooling choices used to start a Development Sandbox. A Filesystem Snapshot retains these choices so a new sandbox can start with the same configuration.

**XFCE Desktop Sandbox**:
A VM Sandbox with an XFCE graphical desktop available through noVNC Web Ingress.

**Shared Base Image**:
The factory-maintained starting filesystem shared by Standard Sandboxes, VM Sandboxes, and OpenShell Sandboxes. It is published as the Development Sandbox Environment Image (ADR 0201).

**Image Manifest**:
The YAML file `sandboxes/shared/image/manifest.yaml` that declares the Shared Base Image's pinned versions, apt packages, environment, install steps, staged tools and optional layers. A typed loader validates it and one generated Dockerfile compiles it into the published environment image every backend pulls (ADR 0162, ADR 0201).
_Avoid_: Dockerfile, image config

**Development Sandbox Environment Image**:
The one OCI image built from the Image Manifest for Modal, Docker Cloud, and OpenShell, published directly to one public Docker Hub repository by manual dispatch and pulled by digest. Its tag is named by a fingerprint over the generated Dockerfile and every file it copies, so a changed build input selects a new image and a launch never builds one (ADR 0201, ADR 0221). It is root-based, carries both `/root` and `/sandbox` homes, and Modal adds only its browser adapter and optional capability layers on top.
_Avoid_: OpenShell image, Sandbox image, device build, build context

**Playwright Companion Image**:
The public Docker Hub image that carries Playwright, its matching Chromium, and the libraries Chromium needs. It is generated from the `playwright_image` section of the Image Manifest and tagged by that section's fingerprint. No sandbox pulls it at creation; an agent runs it as a temporary Docker container when the T3 Code browser cannot meet a testing requirement (ADR 0231).
_Avoid_: Playwright layer, browser layer, browser image

**GitHub App Access**:
The repository-scoped access path powered by a Factory's **GitHub Organization Connection**: a Development Sandbox receives a **Launch Capability**, not a token, and the Git credential helper and the `gh` command exchange it for a one-hour installation token scoped to one repository, with `contents`, `actions`, `workflows`, `issues`, and `pull_requests` write access and `metadata` read access, so it can write code and workflow files and dispatch manual workflows; repository workflows run only by manual dispatch (`workflow_dispatch`) with no automatic or scheduled trigger (ADR 0179). The App private key stays on the Factory Host; a push still follows the repository's branch protection and rulesets. Failure, cancellation, or termination revokes the capability and its tokens, and a failed revocation stays visible as pending cleanup (ADR 0202, ADR 0219).
_Avoid_: Sandbox token, repository PAT, inherited device credential

**Launch Capability**:
A random `id.secret` issued for one Development Sandbox and one repository, stored only as a digest. It is delivered as `FACTORY_GITHUB_CAPABILITY` beside the endpoint in `FACTORY_GITHUB_TOKEN_URL`; the sandbox posts it for a short-lived GitHub installation token. Every Development Sandbox Backend (Modal, OpenShell, Docker Cloud) uses it instead of a broad `GH_TOKEN`; it expires on its own and is revoked when the launch ends (ADR 0202, ADR 0219).
_Avoid_: GitHub token, access token

**Sandbox Virtualenv**:
The `.venv` at a Development Sandbox's checkout root, installed from `requirements.txt` when Modal tooling is enabled. It is the environment commands fall back to when no Worktree Virtualenv resolves (ADR 0174).
_Avoid_: Main venv, shared venv

**Worktree Virtualenv**:
A `.venv` belonging to one linked Git worktree, with an editable install that points at that worktree. The worktree resolver creates it on first use and prefers it over the Sandbox Virtualenv (ADR 0174).
_Avoid_: Per-conversation venv, branch venv

### Snapshots and persistence

**Filesystem Snapshot**:
A retained capture of a Development Sandbox's root filesystem that can seed a new sandbox, including all workspaces in that filesystem. Running processes, separately stored Builder Workspace tracking records, and persistent volumes are outside its scope. A restored snapshot strips copied Codex and Claude credential files from primary and numbered account homes before Provider and T3 startup; the image itself still holds their raw bytes until deleted.
_Avoid_: Container backup, sandbox image

**Source Sandbox**:
The Development Sandbox from which a Filesystem Snapshot was captured. Its identity is distinct from any new Development Sandbox launched from that snapshot.

**Snapshot Registry**:
The catalog of Filesystem Snapshots and their associated sandbox metadata. Removing a catalog entry does not delete the retained image.

**T3 Code Persistent Storage Volume** (retired; superseded by the Factory Host `t3-usage/` store in ADR 0169):
Historical Modal Volume (`t3code-usage-v1`/`v2`) for T3 Code usage records. Replaced by Factory Host-backed HTTPS storage (`<state_root>/t3-usage/`) keeping the `records-1` usage-only layout so sandboxes across Modal profiles share combined history (ADR 0156, ADR 0169).

**Usage Copy**:
A copy of an OpenCode or Antigravity provider database that keeps the schema and row identities but only the fields T3 Code's usage reader reads, so conversation text never leaves a Development Sandbox. The sandbox writes Usage Copies, the Factory Host accepts only Usage Copies, and archive restores and imports redact to them (ADR 0156, ADR 0169 amendments).
_Avoid_: Slim copy, usage export, conversation copy

**Conversation Database**:
The sandbox's own full OpenCode or Antigravity database, which holds conversation text. It stays in its Development Sandbox and in any Filesystem Snapshot taken from it; only its **Usage Copy** leaves.
_Avoid_: Conversation copy, transcript store

**T3 Usage Backup**:
A complete age-encrypted archive of the Factory Host `t3-usage/` store, uploaded to the **Software Factory Backups** Drive folder. The Factory Backend creates one daily at 03:00 UTC, keeps the newest 30 successful snapshots, and never prunes after a failed attempt (ADR 0172).
_Avoid_: Snapshot (unqualified), usage export

**Recovery Passphrase**:
The passphrase that opens a **T3 Usage Backup**. The Factory Backend keeps an encrypted copy for unattended backups; the operator keeps an independent copy outside the Factory Host for recovery after host loss (ADR 0172).
_Avoid_: Backup password, Drive password

**Software Factory Backups Folder**:
The one Google Drive folder the Factory Backend creates and confines every backup operation to. `drive.file` is a file-grant scope, not a folder boundary, so the folder is enforced by application code (ADR 0172).
_Avoid_: Backup directory (unqualified)

**T3 Usage Restore Preview**:
A validated, summarized staging copy of a **T3 Usage Backup** shown before replacement. While it is open, usage writes pause; confirming swaps the staged store in atomically, and cancelling or an invalid archive leaves current usage untouched (ADR 0172).
_Avoid_: Restore plan, import preview

### Agents, access, and sign-ins

**T3 Code Server**:
The service for coding-agent conversations, source workspaces, and browser or desktop access to those conversations. Every Development Sandbox runs one, always at the same T3 Code version (ADR 0152). The Factory Host's own T3 Code Server is a separate persistent service (ADR 0168).

**T3 Connect Account**:
The shared T3 sign-in associated with a Factory Host for making Development Sandboxes available to clients signed into the same account.

**T3 Connect Link**:
A Development Sandbox's registration with a T3 Connect Account, allowing clients of that account to discover and access its T3 Code Server.

**Codex Provider**:
The OpenAI coding agent available through T3 Code in a Development Sandbox.

**Claude Provider**:
The Anthropic Claude Code coding-agent integration available through T3 Code in a Development Sandbox.
_Avoid_: claudeAgent, Anthropic Provider

**Antigravity Provider**:
The Google Gemini coding-agent integration available through T3 Code in a Development Sandbox.

**OpenCode Provider**:
The OpenCode coding-agent integration available through T3 Code in a Development Sandbox.

**Pairing URL**:
An access link authorizing a browser or desktop app to connect to a Development Sandbox's, a Trusted Device's, or the Factory Host's T3 Code Server. A Pairing URL is created only when the operator asks for one, and each is single-use with a 24-hour lifetime (ADR 0168, ADR 0205).

**SSH Connection**:
A re-copyable username-and-password credential generated on demand inside a running Modal Development Sandbox for password-based SSH access from a device without the **Modal Sandbox SSH Key**. Each connection is a UID-0/GID-0 alias user `sf-<8hex>` (home `/root`, shell `/bin/bash`) whose password is stored only in the root-only `0600` file `/etc/factory/ssh-connections.json` inside that sandbox, never in `factory.db` or logs; `root` itself remains key-only. Enabled solely by `Match User sf-*` in `/etc/ssh/sshd_config.d/00-sf-connections.conf` (terminated by `Match all`) and scrubbed from a Filesystem Snapshot on resume before `sshd` starts (ADR 0258).

**Trusted Device**:
An operator-approved computer running its own T3 Code Server that has Factory-installed Factory Host SSH and GitHub access. It is added in **Factory Settings → Devices**, either by scanning the operator's tailnet and connecting a device (Factory mints the enrollment Pairing URL over Tailscale SSH) or by pasting a Pairing URL, receives only the access the operator confirms, and can be tested, refreshed, or cleaned up from the dashboard; once its Tailscale address is known, Factory manages it over Tailscale SSH. An installed device stores only its bound client credential and Factory Host SSH identity; it fetches short-lived GitHub tokens through the Factory Host without holding the App key or a broad GitHub token on disk (ADR 0219). An installed device also offers **T3Code**, which mints a separate single-use 24-hour Pairing URL for the operator's own T3 client from the saved session. A Linux x86_64 Trusted Device with Docker, the OpenShell CLI, Landlock, and Tailscale SSH can host OpenShell Sandboxes. It is not a Device Sign-in.
_Avoid_: Paired device, managed device, T3 device

**Tailscale Connection**:
The Factory Host's own Tailscale node state and its most recent netmap scan, shown in **Factory Settings → Devices**. The host joins through its own browser sign-in; Factory stores no auth key or Tailscale API client. A tailnet tag is optional but recommended, and an untagged host is warned that it inherits the operator's user identity (ADR 0205).

**Tailnet Scan**:
The Factory Host's view of its Tailscale netmap in **Factory Settings → Devices**, with each visible peer's owner, tags, address, last-seen time, direct or relayed path, and key expiry. A scoped tailnet policy intentionally limits the scan to devices the host may use; scanning or listing grants no access. Selected **Connect** and the operator's confirmation of the device's T3 user are the access decision, followed by the explicit install confirmation; a device may still be added manually with a Pairing URL (ADR 0205).

**Factory Host T3 Code Server**:
The persistent T3 Code Server on the Factory Host, used for host administration and reached at `t3.<APPS_BASE_DOMAIN>`. It is separate from Development Sandboxes and shares its state directory with the Factory Backend (ADR 0168).

**Modal Profile**:
A named credential configuration used to select Modal access for factory operations. It is managed as a Connection.
_Avoid_: Unqualified profile, multi-profile configuration

**Provider Account**:
The card for one external identity under a Provider: a ChatGPT account, an Anthropic subscription, or a Google account. It is named by that identity once the identity is known, and by the operator until then. It holds Sign-ins: zero or more for an exclusive Provider, and exactly one for a shared Provider. Sign-ins on one card authenticate the same identity and share its quota, and one identity cannot appear on two cards of the same Provider.
_Avoid_: Unqualified account

**Provider Attachment**:
The binding of one Provider for one Development Sandbox to a Sign-in Lease: the credential files of a leased exclusive Sign-in staged directly inside the sandbox at its account home, the environment of a leased Shared Sign-in, or manual sign-in for a Shared Provider without a leased Sign-in. An unattached Codex or Claude Provider has no Provider Attachment and is disabled in T3 Code for that launch while its CLI stays installed. The sandbox receives the attachment, never the parent Trusted Device's credentials (ADR 0206, ADR 0214).
_Avoid_: Profile mount, credential copy

**Provider Plan**:
The secret-free per-sandbox list of Provider Attachments and the files T3 Code needs from them, built from the Provider Registry and applied by one shared interpreter before T3 starts (ADR 0206).
_Avoid_: Provider config blob, startup copy

**Provider Registry**:
The single table of Providers (Codex, Claude, Antigravity, and OpenCode) from which the backend and the Factory Dashboard derive each Provider's title, credential files, sharing mode (exclusive or shared), and whether it has a quota (ADR 0149, ADR 0214).
_Avoid_: Provider list, Provider enum

**Sign-in**:
One saved credential for one Provider inside one Provider Account. Codex, Claude, Antigravity, and OpenCode each have Sign-ins, named by their Provider. A Sign-in is unsigned until its first login. It is ready when it holds a verified credential, sign-in required when its refresh credential was revoked, and unknown when a held lease awaits recovery.
_Avoid_: Unqualified profile, Codex Profile, Codex Credential Profile, Claude Profile, Claude Credential Profile, Antigravity Profile, OpenCode Profile, Factory Host Sign-in (replaced by Sign-in), Sign-in Pool (replaced by Sign-in Lease), Sandbox Claim (replaced by Sign-in Lease), Profile Pool, Profile group, profile allocator

**Exclusive Sign-in**:
A Sign-in whose credential rotates, so that one consumer at a time may hold it (Codex and Claude). Each exclusive Sign-in needs its own login; a copy of a credential is not another Sign-in. A refreshed credential is saved back before the Sign-in is leased again.

**Shared Sign-in**:
The single Sign-in of a shared Provider (Antigravity and OpenCode), which any number of consumers may hold at once. A shared card holds exactly one. An OpenCode Shared Sign-in is a saved API key rather than a browser login.

**Sign-in Lease**:
One consumer's bounded use of one Sign-in. The consumers are a Modal sandbox, an OpenShell sandbox, a Docker Cloud sandbox, the Quota Refresher, and a short host-side token refresh. A lease ends when its consumer releases it. A lease whose end cannot be confirmed is held, and a held exclusive lease leaves its Sign-in an Unknown Sign-in.

**Automatic Sign-in Selection**:
The choice a consumer makes when it does not name a Sign-in: the first eligible Sign-in of the Provider, ordered by its card's primary rank and then by creation order. A Sign-in is eligible when it is ready, not removal pending, not held by a login attempt and, if exclusive, not leased. An operator's **Set primary** moves a card to the front of that order. Automatic is the default for an Exclusive Sign-in Provider (Codex and Claude) of a launch; a launch may instead name Selected Accounts. A Shared Sign-in Provider (Antigravity and OpenCode) shows Selected Accounts directly and has no Automatic choice; zero checked accounts sends **No Sign-in Selection**.

**Selected Accounts**:
The Provider Accounts that one launch names for one Provider, instead of Automatic or **No Sign-in Selection**. The launch leases one eligible Sign-in from each selected account, in account order, and gives each account its own T3 provider instance so that concurrent threads and delegates can use them together. If any selected account cannot be leased, the launch stops before its sandbox exists, releases what it took, and reports the account and the reason; the selections remain on the form. Exclusive Sign-in Providers (Codex and Claude) keep Automatic and Select accounts, with at least one account required under Select accounts. Shared Sign-in Providers (Antigravity and OpenCode) show account checkboxes directly with every eligible account pre-checked in account order, ineligible accounts visible, disabled, and unchecked with their reason, and **Launch Sandbox** disabled while eligibility loads or fails; operator edits survive Refresh sign-ins and HTTP 409 refusals. A Shared Provider with zero checked accounts sends **No Sign-in Selection**.
_Avoid_: Multi-account launch, Sign-in list

**No Sign-in Selection**:
The explicit launch selection `none` for one Provider. It skips leasing for that Provider, records the reason `not_selected`, and prints `none (not_selected)` in the launch log. For a Shared Sign-in Provider (Antigravity and OpenCode) the sandbox starts that Provider for manual sign-in, and a Shared Provider sends `none` when zero of its accounts are checked or when it has no saved Sign-in and is hidden. For an Exclusive Sign-in Provider (Codex and Claude) explicit `none` yields no lease and the Provider is disabled in T3 Code for that launch, with primary and extra-account instances `enabled: false`, the CLI still installed, and `setupMode` managed. Automatic or omitted `sign_ins` and Sign-in IDs remain unchanged for other callers.

**Primary Selected Account**:
The first of a launch's Selected Accounts in the Provider's account order. It takes the default T3 provider instance and the default CLI home of its Provider, and the Writing Model of that sandbox follows it. The Primary Selected Account is shown before launch and stays fixed for that sandbox.

**Unknown Sign-in**:
A Sign-in held because a lease could not be confirmed as saved or stopped, because an exclusive lease outlived its time limit, or because a Modal sandbox with staged credentials stopped abruptly (timeout, crash, or termination outside Factory). It stays unavailable until an operator recovers it, which clears the held lease. The stored copy may then be older than the consumer's copy, and any credential rotation may require signing in again.

**Sign-in Removal**:
Removing a Sign-in or a Provider Account from Factory. A Sign-in marked removal pending receives no new lease at once, and it is deleted when its last active or held lease ends; removing the last Sign-in of an exclusive card removes the card. Removal forgets the Sign-in in Factory and never revokes the provider's authorization.

**Device Sign-in**:
A Codex Sign-in dedicated to one operator-selected device running a T3 Code Server, for coding work on that device. Each device has a separate Sign-in, which may authenticate the same Provider Account as other Sign-ins and share its quota.

**Codex Login Attempt**:
A bounded attempt to establish or replace one Codex Sign-in's saved ChatGPT login. It retains its identity when the operator leaves and returns to the Factory Dashboard.

**Claude Login Attempt**:
A bounded attempt to establish or replace one Claude Sign-in's saved Anthropic login through in-dashboard OAuth code submission. It retains its identity when the operator leaves and returns to the Factory Dashboard.

**Antigravity Login Attempt**:
A bounded attempt to establish or replace one Antigravity Sign-in's saved Google login. It retains its identity when the operator leaves and returns to the Factory Dashboard.

**Writing Model**:
The single AI model, chosen in Factory Settings → General from the Writing Model catalog, that drives T3 Code source-control writing and text generation in newly launched Development Sandboxes. Each Writing Model option reports `provider_ready` and `provider_detail` from its Provider's Sign-in eligibility. It has no fallback model.
_Avoid_: Text Generation Model, Source Control Writer Model (these remain only as T3 Code setting names), Fallback Model

**Quota Refresher**:
The factory capability that checks provider quota windows on a schedule and, for each Provider whose Ping Setting is on, starts eligible unused windows with a Quota Ping. It takes a Sign-in Lease on an eligible Sign-in of each Provider Account it checks, and skips an account with none. The operator can also run it on demand.

**Model Fallback**:
Retired (ADR 0239; supersedes ADR 0146). The Factory Backend, the sandbox runtime and the Factory Dashboard no longer provide Model Fallback. Running enrollments are settled before the upgrade.

**Scheduled Refresher Run**:
A Quota Refresher run that occurs by itself every Ping Interval, as opposed to a run the operator triggers.
_Avoid_: Automatic Refresher

**Ping Interval**:
How often Scheduled Refresher Runs occur. It is one setting for all Providers.

**No-ping Period**:
A daily period, in a chosen timezone, in which Scheduled Refresher Runs still observe quotas but send no Quota Pings. Runs the operator triggers are not held back by it.
_Avoid_: Quiet hours

**Ping Setting**:
A per-Provider switch deciding whether the Quota Refresher may send Quota Pings for that Provider's Sign-ins. Quota observation continues when it is off.

**Quota Ping**:
A minimal provider request made by the Quota Refresher to start an eligible unused quota window. A successful request does not itself confirm the window's reset time.

**Pending Reset**:
A successful Quota Ping for which the provider has not yet reported the five-hour window's reset time.

**Shared Agent Configuration**:
Editor and agent settings supplied to Development Sandboxes, compiled from the Orchestration Spec.

**Orchestration Spec**:
The single operator-editable document, kept in Factory Settings, that declares the shared agent runtime configuration (T3 defaults), the Writing Model catalog, the Writing Model selection, and non-secret OpenCode settings. It never holds a credential, and it deliberately carries no factory-wide Subagent Model default and no prompts.
_Avoid_: Agent config file, Orchestration config

**Subagent Model**:
The model a T3 `delegate_task` child uses when its caller passes an explicit target or when an operator selects one for that conversation. There is no factory-wide default; otherwise children inherit the caller's model.
_Avoid_: Default subagent model, delegation default

**Built-in Default**:
The version-controlled starting content of the Orchestration Spec that ships with the factory. A section the operator has not saved follows it.
_Avoid_: Seed, Factory preset

**Customized Section**:
A section of the Orchestration Spec that the operator has saved and that therefore stays as saved, even when its Built-in Default changes. The Factory Dashboard flags it when the default has since changed, and the operator can reset it to the default.
_Avoid_: Overridden section, Forked section

**Shared Agent Skills**:
Factory-maintained agent skills available across workspaces in a fresh Development Sandbox. Their runtime home is `skills/` in the GitHub `config` repository, seeded once from the public `sandboxes/shared/skills/` Built-in Default when absent, edited from the Factory Dashboard **Skills** page and injected host-side before agent services start on every fresh launch. A fresh launch fails before creating a sandbox when `config/skills/` cannot be read or is invalid. A sandbox resumed from a Filesystem Snapshot retains the skills captured in that snapshot, and a running sandbox keeps its copy.

**Work-Item Lifecycle Skills**:
The tightly coupled group of thirteen factory skills covering the full lifecycle of GitHub issues and pull requests—design alignment (`align-design`), triage, labeling, delivery and deployment acceptance (`complete-pending-work`), operator question listing and answer recording (`list-operator-decisions`), per-item reconciliation (`reconcile-work-items`), issue creation (`create-issue`), implementation and review coordination (`implement-work`), operator decision questions (`detailed-questions`), operator-step confirmation (`detailed-operator-steps`), pull request evidence (`pr`), commit/sync/merge/feedback mechanics (`save-changes`), stack deployment acceptance (`deploy-core-factory-stack`), post-merge feedback submission (`agent-feedback`), and stale-claim recovery (`release-claims`). Removing any member breaks part of the workflow. `agent-feedback` is a cross-boundary member that is also a **Shared Agent Skill**, and `release-claims` is operator-only crash recovery. Distinct from **Shared Agent Skills** as a whole and from the narrower pair of pending-work entry points (`complete-pending-work` and `list-operator-decisions`).

**Home Egress**:
Use of the operator's home internet connection for outgoing provider requests from their Factory-managed coding sessions.

**Preferred Egress Gateway**:
The operator-selected device whose internet connection is preferred for outgoing provider requests from Factory-managed coding sessions. It may travel between networks and is distinct from the devices used to access or manage a Development Sandbox.

### Modal billing and credits

**Modal Workspace**:
The Modal resource grouping accessed through a Modal Profile, with billing and credit allowances shared across its apps and environments. Multiple Modal Profiles can access the same Modal Workspace.
_Avoid_: Modal Profile balance, sandbox account

**Monthly Free Credits**:
The usage credit allowance included in a Modal Workspace's free plan for a monthly credit period.

**Free Credits Used**:
The portion of a Modal Workspace's Monthly Free Credits consumed during that month. The dashboard does not claim this figure, because Modal's billing API exposes a generic Credits adjustment that may include other credit sources.
_Avoid_: Billed cost, total sandbox cost, recorded usage

**Free Credits Remaining**:
The unused portion of a Modal Workspace's Monthly Free Credits. Modal's billing API does not expose this balance, so the dashboard cannot display it.
_Avoid_: Remaining sandbox budget, estimated remaining

**Recorded Usage**:
A Modal Workspace's metered cost for a billing cycle, as reported by Modal's billing summary and shown before adjustments.
_Avoid_: Free credits used, remaining credits

**Applied Credits**:
The `Credits` adjustment Modal reports against a Workspace's metered cost in a billing cycle, shown as a positive amount. It is not a remaining balance and excludes separate storage and network allowances.
_Avoid_: Free credits remaining, verified credit balance

### Docker Cloud billing and credits

**Docker Cloud usage**:
The account-wide compute usage and credits for the Docker account behind the Factory Host's Docker Connection, as reported by Docker's Sandboxes billing API and stored in the saved Docker Cloud usage snapshot. It covers activity outside Software Factory and is not a Modal Workspace.
_Avoid_: Docker workspace usage, Docker Cloud Workspace

### Configuration and secrets
**Core Secrets Stack**:
The stack that stores repository secrets, prompts and scripts: the Secrets Dashboard on Vercel, the Secrets Store API on the Factory Host and the Secrets Store. It is outside the Core Factory Stack (ADR 0241).
_Avoid_: Secrets Backend, secrets app, env store

**Secrets Dashboard**:
The single Next.js app on Vercel that shows and edits a Core Secrets Stack's repositories, reveals one value at a time, downloads the backup and rotates the age key (ADR 0241).
_Avoid_: Secrets Backend, secrets console

**Secrets Store**:
The Core Secrets Stack's own SQLite file on the Factory Host, holding each repository's env files, mapped files, `env.map`, prompts and scripts as age ciphertext (ADR 0241).
_Avoid_: Project Store (the retired term), secrets database, vault

**Secrets Store API**:
The host-side service that owns the Secrets Store and the private key file. It performs encryption, reveal, rotation and backup for the Secrets Dashboard, and serves launch bundles to the Factory Backend. It has no UI (ADR 0241).
_Avoid_: Secrets Backend

**Repository Prompt**:
A text prompt stored for one repository and injected into the instruction files of that repository's sandboxes, never into the repository's own `AGENTS.md` (ADR 0241).
_Avoid_: Agent instructions, system prompt

**Repository Script**:
A script stored for one repository and placed on the PATH of that repository's sandbox terminals (ADR 0241).

**Age Key Rotation**:
The operation that decrypts every Secrets Store record with the active key, encrypts it under a newly confirmed key, verifies every record and then replaces the key file (ADR 0241).
_Avoid_: Key reset


**Bootstrap Configuration**:
The deployment-time configuration (the root `.env` file): the dashboard login, App Base Domain, the Factory Host's SSH access, and deployment tokens. It holds no credential the running Factory Backend uses, and a Local Factory needs none. The Factory Host connection saved in the Dashboard becomes authoritative after activation; `.env` remains the first-install and explicit-recovery input.
_Avoid_: Factory Environment Configuration, environment configuration

**Factory Test User**:
The one global, local-only identity (an email, a name, and a write-only password) that every project's local app signs in with. It is held in Host Configuration and edited under Factory Settings → Workspace, it is off by default and never exists in a Staging Environment or production, and it carries identity only; project roles stay project-owned (ADR 0234).
_Avoid_: test account, seed user, default login

**Factory Test User Provisioning**:
The step that makes the Factory Test User exist in a project's local auth database with the saved email, name, and password. `run-project` runs it through the copied auth starter module's ensure capability, which is active only when `NODE_ENV` is `development` or `test` and the app is served from localhost. It looks the user up by a stable ID, updates that row in place when the credential changes, and refuses an email that belongs to another user. It is never a project seed script (ADR 0234).
_Avoid_: seeding, project seed script, adoption step

**Factory Test User Sign-in**:
The step in which `run-project` signs the local app in as the Factory Test User through the local sign-in helper, reading the identity from the Factory Host at run time rather than from a launch-time snapshot. The T3 preview stays unsigned, because the preview tools cannot carry the helper's session without exposing the password; the run reports that as the operator's next step. A Factory Host that cannot be reached makes `run-project` skip provisioning and sign-in, start the app, and report the skip (ADR 0234).
_Avoid_: auto-login, RUN_ORG_APP_LOGIN

**Factory Registry**:
A plain typed table in code that states one kind of fact the factory needs exactly once (the Host Configuration keys, the Provider Registry, the Launch Options, the stack image table). Everything else that needs the fact derives from it or is checked against it (ADR 0148, principle 12 of `VISION.md`). The Orchestration Spec and the Image Manifest are recorded YAML exceptions (ADR 0155, ADR 0162).
_Avoid_: Config table, constants file, Snapshot Registry (a different thing)

**Generated Block**:
A region of a documentation page between `<!-- generated:name -->` and `<!-- /generated:name -->` markers whose content a Factory Registry produces. `python -m sandbox.docgen` rewrites it, `--check` and a test fail when it is stale, and a maintainer edits the registry, never the block.
_Avoid_: Auto-generated docs, template section

**Connection**:
One saved credential for an external service the factory uses, other than a Provider Sign-in or the T3 Connect Account: a Modal Profile, the GitHub Organization Connection, the Cloudflare tunnel token, the configuration-store decryption key, the Resource Plane admin token, the Docker Connection, or the Factory Host connection. Managed in Factory Settings and never shown again after saving.
_Avoid_: Unqualified credential, secret setting

**Factory Host Connection**:
The address, SSH user, port, private key, and confirmed public host keys the operator verifies under Settings → Connections → Factory Host. It is one write-only Host Configuration record (ADR 0185); it is delivered only to Admin Sandboxes, and the Factory Host operations use it over the strict host-key-checked SSH boundary. `.env` remains the source for first installation and explicit recovery.
_Avoid_: Host SSH config, VPS connection

**Docker Connection**:
The one refreshable Docker OAuth session the Factory Host holds for Docker Cloud Sandboxes, established by **Sign in with Docker** in Factory Settings → Connections through Docker's device flow. The access and refresh tokens live in the hidden Host Configuration secret `docker_connection`; the Factory Host refreshes them on demand, and they are never delivered to a sandbox. A revoked or expired session is restored by signing in again (ADR 0210).
_Avoid_: Docker token, Docker profile

**Settings Export**:
A portable file of an operator's Factory Settings that another Factory Dashboard can import. It never contains a Connection or a Sign-in, so it is safe to share.
_Avoid_: Backup, config dump

**Central Config Store**:
The private GitHub `config` repository. It keeps the Host Ingress Proxy backup and the pre-migration archive. The Pinned Host Key lives in the Factory Config Store (ADR 0211); Raw Notes and the Scratchpad are retired (ADR 0251), and repository environment records live on the Factory Host.
_Avoid_: Central secrets repo, env-store, caddy-store, project store

**Factory Config Store**:
The Factory Host's record of the Pinned Host Key (`factory-host/known_hosts`), kept in `factory.db` with the same path and compare-and-swap contract as Repository Environment Records (ADR 0211). The CLI reads the pinned key from the Factory Host; nothing reads it from GitHub after the one-time import. The Raw Notes `raw/` root is retired (ADR 0251).
_Avoid_: Central Config Store (for these records), config repo, config store

**Pinned Host Key**:
The Factory Host's public SSH host key, confirmed once by the operator with `modal-sandbox host pin` or by activating the Factory Host connection in Settings, and kept in the Factory Config Store or that connection. Every SSH command to the Factory Host checks strictly against it; a changed key is refused and never refreshed automatically, except when the operator deliberately confirms a replacement in the Dashboard.
_Avoid_: trusted key, accepted host key, known host

**Environment Mapping Manifest**:
A repository-specific mapping from stored environment files to their destination paths in an application workspace.

**Repository Environment Cache**:
A local, decrypted copy of a Target Repository's environment files and their destination mappings, shared by its Git worktrees. It is separate from the encrypted source files in the Repository Environment Records.
_Avoid_: Repository Vault Cache

**In-Repo Secrets Directory**:
A repository-local directory for private credential files kept outside version control.

**GitHub Organization Connection**:
One GitHub App and organization per Factory, managed under **Factory Settings → Connections**. The App is created through GitHub's App Manifest flow or imported from existing credentials and verified against GitHub; its App ID, installation ID, and write-only private key are Host Configuration keys (`github_app_id`, `github_app_installation_id`, `github_app_private_key`), while organization metadata, permissions, repository selection/count, errors, and one-time flows live in `factory.db`. Runtime operations use short-lived installation tokens with Metadata read and Contents, Actions, Workflows, Issues, and Pull requests read/write; a Development Sandbox's exchanged installation token instead has the same repository-scoped write access with Metadata read, while repository workflows run only by manual dispatch (`workflow_dispatch`) with no automatic or scheduled trigger (ADR 0179). The legacy runtime `gh_token`/`gh_org_name` keys are retired and purged; once connected there is no PAT fallback. A suspended, under-permissioned, or removed installation reports a clear reconnect error; responses and logs never return the App key or tokens (ADR 0219).

**Modal Sandbox SSH Key**:
The dedicated client key pair for authenticating SSH access to Development Sandboxes. The operator sets its public half in Factory Settings.

### Application ingress

**App Base Domain**:
The shared DNS base for the Factory Dashboard (at the bare domain), Resources Dashboard, Factory Docs, and Hosted App hostnames.

**Host Ingress Proxy**:
The shared public web entry point for Hosted Apps and other services on the Factory Host.

**Cloudflare Tunnel**:
The application ingress connecting a sandbox web service to a configured public hostname.

**Cloudflare Tunnel Domain**:
The public hostname associated with a sandbox's Cloudflare Tunnel.

**Metro Tunnel**:
The public access path to a mobile application's development bundler inside a Development Sandbox.

**noVNC Web Ingress**:
The browser access path to an XFCE Desktop Sandbox's graphical desktop.

### Notes and catalogs

**Scratchpad**:
Retired (ADR 0251). The `/scratchpad` page, its navigation tab and count, its components and state modules, and the Scratchpad Setup Checklist blocker were removed from the Core Factory Stack with no replacement page. The `sandbox.scratchpad` and `sandbox.issues` packages and `/api/scratchpad/*` routes were deleted.

**Raw Note**:
Retired (ADR 0251). Verbatim Scratchpad notes were removed; the `raw/` root is gone from the Factory Config Store, and existing records are deleted on upgrade. The GitHub `config` repository's historical archive stays untouched.

**Issue Draft**:
Retired (ADR 0251). Scratchpad Issue Drafts, GitHub publication, and open-issues browsing were removed. GitHub issue filing remains only through the Agent Feedback API.

**Issue Improvement Prompt**:
Retired (ADR 0251). The prompt and the Factory Settings Prompts section were removed from the Orchestration Spec, stored settings, and Settings Export schema 6.
_Avoid_: Improve Prompt, Issue Template

**Work on Issues Template**:
Retired (ADR 0239, ADR 0251). The template and Builder handoff were removed by ADR 0239; the remaining Scratchpad issue selection was retired with the Scratchpad by ADR 0251.
_Avoid_: Work on Issues skill, issue skill

**Repository Catalog**:
The factory's saved list of accessible GitHub repositories available for selection in the Launch Sandbox form and Factory Settings.
_Avoid_: Repository Catalog Cache

**Agent Feedback API**:
The Factory Backend route at `POST /api/agent-feedback/submissions` that an agent calls from a Development Sandbox with the `agent-feedback` credential action to file GitHub issues for problems or improvements it found. Each report becomes one GitHub issue on the factory repository; the API stores no reports and has no Inbox.
_Avoid_: Agent Feedback Inbox, Agent Feedback Report, Agent Feedback Receipt
