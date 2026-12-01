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
The backend for deploying the Factory Backend, Factory Dashboard, Resources Dashboard, and Factory Docs, with deployment progress and outcomes retained independently of the services it deploys.

**Factory Dashboard**:
The factory's primary browser interface for Builder Workspaces, Development Sandboxes, Filesystem Snapshots, the Scratchpad, Quota Refresher status, Providers, and Factory Settings, hosted at the bare App Base Domain.
_Avoid_: Sandbox Web Dashboard, Main Dashboard, Modal Sandbox Runner, runner dashboard

**Builder**:
The area of the Factory Dashboard for creating and opening Builder Workspaces, where the operator selects a running Development Sandbox with the required Sandbox Features or launches a new one.

**Providers**:
The area of the Factory Dashboard for managing the saved Sign-ins of each Provider (Codex, Claude, Antigravity, and OpenCode) and, for Codex and Claude, their Sandbox Claims.

**Factory Settings**:
The area of the Factory Dashboard for the Writing Model, Default Repository, Work on Issues Template, Issue Improvement Prompt, and Quota Refresher settings (the Ping Settings, Ping Interval, and No-ping Period), shared by all operators.
_Avoid_: Preferences, Config page

**Modal Sandbox CLI**:
The factory's command-line interface for provisioning and managing Development Sandboxes.

**Deployment Dashboard**:
The browser interface to the Deployment Backend for updating the Factory Backend, Factory Dashboard, Resources Dashboard, and Factory Docs.
_Avoid_: Dashboard Deployer, deployer dashboard, staging dashboard, self-deploy UI

**Factory Docs**:
The factory's public documentation site, hosted on Cloudflare Pages under the App Base Domain independently of the Factory Backend.
_Avoid_: Documentation Web App, Factory Documentation, Modal docs app

**Factory Backend Provenance**:
The identity of the factory source revision used to deploy the Factory Backend, including whether that source contained local modifications.
_Avoid_: Control Plane Provenance

**Live Dashboard Commit**:
The factory source revision the running Factory Dashboard reports it was deployed from, however it was deployed, and whether that source contained local modifications. It can differ from the commit a Deployment Backend job pinned.
_Avoid_: Deployed commit (unqualified), Dashboard version

**Latest Main Commit**:
The newest commit on the `main` branch of the factory source repository that a deployment would pin, as last retrieved from GitHub. It changes only when the operator refreshes it, so it can be behind the actual `main`.
_Avoid_: Head commit, Latest release

**Commits Behind Main**:
The number of commits in the Latest Main Commit's history that the Live Dashboard Commit lacks, as of the last time the operator refreshed it. It is reported alongside any commits the Live Dashboard Commit has that `main` lacks.
_Avoid_: Version drift, Pull requests behind

**Commit Comparison**:
The saved result of an operator-requested GitHub lookup, covering the Live Dashboard Commit's details, the Latest Main Commit, and Commits Behind Main, with the time of its last successful lookup. It is never refreshed automatically, so it can describe a Live Dashboard Commit that is no longer running.
_Avoid_: Commit cache, Version check

**Factory Host**:
The persistent VPS hosting the Resource Plane, Host Ingress Proxy, Factory Dashboard, Factory Backend, Deployment Backend, Deployment Dashboard, and Hosted Apps.
_Avoid_: resources VPS server, db-host, Resource Plane VPS

### Applications and workspaces

**App Template**:
The factory's canonical starter blueprint for new web applications with optional mobile support.

**App Template Release**:
An immutable, explicitly versioned edition of the App Template, identified independently of a generated application's version.

**Applied Template Baseline**:
The latest App Template Release whose required changes have been fully integrated and verified in a Factory Project. Application-specific changes may coexist with this baseline.

**App Scaffolder**:
The factory tool for creating an application workspace from the App Template.
_Avoid_: Create-base-app, bootstrap script

**Target Repository**:
The source repository selected for sandbox work.

**Default Repository**:
The repository preselected in the Launch Sandbox form, the Builder, and new Issue Drafts until the operator chooses another. It is a convenience preselection, not itself a Target Repository.
_Avoid_: Default Target Repository, Home repository

**Factory Project**:
A repository explicitly registered as connected to Software Factory. Registration is distinct from availability in the Repository Catalog and independent of any Builder Workspace or Resource Plane Project.
_Avoid_: Unqualified project

**Project Connection**:
The explicit enrollment of a selected existing repository as a Factory Project. Existing repositories remain outside the factory until individually connected; successful creation of a new GitHub repository through the App Scaffolder also establishes membership.

**Factory Feature**:
A capability supplied by Software Factory whose required code and configuration have been integrated and verified in a Factory Project, such as the App Template or authentication integration. Its implementation is independent of temporary changes in live resource availability.

**Project Feature Manifest**:
The inventory of Factory Features implemented in a Factory Project. It records implemented capabilities rather than desired changes or application-specific product features.

**Inventory Retry Receipt**:
A retained record of a pending Project Feature Manifest update after successful implementation. It supports completing the inventory update without repeating the implementation or provisioning.

**Builder Workspace**:
A development workspace created through the Builder, with its own coding conversation, hosted in a Development Sandbox that the operator selects or launches for it; existing UI and API terminology calls this a Factory App. Its identity is separate from its Target Repository and any Hosted App, and its tracking ends when its sandbox terminates. Removing it settles its conversation and leaves the Target Repository, its worktree, and every other conversation in the sandbox untouched.
_Avoid_: Factory App (except existing UI/API names), Builder project, prompt project

**Resource Plane Project**:
A named grouping of application databases and object storage managed by the Resource Plane.
_Avoid_: Unqualified project

**T3 Project**:
A repository checkout or workspace registered with T3 Code to group coding conversations. Multiple Builder Workspaces for the same Target Repository can share one T3 Project.
_Avoid_: Unqualified project

**Hosted App**:
An application deployed to the Factory Host and exposed through the Host Ingress Proxy. Its deployment identity and lifetime are independent of Builder Workspaces and Development Sandboxes.

**Launch Request**:
A tracked provisioning attempt to create or relaunch a Builder Workspace. Reconnecting to an already running Builder Workspace does not create a Launch Request.

### Development sandboxes

**Development Sandbox**:
An isolated cloud execution environment for working on source code and running development tools. Several Builder Workspaces can share one, and then share its resources and lifetime.
_Avoid_: Prime Sandbox, Persistent container

**Standard Sandbox**:
A Development Sandbox with a lightweight container runtime for workloads that do not require a virtual machine.

**VM Sandbox**:
A Development Sandbox with a virtual machine runtime that supports Docker and workloads requiring virtual machine capabilities.

**Standalone Sandbox**:
A Development Sandbox launched without a selected Target Repository. It can use either runtime and can host Builder Workspaces.
_Avoid_: Empty sandbox, blank runner

**Sandbox Features**:
The runtime and tooling a Development Sandbox was launched with, recorded at launch alongside its Modal Profile and testing mode. The Builder offers a running Development Sandbox only when its Sandbox Features include everything the operator selected.
_Avoid_: Capabilities, Compatibility key

**XFCE Desktop Sandbox**:
A VM Sandbox with an XFCE graphical desktop available through noVNC Web Ingress.

**Shared Base Image**:
The factory-maintained starting filesystem shared by Standard Sandboxes and VM Sandboxes.

### Snapshots and persistence

**Filesystem Snapshot**:
A retained capture of a Development Sandbox's root filesystem that can seed a new sandbox, including all workspaces in that filesystem. Running processes, separately stored Builder Workspace tracking records, and persistent volumes are outside its scope.
_Avoid_: Container backup, sandbox image

**Source Sandbox**:
The Development Sandbox from which a Filesystem Snapshot was captured. Its identity is distinct from any new Development Sandbox launched from that snapshot.

**Snapshot Registry**:
The catalog of Filesystem Snapshots and their associated sandbox metadata. Removing a catalog entry does not delete the retained image.

**T3 Code Persistent Storage Volume**:
Persistent storage for T3 Code conversation history and usage records, retained independently of a Development Sandbox's lifetime.

### Agents, access, and sign-ins

**T3 Code Server**:
The sandbox service for coding-agent conversations, source workspaces, and browser or desktop access to those conversations.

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
An access link authorizing a browser or desktop app to connect to a sandbox's T3 Code Server.

**Modal Profile**:
A named credential configuration used to select Modal access for factory operations.
_Avoid_: Unqualified profile, multi-profile configuration

**Provider Account**:
The external identity (a ChatGPT account, an Anthropic subscription, or a Google account) that a Sign-in authenticates. Several Sign-ins can belong to one Provider Account and then share its quota.
_Avoid_: Unqualified account

**Sign-in**:
One saved credential for a Provider that sandboxes and factory operations can use, such as a Codex, Claude, Antigravity, or OpenCode Sign-in.
_Avoid_: Unqualified profile

**Codex Sign-in**:
One reusable ChatGPT sign-in session for the Codex Provider. Multiple Codex Sign-ins can belong to the same Provider Account, and each has a dedicated usage role. Sign-ins belonging to the same Provider Account share its quota.
_Avoid_: Codex Profile, Codex Credential Profile, Unqualified profile

**Codex Login Attempt**:
A bounded attempt to establish or replace one Codex Sign-in's saved ChatGPT login. It retains its identity when the operator leaves and returns to the Factory Dashboard.

**Claude Sign-in**:
One reusable Anthropic sign-in session for the Claude Provider. Multiple Claude Sign-ins can belong to the same Provider Account, and each has a dedicated usage role. Sign-ins belonging to the same Provider Account share its quota.
_Avoid_: Claude Profile, Claude Credential Profile, Unqualified profile

**Claude Login Attempt**:
A bounded attempt to establish or replace one Claude Sign-in's saved Anthropic login through in-dashboard OAuth code submission. It retains its identity when the operator leaves and returns to the Factory Dashboard.

**Sandbox Claim**:
The recorded association between a Codex Sign-in or Claude Sign-in and the Development Sandbox using it. While held, the Sign-in cannot be used for login or by another sandbox. It is released when the sandbox ends, or by an operator's refresh once the sandbox is verifiably gone. Login and Quota Refresher holds are separate, time-limited reservations, not Sandbox Claims.
_Avoid_: Sign-in owner, ownership

**Sign-in Pool**:
The Sign-ins A, B, and C of one Provider within one Modal Profile's environment, together with the holds placed on them: Sandbox Claims, and the time-limited Login Attempt and Quota Refresher reservations. A Sign-in has at most one such hold at a time. Antigravity and OpenCode Sign-ins are outside it.
_Avoid_: Profile Pool, Profile group, profile allocator

**Antigravity Sign-in**:
One named, reusable Google sign-in session for the Antigravity Provider, shared across the whole Factory Host and its concurrent Development Sandboxes.
_Avoid_: Antigravity Profile, Unqualified profile

**Antigravity Login Attempt**:
A bounded attempt to establish or replace one Antigravity Sign-in's saved Google login. It retains its identity when the operator leaves and returns to the Factory Dashboard.

**OpenCode Sign-in**:
The single saved OpenCode Go API key used by the OpenCode Provider. Unlike the other Sign-ins, it is a saved API key rather than a browser login. It is host-wide, shared by concurrent Development Sandboxes and the Quota Refresher on one allowance, and has no Sandbox Claim.
_Avoid_: OpenCode Profile, Unqualified profile

**Writing Model**:
The single AI model, chosen in Factory Settings, that drafts text for source-control writing and text generation in newly launched Development Sandboxes and for Issue Drafts. It has no fallback model.
_Avoid_: Text Generation Model, Source Control Writer Model (these remain only as T3 Code setting names), Fallback Model

**Quota Refresher**:
The factory capability that checks provider quota windows on a schedule and, for each Provider whose Ping Setting is on, starts eligible unused windows with a Quota Ping. The operator can also run it on demand.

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
Factory-maintained editor and agent settings supplied to Development Sandboxes.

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
The portion of a Modal Workspace's Monthly Free Credits consumed during that month.
_Avoid_: Billed cost, total sandbox cost

**Free Credits Remaining**:
The unused portion of a Modal Workspace's Monthly Free Credits, as of the last successful lookup.
_Avoid_: Remaining sandbox budget

**Starter Credit Estimate**:
An estimate of Free Credits Used and Free Credits Remaining that assumes a $30 monthly Starter allowance with no additional promotional credits. It treats the reported credit deduction as consumed allowance and is not a verified credit balance.
_Avoid_: Actual credit balance, verified remaining credits

### Configuration and secrets

**Factory Environment Configuration**:
The factory settings and credentials used to configure Factory Backend deployment and sandbox launches.

**Central Config Store**:
The factory's shared repository for encrypted repository environments, Host Ingress Proxy configuration, Raw Notes, and Project Feature Manifests.
_Avoid_: Central secrets repo, env-store, caddy-store

**Environment Mapping Manifest**:
A repository-specific mapping from stored environment files to their destination paths in an application workspace.

**Repository Environment Cache**:
A local, decrypted copy of a Target Repository's environment files and their destination mappings, shared by its Git worktrees. It is separate from the encrypted source files in the Central Config Store.
_Avoid_: Repository Vault Cache

**In-Repo Secrets Directory**:
A repository-local directory for private credential files kept outside version control.

**Centralized Organization Credentials**:
The GitHub access credentials and organization selection used by factory operations.

**Modal Sandbox SSH Key**:
The dedicated client key pair for authenticating SSH access to Development Sandboxes.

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
A Scratchpad note saved verbatim without AI refinement.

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

**Scratchpad Catalog**:
The factory's saved index of Raw Notes available for browsing in the Scratchpad.
_Avoid_: Scratchpad Catalog Cache
