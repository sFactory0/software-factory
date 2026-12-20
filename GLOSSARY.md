# Software Factory

Cloud development environments, persistent application resources, and the application starter shared across the factory.
Resource-specific terms are defined in the [Resource Plane glossary](https://github.com/YoungMahesh/software-factory/blob/main/resource-plane/GLOSSARY.md).

## Language

### Factory and interfaces

**Execution Plane**:
The factory subsystem for provisioning and managing Development Sandboxes and their development tooling.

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
The shared backend for the Factory Dashboard and Modal Sandbox CLI, responsible for managing Development Sandboxes, Builder Workspaces, Launch Requests, and Filesystem Snapshots.
_Avoid_: Hosted Sandbox Control Plane, Hosted Modal Control Plane, Factory Dashboard Backend, unqualified control plane

**Deployment Backend**:
The backend for deploying the Core Factory Stack, Resources Dashboard, Factory Docs, and Staging Factory, with deployment progress and outcomes retained independently of the services it deploys. It is part of the Core Deployment Stack.

**Core Factory Stack**:
The deployable set of core services and artifacts that make a Factory Dashboard work: the Factory Backend (with its automation worker and runtime), the Vercel Factory Dashboard release, both Development Sandbox Environment Image variants, and the Host Ingress Proxy route configuration for the apex CLI/API paths and the `api.` origin. The **Deploy Core Factory Stack** button deploys it from one pinned `main` commit. It excludes Deployment Backend, Deployment Dashboard, the Resource Plane and Resources Dashboard, Factory Docs, Staging Factory, the Factory Host T3 server, and fresh-host commissioning (Docker and SSH setup, the host key pin, Deployment Backend bootstrap, Caddy wildcard TLS and DNS, and root `.env`). The Factory Host dashboard web fallback is retired.
_Avoid_: Factory stack (unqualified), production stack

**Core Deployment Stack**:
The deployment machinery the Factory uses to deploy the Core Factory Stack and other targets: the Deployment Backend (its API and its dashboard, docs, resources, and staging workers, with its SQLite state and snapshots preserved), the Vercel Deployment Dashboard release, the deployment images (`deployment-backend-api`, `deployment-backend-worker`, and `deployer-web`), and the Host Ingress Proxy route configuration for `deploy.` and `/deployment-api`. The **Deploy Core Deployment Stack** button in the Factory Dashboard's **Factory Settings → Deployment** section deploys it from one pinned `main` commit; the Factory Host dashboard web fallback is retired.
_Avoid_: Core Deployment Control, Deployment Control Stack, Deployer Stack

**Official Release Channel**:
The maintainer-published Software Factory release stream. `.github/workflows/official-release.yml` (manual dispatch, ADR 0179) publishes an immutable version tag, a checksummed source archive, and an `official-release.json` manifest that pins all 12 required public images by `sha256` digest: ten GHCR stack images and both Docker Hub environment variants. The 12-image manifest and CI list remain unchanged after host-fallback retirement: `dashboard-web` stays for Staging and Installed Local Factory, and `deployer-web` publication remains a separate future decision. Consumers resolve and verify a release anonymously and never need a GitHub credential, personal access token, organization name, GHCR login, or GitHub App for deployment (ADR 0218, ADR 0221).
_Avoid_: latest build, release branch, self-built release

**Consumer Deployment Mode**:
The deployment mode selected by `FACTORY_DEPLOYMENT_CHANNEL=official-release`: updates resolve and verify a published Official Release, extract its checksummed source archive, and deploy the digest-pinned images from public GHCR and Docker Hub. It requires no GitHub token, organization, registry credential, or GitHub App for deployment. The default is Source Deployment Mode (ADR 0218, ADR 0221).

**Source Deployment Mode**:
The default contributor/fork deployment mode (`FACTORY_DEPLOYMENT_CHANNEL=source`, also the behavior when the variable is unset). It checks out the configured source repository and builds or pulls commit-tagged images with deployment GitHub/GHCR credentials in the Bootstrap Configuration; those credentials are never runtime Connections or sandbox launch variables (ADR 0218).

**Official Release Onboarding Wizard**:
The loopback-only local page and API started by `modal-sandbox onboard` before a dashboard exists. It collects the release, Factory Host SSH access, App Base Domain, dashboard login, and optional Cloudflare DNS token; it rejects GitHub credential fields, keeps secrets in process memory only, verifies and extracts the Official Release source, and runs the existing host deployment commands with GitHub credential variables scrubbed (ADR 0218).
_Avoid_: Factory Dashboard setup page, Local Factory `/setup`

**Deploy Kind**:
One entry of the table of deployment jobs the Deployment Backend runs (the Core Factory Stack through the `dashboard` kind, the Factory Docs, the Resources Dashboard, and the Staging Factory). It declares the job's record, identifier prefix, host slot and status once, so adding a deploy target is one entry and one executor (ADR 0151, ADR 0212).
_Avoid_: Deploy type, Deploy target (for the table entry)

**Factory Dashboard**:
The factory's primary browser interface for Builder Workspaces, Development Sandboxes, Filesystem Snapshots, the Scratchpad, Quota Refresher status, Providers, and Factory Settings (including the Deployment section). A Factory Host serves it from Vercel at the bare App Base Domain, where its pages call the host's authenticated **Host API origin** and send bulk bytes directly there; a Local Factory serves it on the operator's own machine. The Factory Host web fallback is retired.
_Avoid_: Sandbox Web Dashboard, Main Dashboard, Modal Sandbox Runner, runner dashboard

**Builder**:
The area of the Factory Dashboard for creating and opening Builder Workspaces, where the operator selects a running Development Sandbox with the required Sandbox Features or launches a new one.

**Providers**:
The **Factory Settings → Integrations** section for managing each Provider's Provider Accounts and their Sign-ins (Codex, Claude, Antigravity, and OpenCode), including the Sign-in Leases that hold them.
_Avoid_: Profiles page, provider accounts page

**Factory Settings**:
The area of the Factory Dashboard, shared by all operators, for the Orchestration Spec (which holds the Writing Model, Work on Issues Template, Issue Improvement Prompt, and Model Fallback defaults), Default Repository, host defaults (such as git identity, timezone, and the sandbox SSH public key), Connections, Devices, Providers, the Deployment section (the running Core Deployment Stack commits and the **Deploy Core Deployment Stack** button), Quota Refresher settings (the Ping Settings, Ping Interval, and No-ping Period), the Google Drive usage backup and restore, and the Settings Export and Credentials Transfer.
_Avoid_: Preferences, Config page

**Modal Sandbox CLI**:
The factory's command-line interface for provisioning and managing Development Sandboxes.

**Deployment Dashboard**:
The browser interface to the Deployment Backend for deploying the Core Factory Stack, Resources Dashboard, Factory Docs, and Staging Factory. It is hosted on Vercel at `deploy.<APPS_BASE_DOMAIN>` with no Factory Host web fallback (`modal-sandbox infra deployer` is retired and refused). Its **Deploy Core Factory Stack** button deploys only the Core Factory Stack and refuses in preflight when Deployment Backend or Deployment Dashboard inputs changed, comparing the verified Factory Backend's saved deployer Vercel release marker and naming the Factory Dashboard's **Deploy Core Deployment Stack** button and the CLI upgrade fallback.
_Avoid_: Dashboard Deployer, deployer dashboard, staging dashboard, self-deploy UI

**Factory Docs**:
The factory's public documentation site, built strictly with Zensical on the Factory Host and hosted on Vercel under the App Base Domain independently of the Factory Backend.
_Avoid_: Documentation Web App, Factory Documentation, Modal docs app

**Factory Backend Provenance**:
The identity of the factory source revision used to deploy the Factory Backend, including whether that source contained local modifications.
_Avoid_: Control Plane Provenance

**Live Dashboard Commit**:
The factory source revision the running Factory Dashboard reports it was deployed from, however it was deployed, and whether that source contained local modifications. It can differ from the commit a Deployment Backend job pinned.
_Avoid_: Deployed commit (unqualified), Dashboard version

**Live Resources Commit**:
The factory source revision the running Resources Dashboard reports it was deployed from, however it was deployed, and whether that source contained local modifications. It can differ from the commit a Deployment Backend job pinned.
_Avoid_: Resources deploy commit, resource-plane version

**Live Docs Commit**:
The factory source revision the running Factory Docs site reports it was built from in its `deploy-info.json`. It can differ from the commit a Deployment Backend job pinned.
_Avoid_: Docs version, published commit

**Latest Main Commit**:
The newest commit on the `main` branch of the factory source repository that a deployment would pin, as last retrieved from GitHub. It changes only when the operator refreshes it, so it can be behind the actual `main`.
_Avoid_: Head commit, Latest release

**Commits Behind Main**:
The number of commits in the Latest Main Commit's history that one Deploy Kind's live commit lacks, as of the last time the operator refreshed it. It is reported per Deploy Kind alongside any commits that live commit has that `main` lacks.
_Avoid_: Version drift, Pull requests behind

**Commit Comparison**:
The saved result of an operator-requested GitHub lookup, covering each Deploy Kind's live commit details, the Latest Main Commit, and Commits Behind Main, with the time of its last successful lookup. It is never refreshed automatically, so it can describe a live commit that is no longer running.
_Avoid_: Commit cache, Version check

**Waiting Checkpoint**:
The durable provider-wait record shared by Deployment Backend jobs and Core Deployment Stack runs: a `waiting` status plus pinned commit, stack/kind, plan, GitHub workflow or Vercel deployment IDs and states, timestamps, error, and verification/recovery flags. A waiting job or run releases its claim, target lock, and Factory Reservation, is excluded from restart-interruption recovery, guards only same-kind submissions until explicit Refresh, Retry, or supersede, and makes no automatic provider calls. Only **Refresh build status** (deployment worker GitHub access) or **Refresh deployment status** (verified Factory Backend host API for dashboards, docs worker shared Vercel connection for Factory Docs) queries the requested scope once and resumes verification.
_Avoid_: Provider wait state, polling checkpoint, deploy lock

**Factory Host**:
The persistent VPS hosting the Resource Plane, Host Ingress Proxy, Live Factory, Staging Factory, Deployment Backend, and Hosted Apps; the Deployment Dashboard is hosted on Vercel and reaches Deployment Backend through the host API origin.
_Avoid_: resources VPS server, db-host, Resource Plane VPS

**Live Factory**:
The Factory Backend and host-wide background work that serve the host API/CLI routes on the Factory Host while the Vercel-hosted Factory Dashboard calls the host API. It owns host-wide background work (Quota Refresher, Google Drive backup, T3 Connect, the Factory Host T3 server) and the Deployment Backend it drives, with no host dashboard web fallback.
_Avoid_: production factory, main factory, primary instance

**Staging Factory**:
An isolated copy of the Factory Dashboard, Factory Backend, and workers at `staging.<APPS_BASE_DOMAIN>` on the same Factory Host, with its own `factory.db`, state directories, Docker labels, and Caddy route. It exists to test a candidate change against the real host environment without touching the Live Factory. It deploys from the CLI (`modal-sandbox infra dashboard --staging`) or the Deployment Dashboard's Deploy Staging Factory card, which deploys the latest `main` commit through the Deployment Backend (ADR 0212). A Staging Factory is not a Factory Project's **Staging Environment**.
_Avoid_: staging dashboard, preview factory, staging environment (for this host-level stack)

**Local Factory**:
The Factory Dashboard and Factory Backend running on an operator's own machine, with saved settings and credentials kept in that operator's data directory. It launches Development Sandboxes on Modal like a Factory Host does, but hosts no Resources Dashboard, Deployment Dashboard, Deployment Backend, or Hosted Apps. The **installed** Local Factory comes from the Factory Installer and runs the Factory Host images under Docker; the **contributor** Local Factory is the `pnpm run dev` checkout of ADR 0131.
_Avoid_: Dev server, local host, local mode

**Factory Installer**:
The one-command installer and `software-factory` launcher that installs, starts, upgrades, and removes an installed Local Factory on a Linux x64 computer. It owns the Compose stack, the generated login, the optional callback tunnel, and the optional login autostart; it is not the contributor setup and does not deploy a Factory Host.
_Avoid_: Setup wizard, bootstrap script, local CLI

**Factory Reservation**:
A time-limited, token-protected claim on one part of the Factory Host: the Live Factory, the Staging Factory, or the whole Factory Host. An agent or operator holds it while it deploys, verifies, restores, or changes that part. Live and Staging reservations coexist; a Factory Host reservation conflicts with both. A reservation whose heartbeat has lapsed is **stale**: it still blocks other work until its previous work is confirmed stopped and it is taken over.
_Avoid_: Lock (unqualified), Factory lock, Session lease, Deployment lock (for this coordination; a deployment lock serializes one target's remote commands)

**Setup Checklist**:
The list at the top of the Builder and on the first-run Setup page showing which Connections and settings are still missing and which Factory Dashboard features each one blocks. It never prevents the dashboard itself from loading.

**Factory State Store**:
The Factory Host's `factory.db`, owned through `FactoryStateStore` and `FactoryDatabase`, holding Factory Apps and Launch Requests, Automation Tasks and Runs, Issue Verification Sessions, Sign-ins and their Sign-in Leases, the runtime check queue, Decisions, the Project Store, and the Factory Config Store. A Local Factory keeps its own copy in its data directory.
_Avoid_: Factory store (unqualified), state volume

**Decision**:
A durable operator approval or refusal of one named action, stored as one row in the Factory State Store with its exact text, SHA-256 digest, who may answer, evidence, leak-check result, state, and answer. The CLI reads an approved Decision and refuses changed text; a Decision never holds a credential value.
_Avoid_: Approval record, confirmation, ADR (an architectural decision, not an operator Decision)

**Decisions inbox**:
The Factory Dashboard area at `/decisions` for reviewing and answering Decisions, showing their exact text and digest. It is not the `needs_decision` state of an Automation Run and not the ADR log.
_Avoid_: Approvals page, Decision log

### Applications and workspaces

**App Template**:
The factory's canonical starter blueprint for new web applications with optional mobile support. It is built from separately versioned Factory Features that a project can adopt individually.

**App Template Release**:
An immutable, explicitly versioned edition of the App Template, identified independently of a generated application's version.

**Factory-Owned Code**:
The code that provides a Factory Feature, identical in every Factory Project that has adopted the same Feature Version. It is changed only through the App Template and reaches projects by upgrade; a project never edits it. The project owns only its own logic.

**Feature Version**:
The `major.minor.patch` identifying which contract of a Factory Feature a Factory Project has integrated. It changes only when that feature's code or contract changes, so it is independent of the App Template Release. Application-specific changes may coexist with it.
_Avoid_: Applied Template Baseline (a single version for the whole App Template)

**App Scaffolder**:
The factory tool for creating an application workspace from the App Template.
_Avoid_: Create-base-app, bootstrap script

**Target Repository**:
The source repository selected for sandbox work.

**Default Repository**:
The repository preselected in the Launch Sandbox form, the Builder, and new Issue Drafts until the operator chooses another. It is a convenience preselection, not itself a Target Repository.
_Avoid_: Default Target Repository, Home repository

**Factory Project**:
A repository registered through Project Adoption, or created by the App Scaffolder. Registration brings its factory records and environments into the Project Store and makes it independent of any Builder Workspace or Resource Plane Project. The repository itself carries no factory marker or declaration file; what the factory knows about it lives in the Project Store.
_Avoid_: Unqualified project

**Project Store**:
The Factory Host's private record of each Factory Project's registration, Project Feature Manifest, Comparison Reports, Pending Decisions, and project environments, kept in `factory.db`. Encrypted environment files stay age ciphertext there; `env.map` stays a plaintext manifest.
_Avoid_: Project cache, project database, config store

**Project Adoption Workflow**:
The seven steps the Projects page and the guided `adopt-project` skill follow to adopt a Factory Project: Connect, Detect, Compare, Confirm, Provision, Integrate, and Verify.
_Avoid_: Onboarding flow, wizard

**Guided Project Adoption**:
The `adopt-project` skill's in-sandbox mode that asks the operator for the repository, features, and sign-up choice and executes the same Project API actions as the Projects page. Integration-only mode is its dashboard-launched counterpart.
_Avoid_: Skill mode, CLI mode, manual connect

**Project Adoption**:
Registering a selected existing repository as a Factory Project and integrating its Factory Features through the seven-step Project Adoption Workflow. Existing repositories remain outside the factory until individually adopted; a repository the App Scaffolder creates enters it already registered.
_Avoid_: Onboarding, Project Connection, connecting (which is only the first step)

**Factory Feature**:
A capability supplied by Software Factory whose required code and configuration have been integrated and verified in a Factory Project, such as the web application, authentication, a database, or object storage. Each has its own Feature Version, and a Factory Project records only the ones it has adopted. Its implementation is independent of temporary changes in live resource availability.

**Project Feature Manifest**:
The inventory of Factory Features implemented in a Factory Project. It records implemented capabilities rather than desired changes or application-specific product features.

**Inventory Retry Receipt**:
A retained record of a pending Project Feature Manifest update after successful implementation. It supports completing the inventory update without repeating the implementation or provisioning.

**Implementation Comparison**:
The step of Project Adoption, before the operator confirms which Factory Features to adopt, that checks a Factory Project's own implementation of each area the factory owns against the factory's and records, for each, whether the two are the same, one is better, or they differ equally, and why. It shows what adoption would replace at a loss and what the factory could absorb. It produces a Comparison Report.
_Avoid_: Feature Comparison

**Comparison Report**:
The private record of one Implementation Comparison: for each area of what the factory owns that has a counterpart in the project, whether the two are the same, one is better, or they differ equally, and why. It is kept in the Project Store and never published.

**Project Absorption**:
The factory adapting something it owns to a better practice (an idea, architecture or convention) found in a connected Factory Project. The practice flows from the project to the factory, is re-implemented in the factory's own code and words, never copied from the project, and then reaches every Factory Project by upgrade.
_Avoid_: Absorption, Learning, merge, port, import, absorbing a project, importing project code

**Project Absorption Proposal**:
The anonymized, operator-approved public statement proposing one Project Absorption, written only in the factory's own terms with no project name and no project code.

**Builder Workspace**:
A development workspace registered with the Builder, either created there or attached from an existing top-level T3 conversation, hosted in a Development Sandbox that the operator selects or launches for it; existing UI and API terminology calls this a Factory App. Its identity is separate from its Target Repository and any Hosted App, and its tracking ends when its sandbox terminates. Removing it settles its conversation and leaves the Target Repository, its worktree, and every other conversation in the sandbox untouched.
_Avoid_: Factory App (except existing UI/API names), Builder project, prompt project

**Scratch Workspace**:
A Builder Workspace created without a Target Repository, from the Next.js starter. It starts without a database and is not a Factory Project until it adopts a Target Repository.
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
A Factory Project's Hosted App on the Factory Host together with the Resource Plane resources it uses. It is the project's hosted environment when the project does not use Vercel Hosting. A project uses either a Staging Environment or Vercel Hosting.
_Avoid_: production environment

**Host API origin**:
The authenticated `https://api.<APPS_BASE_DOMAIN>` origin that a Vercel-hosted dashboard uses for bounded host calls and direct transfers. It serves the Factory Backend under `/api`, and the independent Deployment Backend under `/deployment-api`. The Dashboard Basic-auth password stays in the BFF; browser bulk traffic uses a short-lived **Direct-transfer grant**.
_Avoid_: public backend, Vercel API, dashboard proxy

**Direct-transfer grant**:
A short-lived HMAC token bound to one method and one allowlisted bulk route (backup download/upload, test artifact, OpenShell or sandbox launch stream). It is minted by `POST /api/host-grants` through the authenticated BFF and accepted only on the Factory Host API origin. It is not a general browser session.
_Avoid_: API key, host credential, signed URL (when a header is used)

**Provider snapshot**:
A durable Factory SQLite record of one exact GitHub or Vercel dataset scope, holding the last successful payload and refresh time plus the latest attempt error. Reads never contact the provider; only an explicit Refresh replaces the payload, and a failure keeps the previous one.
_Avoid_: cache entry, live data

**Vercel Hosting**:
A Factory Project's web app deployed to Vercel on request, instead of to a Staging Environment on the Factory Host. The Factory Dashboard shows its Vercel URL, deployment status, and deployed commit; commits, pull requests, and merges start no Vercel build. It is not the Staging Factory, the Live Factory, or the Factory Dashboard's own URL.
_Avoid_: production environment, Factory Host production, Vercel deploy

**Local Environment**:
Where a Factory Project runs against locally run database and object-storage services on the operator's machine or a VM Sandbox, rather than against the Resource Plane.
_Avoid_: Local Factory (the Factory Dashboard and Factory Backend on an operator's machine)

**Staging Credentials**:
The connection details for a Factory Project's Resource Plane resources, consumed only by its Staging Environment. They are not delivered to Development Sandboxes unless an operator explicitly pulls them, and a Local Environment never uses them.

**Staging Key**:
The age key that encrypts and decrypts a Factory Project's `staging.env`. Only the Factory Host and sandboxes launched for the factory's own repository hold it; every other sandbox holds just the age key for `default.env`, so it cannot read Staging Credentials even from the Project Store (ADR 0154).

**Resource Provisioning**:
Creating the Resource Plane resources a Factory Project needs and recording their Staging Credentials, the only way those credentials are recorded. It happens only for resources the operator has approved.
_Avoid_: unqualified provisioning, creating a database or bucket by hand and copying its credentials into an environment file

**Portable Core**:
The files a Factory Project carries so that anyone can build, test and run it without Software Factory: its build and run files in standard formats and conventional names under a Factory-owned header, its documented environment variables, and its lockfile.
_Avoid_: Payload (how the files are delivered, not what they are for)

**Host Overlay**:
The compose file that `deploy-app` adds at deploy time for what only the Factory Host needs, such as its network, the Resource Plane certificate mount and routing. It is never committed to a Factory Project.

**Clean-Room Run**:
A check that runs a Factory Project from a fresh checkout, with no factory credential and a throwaway database, using only its Portable Core. A project that fails it is not recorded as verified. Frozen since 2026-12-09 (the amendment to ADR 0144): `projects verify` does not run it and reports the step as skipped.

**Launch Request**:
A tracked provisioning attempt to create or relaunch a Builder Workspace. Reconnecting to an already running Builder Workspace does not create a Launch Request.

### Automations

**Automation Task**:
A reusable set of instructions for coding-agent work on a selected Target Repository, created and managed through the Factory Dashboard or registered from a Development Sandbox. Its lifetime is independent of the environment used to create it. The dashboard calls this a **Saved task**; Issue implementation is not a Saved task.
_Avoid_: Issue task, repository settings task

**Automation Run**:
One execution of an Automation Task, with its own progress and outcome. A run may use successive Provider and model selections when a selection exhausts its quota.

**Automation Execution Location**:
The environment where an Automation Run's repository preparation, agent work, and required checks execute: the Factory Host or a specific running Modal Development Sandbox selected by the operator and revalidated at dispatch. The Factory Backend keeps schedules, authorization, durable state, progress, history, and publication authority, and each work item gets a separate checkout and T3 conversation; Factory Host Sign-ins are never copied into a project sandbox. The accepted eligibility, credential, cleanup, and recovery rules are recorded in [ADR 0224](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0224-automation-execution-location-and-committed-artifact-bundles.md).

**Automation Run Artifact Bundle**:
The committed-changes-only git bundle of commits reachable from `HEAD` relative to the recorded base, with safe metadata (base, head, size, SHA-256, run identity, publication identity), transferred to the host-side `.data/automations/runs/<id>/artifacts/` directory and validated before host publication or explicit Restart. Untracked files and explicit credential paths are never published; the agent is instructed to commit its work.

**Automation Run Recovery**:
The durable Resume and explicit Restart behavior for an Automation Run or Issue Verification Session. Records persist `checkout_survived`, `conversation_survived`, host artifact references, and any `abandoned_at` marker. Resume verifies execution-location identity/profile, checkout/worktree presence, and T3 thread before claiming continuation; if verification fails, it leaves the run `interrupted` with reasons and persists the flags without queueing a successor. Restart rebuilds the checkout from the preserved host bundle or recorded base, preserving publication identity, branch markers, PR/comment receipts, and idempotent publication. For an Issue Verification Session, Restart keeps the same session identity, baseline, and round history when the host baseline can be rebuilt; otherwise it creates an honest new session recording `previous_session_id` and lost history. Normal cleanup stops or marks only automation-owned runtime resources and keeps host artifacts and operator work.

**Issues browser**:
The Factory Dashboard area at `/automations` for one Repository Catalog repository. Its **List** and **Dependencies** views render the same retained **Issues snapshot**; one explicit **Refresh Issues** action replaces that snapshot only after a complete GitHub read. Selecting an Issue opens its Issue Workspace; viewing or refreshing never starts work.
_Avoid_: Automation Inbox, Issue inbox

**Issues snapshot**:
The durable per-repository record of every open GitHub Issue in one repository, its labels, readiness, and native blocking relationships, with a timestamp of the last successful refresh. A failed refresh keeps the previous complete snapshot and its timestamp.
_Avoid_: Issue graph cache, Inbox page

**Issue Dependency Graph**:
The **Dependencies** view of the Issues browser. It shows all open GitHub Issues and their blocking relationships, regardless of readiness labels, from the same retained Issues snapshot as List; it informs work selection without authorizing execution.

**Repository Settings**:
The shared per-repository execution configuration for Issue work and Saved tasks: base branch, runtime requirements and checked image readiness, required checks, execution deadline, and saved Provider/model/Sign-in defaults. It is not a runnable or schedulable task. Saved tasks may override it, and every run records its effective configuration.
_Avoid_: Repository task, run settings task

**Issue Workspace**:
The internal Factory Dashboard page for one GitHub Issue at `/automations/issues/<number>?repo=<owner/name>`, showing its details, dependency context, Issue Verification Session, questions, reviewed actions, checks, and implementation progress. It is the one place to review or implement an Issue and reads live GitHub state independently of the retained Issues snapshot.
_Avoid_: Inbox Issue, GitHub Issue view

**Review issue**:
The user-facing name of the Issue Workspace analysis step, backed by an **Issue Verification Session**. Reviewing examines the Issue against code; it never implements, edits GitHub, or opens a pull request.
_Avoid_: Verify Issue, Verification run, Analysis run

**Issue Verification Session**:
The durable analysis of one recorded Issue Version against one recorded latest-main commit, with findings, evidence, question rounds, answers, operator questions, and reviewed proposals. It never implements, edits GitHub, or opens a pull request; implementation is a separate Automation Run started by explicit Implementation Authorization. Explicit Restart preserves its identity, baseline, and rounds when the recorded baseline can be rebuilt from host artifacts, otherwise it creates an honest new session naming the lost history. The internal name stays precise in history and technical documentation.
_Avoid_: Verification run, Analysis run (both imply an Automation Run)

**Verification Round**:
One set of agent questions and the operator's answers for that set within an Issue Verification Session. Rounds are append-only, and every pending question must be answered before the round can be submitted.
_Avoid_: Q&A turn, clarification message

**Issue Version**:
The title, body, labels, update time, and fingerprint that an Issue Verification Session recorded and reviewed. A different current fingerprint makes the session's Reviewed Proposal stale.
_Avoid_: Issue snapshot (unqualified), latest Issue

**Verification Baseline**:
The latest remote `main` commit recorded for one Issue Verification Session and fixed for that session. A reviewed action rechecks it and requires re-verification when main has moved.
_Avoid_: Task branch, default branch

**Reviewed Proposal**:
The findings plus the exact Close explanation or Update title/body payload that an operator reviews before an Issue action. It is not applied until explicitly confirmed, and a changed Issue Version or Verification Baseline makes it stale.
_Avoid_: Recommendation (the agent's `valid`, `close`, or `update` advice, not the reviewed payload)

**Implementation Authorization**:
The operator's explicit choice on an Issue Workspace to start one implementation Automation Run from a ready Issue Verification Session, with selected Orchestrator and Subagent Models chosen from supported model options and saved Sign-ins. The selections govern that run without changing the Orchestration Spec or Factory Settings defaults. It is the only issue implementation authorization; `ready-for-agent` is a List filter and review aid, not a second path. The open-Issue, blocker, runtime, claim, active-run, and open-PR guards still apply.
_Avoid_: `ready-for-agent` label, automatic implementation, unqualified approval

**Awaiting Input**:
The state of an Automation Run paused for an operator's answer, after which that run can continue.

### Testing

**Test Run**:
One execution of one suite of a Testing Component, such as the live Issues journey of Automations, which records a browser video, screenshots and a persistent report. A Test Run is never an Automation Run or an Issue Verification Session, and it is executed by the Testing Worker. It is live when the suite uses real GitHub and model services.
_Avoid_: E2E run, test job

**Testing Component**:
A factory component that the Testing section can test. Version 1 offers only Automations.

**Testing Worker**:
The process that claims one queued Test Run, starts its isolated Local Factory, and reports progress and artifacts back through the Factory Backend.

**Execution Preflight**:
The check a Test Run makes of its own prerequisites (tokens, sign-ins, Python environment, dependencies, ffmpeg, Chromium and the automation base image) before any live work, reporting every unmet prerequisite together.
_Avoid_: readiness (for a single run's start)

**Prepared Dashboard Build**:
A production build of the Factory Dashboard named by a fingerprint of its inputs and reused by each Test Run whose inputs match. It holds no run state; every run still gets a new data directory, database and ports.
_Avoid_: dashboard cache, dev server build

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

**OpenShell Sandbox**:
A Development Sandbox created by OpenShell's Docker driver on a Linux x86_64 Trusted Device. It starts from the same published environment image as a Modal sandbox, runs its `/sandbox` home as a non-root user, starts T3 Code there, and reports the parent Trusted Device in its Workstation Context. A launch, its complete redacted log, and cancellation use Tailscale SSH from the Factory Host, so they do not depend on the parent device's T3 server. ARM64, MicroVMs, snapshots, Docker-in-sandbox, XFCE, and React Native are outside its initial scope.
_Avoid_: Local sandbox, device sandbox

**Docker Cloud Sandbox**:
A Development Sandbox managed by Docker's Agentic Platform in Docker's cloud, with no Trusted Device. It pulls the same published environment image as a Modal or OpenShell sandbox by digest, starts T3 Code, and reports the Workstation Context kind `docker-sandbox`; launching, status, the redacted transcript, cancellation, and termination go through Docker's REST API from the Factory Host. It deletes itself 24 hours after launch, and that deadline is shown before launch and while running. Snapshots, the Builder, pause and resume, local Docker sandboxes, and cross-backend migration are outside its scope.

**Workstation Context**:
The identity an agent session receives describing where it runs: workstation kind, Sandbox Backend, isolation, parent Trusted Device where applicable, repository, Image Manifest revision and digest, capabilities, access, and explicit unknowns. It is written as `workstation.json` and `workstation.md`, exported as `WORKSTATION_*`, and compiled into managed agent instructions; a sandbox's access is separate from its parent device's access.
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
A retained capture of a Development Sandbox's root filesystem that can seed a new sandbox, including all workspaces in that filesystem. Running processes, separately stored Builder Workspace tracking records, and persistent volumes are outside its scope.
_Avoid_: Container backup, sandbox image

**Source Sandbox**:
The Development Sandbox from which a Filesystem Snapshot was captured. Its identity is distinct from any new Development Sandbox launched from that snapshot.

**Snapshot Registry**:
The catalog of Filesystem Snapshots and their associated sandbox metadata. Removing a catalog entry does not delete the retained image.

**T3 Code Persistent Storage Volume** (retired; superseded by the Factory Host `t3-usage/` store in ADR 0169):
Historical Modal Volume (`t3code-usage-v1`/`v2`) for T3 Code usage records. Replaced by Factory Host-backed HTTPS storage (`<state_root>/t3-usage/`) keeping the `records-1` usage-only layout so sandboxes across Modal profiles share combined history (ADR 0156, ADR 0169).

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
The service for coding-agent conversations, source workspaces, and browser or desktop access to those conversations. Every Development Sandbox and every Automation Run's execution environment runs one, always at the same T3 Code version (ADR 0152). The Factory Host's own T3 Code Server is a separate persistent service (ADR 0168).

**T3 Connect Account**:
The shared T3 sign-in associated with a Factory Host for making Development Sandboxes available to clients signed into the same account.

**T3 Connect Link**:
A Development Sandbox's registration with a T3 Connect Account, allowing clients of that account to discover and access its T3 Code Server.

**Codex Provider**:
The OpenAI coding agent available through T3 Code in a Development Sandbox or an Automation Run.

**Claude Provider**:
The Anthropic Claude Code coding-agent integration available through T3 Code in a Development Sandbox or an Automation Run.
_Avoid_: claudeAgent, Anthropic Provider

**Antigravity Provider**:
The Google Gemini coding-agent integration available through T3 Code in a Development Sandbox or an Automation Run.

**OpenCode Provider**:
The OpenCode coding-agent integration available through T3 Code in a Development Sandbox.

**Pairing URL**:
An access link authorizing a browser or desktop app to connect to a Development Sandbox's, a Trusted Device's, or the Factory Host's T3 Code Server. A Pairing URL is created only when the operator asks for one, and each is single-use with a 24-hour lifetime (ADR 0168, ADR 0205).

**Trusted Device**:
An operator-approved computer running its own T3 Code Server that has Factory-installed Factory Host SSH and GitHub access. It is added in **Factory Settings → Devices**, either by scanning the operator's tailnet and connecting a device (Factory mints the enrollment Pairing URL over Tailscale SSH) or by pasting a Pairing URL, receives only the access the operator confirms, and can be tested, refreshed, or cleaned up from the dashboard; once its Tailscale address is known, Factory manages it over Tailscale SSH. An installed device stores only its bound client credential and Factory Host SSH identity; it fetches short-lived GitHub tokens through the Factory Host without holding the App key or a broad GitHub token on disk (ADR 0219). An installed device also offers **T3Code**, which mints a separate single-use 24-hour Pairing URL for the operator's own T3 client from the saved session. A Linux x86_64 Trusted Device with Docker, the OpenShell CLI, Landlock, and Tailscale SSH can host OpenShell Sandboxes. It is not a Device Sign-in.
_Avoid_: Paired device, managed device, T3 device

**Tailscale Connection**:
The Factory Host's own Tailscale node state and its most recent netmap scan, shown in **Factory Settings → Devices**. The host joins through its own browser sign-in; Factory stores no auth key or Tailscale API client. A tailnet tag is optional but recommended, and an untagged host is warned that it inherits the operator's user identity (ADR 0205).

**Tailnet Scan**:
The Factory Host's view of its Tailscale netmap in **Factory Settings → Devices**, with each visible peer's owner, tags, address, last-seen time, direct or relayed path, and key expiry. A scoped tailnet policy intentionally limits the scan to devices the host may use; scanning or listing grants no access. Selected **Connect** and the operator's confirmation of the device's T3 user are the access decision, followed by the explicit install confirmation; a device may still be added manually with a Pairing URL (ADR 0205).

**Factory Host T3 Code Server**:
The persistent T3 Code Server on the Factory Host, used for host administration and reached at `t3.<APPS_BASE_DOMAIN>`. It is separate from Development Sandboxes and Automation Runs and shares its state directory with the Factory Backend (ADR 0168).

**Modal Profile**:
A named credential configuration used to select Modal access for factory operations. It is managed as a Connection.
_Avoid_: Unqualified profile, multi-profile configuration

**Provider Account**:
The card for one external identity under a Provider: a ChatGPT account, an Anthropic subscription, or a Google account. It is named by that identity once the identity is known, and by the operator until then. It holds Sign-ins: zero or more for an exclusive Provider, and exactly one for a shared Provider. Sign-ins on one card authenticate the same identity and share its quota, and one identity cannot appear on two cards of the same Provider.
_Avoid_: Unqualified account

**Provider Attachment**:
The binding of one Provider for one Development Sandbox to a Sign-in Lease: the working copy of a leased exclusive Sign-in, the environment of a leased Shared Sign-in, or manual sign-in. The sandbox receives the attachment, never the parent Trusted Device's credentials (ADR 0206, ADR 0214).
_Avoid_: Profile mount, credential copy

**Provider Plan**:
The secret-free per-sandbox list of Provider Attachments and the files T3 Code needs from them, built from the Provider Registry and applied by one shared interpreter before T3 starts (ADR 0206).
_Avoid_: Provider config blob, startup copy

**Provider Registry**:
The single table of Providers (Codex, Claude, Antigravity, and OpenCode) from which the backend and the Factory Dashboard derive each Provider's title, credential files, automation driver, sharing mode (exclusive or shared), and whether it has a quota (ADR 0149, ADR 0214).
_Avoid_: Provider list, Provider enum

**Sign-in**:
One saved credential for one Provider inside one Provider Account. Codex, Claude, Antigravity, and OpenCode each have Sign-ins, named by their Provider. A Sign-in is unsigned until its first login. It is ready when it holds a verified credential, sign-in required when its refresh credential was revoked, and unknown when a held lease awaits recovery.
_Avoid_: Unqualified profile, Codex Profile, Codex Credential Profile, Claude Profile, Claude Credential Profile, Antigravity Profile, OpenCode Profile, Factory Host Sign-in (replaced by Sign-in), Sign-in Pool (replaced by Sign-in Lease), Sandbox Claim (replaced by Sign-in Lease), Profile Pool, Profile group, profile allocator

**Exclusive Sign-in**:
A Sign-in whose credential rotates, so that one consumer at a time may hold it (Codex and Claude). Each exclusive Sign-in needs its own login; a copy of a credential is not another Sign-in. A refreshed credential is saved back before the Sign-in is leased again.

**Shared Sign-in**:
The single Sign-in of a shared Provider (Antigravity and OpenCode), which any number of consumers may hold at once. A shared card holds exactly one. An OpenCode Shared Sign-in is a saved API key rather than a browser login.

**Sign-in Lease**:
One consumer's bounded use of one Sign-in. The consumers are a Modal sandbox, an OpenShell sandbox, a Docker Cloud sandbox, an Automation Run, the Quota Refresher, and a short host-side token refresh. A lease ends when its consumer releases it. A lease whose end cannot be confirmed is held, and a held exclusive lease leaves its Sign-in an Unknown Sign-in.

**Automatic Sign-in Selection**:
The choice a consumer makes when it does not name a Sign-in: the first eligible Sign-in of the Provider, ordered by its card's primary rank and then by creation order. A Sign-in is eligible when it is ready, not removal pending, not held by a login attempt and, if exclusive, not leased. An operator's **Set primary** moves a card to the front of that order. Automatic is the default for every Provider of a launch; a launch may instead name Selected Accounts.

**Selected Accounts**:
The Provider Accounts that one launch names for one Provider, instead of Automatic. The launch leases one eligible Sign-in from each selected account, in account order, and gives each account its own T3 provider instance so that concurrent threads and delegates can use them together. If any selected account cannot be leased, the launch stops before its sandbox exists, releases what it took, and reports the account and the reason; the selections remain on the form.
_Avoid_: Multi-account launch, Sign-in list

**Primary Selected Account**:
The first of a launch's Selected Accounts in the Provider's account order. It takes the default T3 provider instance and the default CLI home of its Provider, and the Writing Model of that sandbox follows it. The Primary Selected Account is shown before launch and stays fixed for that sandbox.

**Unknown Sign-in**:
A Sign-in held because a lease could not be confirmed as saved or stopped, or because an exclusive lease outlived its time limit. It stays unavailable until an operator recovers it, which clears the held lease. The stored copy may then be older than the consumer's copy.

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
The single AI model, chosen in Factory Settings, that drafts text for source-control writing and text generation in newly launched Development Sandboxes and for Issue Drafts. It has no fallback model.
_Avoid_: Text Generation Model, Source Control Writer Model (these remain only as T3 Code setting names), Fallback Model

**Quota Refresher**:
The factory capability that checks provider quota windows on a schedule and, for each Provider whose Ping Setting is on, starts eligible unused windows with a Quota Ping. It takes a Sign-in Lease on an eligible Sign-in of each Provider Account it checks, and skips an account with none. The operator can also run it on demand.

**Model Fallback**:
The factory capability that continues an explicitly enrolled coding conversation on an operator-configured alternative after a confirmed provider quota limit. When its configured choices are exhausted, it waits for a known provider reset; without a reliable reset time, it remains paused.

**Fallback Enrollment**:
The operator's explicit selection of one top-level coding conversation for Model Fallback. It applies only to that conversation, independently of its sibling conversations and delegated child agents.

**Fallback Sequence**:
The ordered alternatives saved for a Fallback Enrollment, with a Provider, Sign-in, model, and supported thinking level for each choice. It is selected for the conversation's starting Provider and model and changes only when the operator explicitly applies an update.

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
The single operator-editable document, kept in Factory Settings, that declares the shared agent runtime configuration, model catalogs, prompts, Writing Model, and Model Fallback defaults. It never holds a credential, and it deliberately carries no factory-wide Subagent Model default.
_Avoid_: Agent config file, Orchestration config

**Subagent Model**:
The model an Automation Run selects for its direct T3 children, alongside its Orchestrator Model. It governs that run only; Development Sandboxes and runs without an explicit selection let T3 children inherit the caller's model. It is not a factory-wide default.
_Avoid_: Default subagent model, delegation default

**Built-in Default**:
The version-controlled starting content of the Orchestration Spec that ships with the factory. A section the operator has not saved follows it.
_Avoid_: Seed, Factory preset

**Customized Section**:
A section of the Orchestration Spec that the operator has saved and that therefore stays as saved, even when its Built-in Default changes. The Factory Dashboard flags it when the default has since changed, and the operator can reset it to the default.
_Avoid_: Overridden section, Forked section

**Shared Agent Skills**:
Factory-maintained agent skills available across workspaces in a fresh Development Sandbox. A sandbox resumed from a Filesystem Snapshot retains the skills captured in that snapshot.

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

**Bootstrap Configuration**:
The deployment-time configuration (the root `.env` file): the dashboard login, App Base Domain, the Factory Host's SSH access, and deployment tokens. It holds no credential the running Factory Backend uses, and a Local Factory needs none. The Factory Host connection saved in the Dashboard becomes authoritative after activation; `.env` remains the first-install and explicit-recovery input.
_Avoid_: Factory Environment Configuration, environment configuration

**Factory Registry**:
A plain typed table in code that states one kind of fact the factory needs exactly once (the Host Configuration keys, the Provider Registry, the Launch Options, the Deploy Kinds). Everything else that needs the fact derives from it or is checked against it (ADR 0148, principle 12 of `VISION.md`). The Orchestration Spec and the Image Manifest are recorded YAML exceptions (ADR 0155, ADR 0162).
_Avoid_: Config table, constants file, Snapshot Registry (a different thing)

**Generated Block**:
A region of a documentation page between `<!-- generated:name -->` and `<!-- /generated:name -->` markers whose content a Factory Registry produces. `python -m sandbox.docgen` rewrites it, `--check` and a test fail when it is stale, and a maintainer edits the registry, never the block.
_Avoid_: Auto-generated docs, template section

**Connection**:
One saved credential for an external service the factory uses, other than a Provider Sign-in or the T3 Connect Account: a Modal Profile, the GitHub Organization Connection, the Cloudflare tunnel token, the configuration-store decryption key, the Resource Plane admin token, the Docker Connection, or the Factory Host connection. Managed in Factory Settings and never shown again after saving.
_Avoid_: Unqualified credential, secret setting

**Factory Host Connection**:
The address, SSH user, port, private key, and confirmed public host keys the operator verifies under Settings → Connections → Factory Host. It is one write-only Host Configuration record (ADR 0185); it is delivered only to sandboxes launched for the software-factory repository, new deployment jobs receive it through their protected snapshot, and the Factory Backend uses it to stage pinned files and start the fixed Core Deployment Stack host-side upgrade script. `.env` remains the source for first installation and explicit recovery.
_Avoid_: Host SSH config, VPS connection

**Docker Connection**:
The one refreshable Docker OAuth session the Factory Host holds for Docker Cloud Sandboxes, established by **Sign in with Docker** in Factory Settings → Connections through Docker's device flow. The access and refresh tokens live in the hidden Host Configuration secret `docker_connection`; the Factory Host refreshes them on demand, and they are never delivered to a sandbox. A revoked or expired session is restored by signing in again (ADR 0210).
_Avoid_: Docker token, Docker profile

**Settings Export**:
A portable file of an operator's Factory Settings that another Factory Dashboard can import. It never contains a Connection or a Sign-in, so it is safe to share.
_Avoid_: Backup, config dump

**Credentials Transfer**:
A separate, passphrase-encrypted file that moves Connections and the Antigravity and OpenCode Sign-ins from one Factory Dashboard to another. Codex and Claude Sign-ins are not part of it, and the host-specific Factory Host connection is never transferred.
_Avoid_: Credentials export, secrets backup

**Central Config Store**:
The private GitHub `config` repository. It keeps the Host Ingress Proxy backup and the pre-migration archive. Raw Notes and the Pinned Host Key moved to the Factory Config Store (ADR 0211), and project environments live in the Project Store.
_Avoid_: Central secrets repo, env-store, caddy-store, project store

**Factory Config Store**:
The Factory Host's record of Raw Notes (`raw/`) and the Pinned Host Key (`factory-host/known_hosts`), kept in `factory.db` with the same path and compare-and-swap contract as the Project Store (ADR 0211). The Scratchpad and the CLI read these records from the Factory Host; nothing reads them from GitHub after the one-time import.
_Avoid_: Central Config Store (for these records), config repo, config store

**Pinned Host Key**:
The Factory Host's public SSH host key, confirmed once by the operator with `modal-sandbox host pin` or by activating the Factory Host connection in Settings, and kept in the Factory Config Store or that connection. Every SSH command to the Factory Host checks strictly against it; a changed key is refused and never refreshed automatically, except when the operator deliberately confirms a replacement in the Dashboard.
_Avoid_: trusted key, accepted host key, known host

**Environment Mapping Manifest**:
A repository-specific mapping from stored environment files to their destination paths in an application workspace.

**Repository Environment Cache**:
A local, decrypted copy of a Target Repository's environment files and their destination mappings, shared by its Git worktrees. It is separate from the encrypted source files in the Project Store.
_Avoid_: Repository Vault Cache

**In-Repo Secrets Directory**:
A repository-local directory for private credential files kept outside version control.

**GitHub Organization Connection**:
One GitHub App and organization per Factory, managed under **Factory Settings → Connections**. The App is created through GitHub's App Manifest flow or imported from existing credentials and verified against GitHub; its App ID, installation ID, and write-only private key are Host Configuration keys (`github_app_id`, `github_app_installation_id`, `github_app_private_key`), while organization metadata, permissions, repository selection/count, errors, and one-time flows live in `factory.db`. Runtime operations use short-lived installation tokens with Metadata read and Contents, Actions, Workflows, Issues, and Pull requests read/write; a Development Sandbox's exchanged installation token instead has the same repository-scoped write access with Metadata read, while repository workflows run only by manual dispatch (`workflow_dispatch`) with no automatic or scheduled trigger (ADR 0179). The legacy runtime `gh_token`/`gh_org_name` keys are retired and purged; once connected there is no PAT fallback. A suspended, under-permissioned, or removed installation reports a clear reconnect error; responses and logs never return the App key or tokens (ADR 0219).

**Modal Sandbox SSH Key**:
The dedicated client key pair for authenticating SSH access to Development Sandboxes. The operator sets its public half in Factory Settings.

### Application ingress

**App Base Domain**:
The shared DNS base for the Factory Dashboard (at the bare domain), Resources Dashboard, Deployment Dashboard, Factory Docs, and Hosted App hostnames.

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
The area of the Factory Dashboard for capturing Raw Notes, preparing Issue Drafts, and choosing published GitHub issues of one repository to work on through the Builder.

**Raw Note**:
A Scratchpad note saved verbatim without AI refinement, held in the Factory Config Store (ADR 0211).

**Issue Draft**:
An unpublished bug report or feature request prepared in the Scratchpad for user review before becoming a GitHub issue.

**Issue Improvement Prompt**:
The operator-editable instructions, kept in Factory Settings, that the Writing Model follows when **Improve** refines an Issue Draft. One prompt serves every repository and issue type. It governs the content and style of the improved issue, such as what to ask and what to omit; the structure of the model's reply is not part of it.
_Avoid_: Improve Prompt, Issue Template

**Work on Issues Template**:
The operator-editable instructions, kept in Factory Settings, that become a Builder prompt for working on the published GitHub issues chosen in the Scratchpad. The operator reviews and launches that prompt in the Builder like any other.
_Avoid_: Work on Issues skill, issue skill

**Repository Catalog**:
The factory's saved list of accessible GitHub repositories available for selection in the Builder, Launch Sandbox form, Scratchpad, and Factory Settings.
_Avoid_: Repository Catalog Cache

**Agent Feedback API**:
The Factory Backend route at `POST /api/agent-feedback/submissions` that an agent calls from a Development Sandbox with the `agent-feedback` credential action to file GitHub issues for problems or improvements it found. Each report becomes one GitHub issue on the factory repository; the API stores no reports and has no Inbox.
_Avoid_: Agent Feedback Inbox, Agent Feedback Report, Agent Feedback Receipt
