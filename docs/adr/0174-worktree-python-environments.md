# Each T3 Worktree Gets Its Own Python Environment

**Status**: Accepted; implemented on 2026-12-08 (amends decision 4 of [ADR 0165](0165-snapshot-workspace-target-persistence-and-venv-preservation.md); builds on [ADR 0006](0006-opt-in-modal-development-tooling-in-sandboxes.md), [ADR 0067](0067-git-worktree-environment-propagation-and-central-env-map.md), [ADR 0097](0097-shared-repo-worktrees-and-dashboard-defaults.md), and [ADR 0162](0162-the-sandbox-image-is-declared-in-one-manifest.md)); live image rebuild verification pending.

A Development Sandbox keeps one **Sandbox Virtualenv** at `$TARGET_DIR/.venv`, but T3 Code creates a linked Git worktree for every conversation under `/root/.t3/worktrees/`. Those worktrees had no Python environment of their own, so `python3`, `pytest`, and `modal-sandbox` in a conversation resolved to the main checkout's editable install (`-e .` from `requirements.txt`) instead of the branch being edited. We introduce a lazily created **Worktree Virtualenv** selected by command-name resolvers, and add `yq` and `shellcheck` to the Shared Base Image.

## Context

`requirements.txt` is a single line, `-e .[dev,docs]`, so the Sandbox Virtualenv holds an editable install that points at `$TARGET_DIR/sandboxes`. `startup.d/tooling/30-modal.sh` creates that virtualenv and writes its activation into `~/.bashrc`, `/etc/environment`, and `/etc/profile.d/python-venv.sh`. `t3 serve` starts after the tooling stage and inherits the resulting `PATH`, so every agent shell starts with `/root/software-factory/.venv/bin` first.

T3 Code creates conversation worktrees after the server starts. Agent commands run as non-login `bash -c` processes, which never read `/etc/profile.d`, and the server's `PATH` is fixed for its lifetime. On a live sandbox with nine worktrees, eight had no `.venv`; `import sandbox` from a worktree resolved to the main checkout, and one worktree had a hand-made 92 MiB virtualenv. Testing a branch therefore needed a hand-created environment, and a worktree that edited `requirements.txt` would mutate the shared one for every conversation.

Adding a virtualenv per worktree looked expensive but is not: `uv` hardlinks site-packages from its cache. Measured with a warm cache, `uv venv --seed` plus the repository's install took about five seconds and left only 3.8 MiB of unique files; the 270 MiB `du` figure is shared cache blocks. The cost is a few megabytes per idle worktree, not hundreds.

The shell environment was the harder half. Creating `.venv` alone changes nothing while the shared virtualenv stays first on `PATH`, so the design needs a selection mechanism as well as creation.

## Decisions

1. **A Worktree Virtualenv per linked worktree, created lazily.** On the first wrapped command inside a linked worktree, the resolver runs the shared `repo-bootstrap --include python` declaration in that worktree, which executes `uv venv --seed .venv` and installs `requirements.txt` there. The editable install then points at that worktree. Idle worktrees pay nothing, and a worktree created by any route (T3 conversation, Builder, manual `git worktree add`) is covered without a second integration.

2. **Command-name resolvers select the environment.** The image installs `shared/worktree_venv.py` as `/usr/local/bin/sf-worktree-venv` and links it from `/opt/sf-worktree-bin` as `python`, `python3`, `python3.12`, `pip`, `pip3`, `pytest`, and `modal-sandbox`. Each invocation runs the nearest `.venv/bin/<name>` above the working directory, stopping at the repository boundary. When no `.venv` exists it creates one for a linked worktree, and when creation is not allowed or fails it falls through to the next executable on `PATH`, which is the Sandbox Virtualenv.

3. **Creation is gated, locked, and non-fatal.** It runs only when `ENABLE_MODAL=1` and the worktree has `requirements.txt`, preserving [ADR 0006](0006-opt-in-modal-development-tooling-in-sandboxes.md). A per-worktree `flock` outside the repository serialises concurrent first commands; a failure warns on stderr and the wrapped command still runs from the shared environment. The resolver sends `repo-bootstrap` stdout, including package-manager child output, to stderr so a wrapped command's stdout carries only its own output.

4. **The resolver stays ahead of the Sandbox Virtualenv without breaking resume.** `startup.d/tooling/30-modal.sh` prepends `/opt/sf-worktree-bin` to the server's `PATH` and writes the same export after the activation line in `~/.bashrc` and in `/etc/profile.d/python-venv.sh`, so new shells prepend it last and it wins. The resolved venv also receives `VIRTUAL_ENV` and a prepended `bin` directory, so `uv pip install` inside a worktree targets that worktree. [ADR 0165](0165-snapshot-workspace-target-persistence-and-venv-preservation.md) decision 4 said activation points strictly at the validated `TARGET_DIR/.venv`; it now resolves the nearest environment first and keeps the Sandbox Virtualenv as the fallback.

5. **`yq` and `shellcheck` join the Shared Base Image.** The repository edits YAML (the image manifest, Compose files, workflows) and many shell scripts, while only `jq` and `shfmt` were installed. `yq` is a pinned GitHub-release download (`v4.54.3`) and `shellcheck` an apt package; together they add about 33 MiB. `actionlint` is deferred until workflow editing justifies it. The exclusion in `test_base_image.py` is reversed, and the generated `image-tools` block follows the manifest.

## Alternatives

- **Create the virtualenv eagerly in the `post-checkout` hook.** Rejected: every `git worktree add` pays the install whether the conversation runs Python or not, and a failing hook can disturb checkout.
- **Bootstrap only in the Dashboard Builder launch path.** Rejected: it misses conversations created in the T3 Code UI, which is how most worktrees are made, including the sandbox this decision came from.
- **Keep one virtualenv and make imports worktree-aware with `sitecustomize`.** Rejected: it fixes stale code resolution but not dependency isolation, which is the larger risk with several concurrent worktrees.
- **Document an explicit `./.venv/bin/python` convention.** Rejected: agents and operators forget it, and the failure is silent — the main checkout's code runs instead.
- **Put the resolvers in the Sandbox Virtualenv's `bin`.** Rejected: the wrapper would shadow the interpreter it needs to fall back to and recurse.

## Consequences

- A conversation runs the code and dependencies of its own worktree, and installing from one worktree no longer changes another's environment.
- With a warm uv cache, a Worktree Virtualenv costs a few megabytes and about five seconds. `uv cache clean` makes each virtualenv self-contained at its apparent size, and distinct pins per worktree pay their own delta.
- Filesystem Snapshots keep whatever worktrees and virtualenvs existed at capture time; the resolver is baked into the image and is not part of a repository checkout.
- The resolver does not wrap `uv`, `node`, or `pnpm`. `uv pip install` follows `VIRTUAL_ENV`, which the resolver sets; Node dependencies remain the repository's `pnpm install` concern.
- Sandboxes launched before the image rebuild have no `/opt/sf-worktree-bin`; `30-modal.sh` checks for the directory, so their behaviour is unchanged until relaunch.

## Verification

Unit tests in `sandboxes/tests/test_worktree_venv.py` cover nearest-virtualenv selection, repository boundaries, the `ENABLE_MODAL` and `requirements.txt` gates, one-time creation through `repo-bootstrap`, lock-protected reuse, failure fallback, `PATH` filtering, and activation. The image golden tests pin the new apt package, the `yq` download, the resolver links, the staged tool, and the generated documentation block. A live VM sandbox built from the rebuilt image still needs to confirm first-command creation in a real conversation worktree and the `yq`/`shellcheck` versions.
