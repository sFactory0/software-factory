---
name: current-state
description: Show a Factory Project's deployed website as desktop and mobile screenshots, resolving the verified URL from `projects status` and stopping rather than guessing when it is unknown.
---

# Current State

**Instruction contract: 1.** Run `modal-sandbox projects status <repo> --json` before starting. If it reports incompatible instructions, use the refresh action it prints; if it reports a fact as unknown, do not guess it.

Use this skill when the operator asks to see what a Factory Project's website looks like now. It captures the deployed site in two read-only screenshots and shows them in the conversation. It does not start a Local Environment, deploy, sign in, or change the project. A capture reflects the last deployment, not uncommitted work.

When a gate below blocks the capture, stop and ask one question in the `detailed-questions` format. Use plain chat text, never the AskUserQuestion tool (the operator cannot read its dialog in the mobile app).

## 1. Resolve the project and the website

Accept a bare repository name in `GH_ORG_NAME` or `<owner>/<repo>`. Split an explicit owner into `--org <owner>` and pass the bare repository to every command. Also accept an optional absolute `http` or `https` URL and an optional page path. When a path is named, join it to the URL's origin; otherwise use the URL as given, or `/` for a URL from the status report.

Run:

```bash
modal-sandbox projects status "<repo>" --json
```

If the command fails, stop and report its error; do not substitute a guessed URL or another source.

- If the instructions section is blocked, stop and use its refresh action.
- Read the `recorded` section. Unless its facts say `"connected": true`, stop: the repository is not a Factory Project. Ask whether to run `adopt-project`; do not clone, screenshot, or claim it is registered.
- Read the `deployment` section. Do not infer a URL from a repository name or a Vercel project name.

Choose the URL in this order:

1. An explicit URL from the operator.
2. The deployment section's `facts.url` for a Factory Host Hosted App.
3. The deployment section's `facts.deployment.url` for a Vercel deployment.

If the section is `absent`, the project has no deployment. Stop and name the next step: `deploy-project`, or an explicit URL for a local preview that is already running. If the section is `unknown`, stop and quote its error; a Vercel link read from a Development Sandbox says the latest deployment is recorded on the Factory Host. Ask for the URL or point the operator to the Factory Dashboard. Never try a guessed `*.vercel.app` host.

Keep the source with the URL: `Hosted App` for a Factory Host deployment, `Vercel` for a Vercel deployment, or `operator-supplied` for a named URL. If the section is `degraded`, capture anyway and report its health failure; a screenshot is not a health claim.

## 2. Capture the current website

Use an isolated, signed-out browser context. Do not reuse the operator's tab, profile, cookies, or an existing signed-in session, and never enter credentials. If the only available tool cannot isolate the context, stop and say so instead of capturing the operator's session.

1. Create a fresh run directory outside every checkout and keep it private:

   ```bash
   run_dir="$HOME/.factory/current-state/<repo>/<UTC timestamp>"
   mkdir -p "$run_dir"
   chmod 700 "$run_dir"
   ```

   Use the bare repository name and a UTC timestamp such as `20261214T103000Z`. Report absolute paths.

2. Navigate to the selected URL and path. Wait for the document to load, then allow a short settle for fonts and client rendering. Do not click, fill forms, dismiss banners, or change the page.
3. Capture the desktop viewport at 1440x900 as `desktop.png`.
4. Capture the mobile viewport at 390x844 as `mobile.png`.
5. Capture the full page only when the operator asks. If the available tool cannot do it, report that instead of silently substituting a viewport capture.
6. If the site redirects to a sign-in page, capture that page and say the public view is gated. Never try to bypass it.

Use the session's browser tools, for example T3 preview (`preview_open`, `preview_resize`, `preview_snapshot(save=true)`). When the T3 browser cannot make the capture and Docker is available, run the Playwright image named in the Workstation Context. If a tool writes its own file, copy it into the run directory so the artifact paths stay stable:

```bash
cp "<returned path>" "$run_dir/desktop.png"
```

If one view fails, keep the other, report the exact error, and do not claim both succeeded. Close a preview tab you opened before replying.

## 3. Show the result

Report, in this order:

- the project and the URL captured, with its source;
- the capture time, using the UTC timestamp in the run directory;
- that the images show the last deployment, not uncommitted local changes;
- the deployment state and health from `projects status`, including any `unknown` or `degraded` reason;
- the desktop and mobile screenshots, embedded with absolute paths:

  ```markdown
  ![Desktop](/absolute/path/desktop.png)
  ![Mobile](/absolute/path/mobile.png)
  ```

- the run directory, so the operator can open the files;
- any redirect, failed view, or page that could not be captured.

Do not say "the current code" or "the current branch". Say "the deployed site at <URL>".

## Boundaries

- This skill is read-only. It does not deploy, start a server, pull or read Staging Credentials, sign in, or write inside a project checkout.
- The screenshots are transient conversation evidence, not Test Run artifacts. Do not create a Test Run, video, or persistent report.
- Do not commit, attach, or publish the images outside this conversation.
- A fact `projects status` reports as `unknown` stays unknown. Do not infer it from a URL, a project name, or a previous run.
- If the operator wants a local preview, they can run `run-app` or `run-project` and then invoke this skill with the local URL. This skill never starts one.

## Report a Problem

When a step fails where it should not, follow [`report-bug`](../report-bug/SKILL.md): name the failing command and error, say who owns the fix, never print a secret value, and never file an issue on your own. A normal stop, such as an unconnected project or an unreadable Vercel URL, is not a bug.
