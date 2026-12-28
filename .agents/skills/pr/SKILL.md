---
name: pr
description: "Use when writing or updating a pull request body, including for an existing PR. Done when the body has the template's Summary, Code logic flow (Before/After diagrams, or No logic-flow change with why), UI screenshots (Desktop and Mobile, or No UI change), Evidence, Missing evidence and Merge Danger sections under the PR evidence policy."
metadata:
  credits:
    skill: show-me
    author: Dex Horthy
    organisation: Humanlayer
    url: "https://github.com/humanlayer/skills/blob/main/plugins/show-me/skills/show-me/SKILL.md"
---

Write the body to a unique per-invocation scratch file created with `mktemp --suffix=.md` (for example `BODY_FILE=$(mktemp --suffix=.md)`), recording its path; never a fixed shared name such as `pr-body.md`. Use that invocation's unique file for both creating and updating the PR. Shell variables do not persist across separate shell commands, so write the file and submit it in one command or reuse the recorded path.

Use this template for writing the PR body:

```markdown
## Summary

<diagram, diff-sketch, or tree>

## Code logic flow

<short explanation of what changed>

### Before

<Before Mermaid flowchart of the affected code logic>

### After

<After Mermaid flowchart of the affected code logic>

<If logic is unchanged, replace the Before/After subsections with
"No logic-flow change" and explain why.>

## UI screenshots

<embed labeled Desktop and Mobile screenshots for each materially changed
screen/state, or state "No UI change">

## Evidence

- **Before:** <output/failing test run, when available>
  **After:** <output/passing test run>

## Missing evidence

<None, or identify missing desktop/mobile screenshots, Before/After diagrams,
or both, with reasons when known>

## Merge Danger

**Door:** <one-way or two-way>

<optional: description>

**Blast Radius:** <one-word description>

<optional: potential ramifications of merge>
```

## PR evidence policy

Apply this policy to every PR in this repository, including updates to an existing PR.

### Code logic flow

When code logic changes:

- Include separate **Before** and **After** Mermaid flowcharts in fenced `mermaid` blocks.
- Focus on the affected control flow, data flow, and decision points, with a short explanation of what changed.
- For new logic, show the previous behavior or absence of that flow in Before.
- Diagrams explain code logic; summary sketches and UI/component trees may supplement them.

When code logic is unchanged, including documentation-only or styling-only PRs, keep the Code logic flow section and state **No logic-flow change**, with an explanation of why.

### UI screenshots

For changes to user-visible appearance or behavior:

- Embed labeled **Desktop** and **Mobile** screenshots of the final implementation for every materially changed screen or state.
- This covers styling, copy, and interactions across every UI surface in the repository.
- Before screenshots are optional when they help explain the change.

When a PR has no UI changes, keep the UI screenshots section and state **No UI change**.

### Missing evidence

- Keep a Missing evidence section in every PR.
- Identify any missing desktop/mobile screenshots, Before/After diagrams, or both, naming the affected screens or states where applicable.
- Give the reason when known.
- If nothing is missing, state **None**.
- Missing screenshots or diagrams do not block PR readiness or merging; disclose the gap in the PR description.

## Sections

- Skip all preambles and keep prose brief.
- Use the user's domain language from `GLOSSARY.md`.

### Summary

Pick the smallest view that makes the key point clear.

- Show logic or an algorithm as pseudocode:

```text
on(save)
  if content is unchanged
    return cached result
  write new content
  return fresh result
```

- Show runtime control flow as a call tree:

```text
submitForm
  createSession
    persistPrompt
    launchAgent
  navigateToSession
```

- Show UI structure as a component tree, including state and module boundaries that matter:

```text
<SessionPage> (apps/example/src/routes/session.tsx)
  useSessionEvents()
  <SessionToolbar>
    <RunSkillButton> (packages/ui)
```

- Show file responsibility or a broad refactor as a shallow file tree:

```text
src/
├── commands/       # parses user actions
├── sessions/       # owns session state
└── transport/      # sends API requests
```

- Show component interaction, control flow, or data flow with Mermaid:

```mermaid
sequenceDiagram
    participant User
    participant UI
    participant Daemon
    User->>UI: choose command
    UI->>Daemon: send expanded prompt
    Daemon-->>UI: stream result
```

- Use `diff` when the point is what changes and the surrounding shape already exists. Match the diff shape to the topic.

For a component change:

```diff
 <SessionPage>
   useSessionEvents()
   <SessionToolbar>
+    <RunSkillButton />
   <SessionTimeline>
+    <SkillResultCard />
```

For a file-layout change:

```diff
 src/
 ├── commands/
+│   └── show-me.ts       # expands the slash command
 ├── sessions/
-└── transport.ts
+└── transport/
+    ├── client.ts
+    └── stream.ts
```

For a call-tree or call-stack change:

```diff
 submitForm
   createSession
     persistPrompt
+    expandSkillMention
     launchAgent
-  navigateToSession
+  navigateToSession
+    subscribeToEvents
```

For a state or control-flow change:

```diff
 on(save)
-  write content
+  if content is unchanged
+    return cached result
+  write new content
+  invalidate cache
```

- Show the whole block when most of it is new, when omitted context would hide ownership or order, or when the user needs a copyable target shape:

```ts
function expandSkill(command: string): string {
  const skillName = command.slice(1);
  return `use the ${skillName} skill`;
}
```

#### Guidance

- Place each visual next to the short text it supports.
- Keep only the calls, files, props, states, and boundaries needed to answer the user's current question or the options to resolve the current discussion point.
- You may use one of these, you may use several, it is unlikely you will use all of them. Use your judgement and don't overwhelm the user.

### Evidence

- Show concrete execution evidence that the change works: exact test commands and results, or observed output.
- Include before/after results when available.
- Record UI screenshots and logic diagrams in their dedicated sections according to the PR evidence policy above.

### Merge Danger

**Door:** describe whether it's a one-way or two-way door.

- You can walk back through two-way doors, but not one-way doors.
- A PR that is cheap to roll back is lower risk.
- Changes that involve destructive actions or hard-to-reverse decisions are one-way doors.

**Blast radius:** the potential impact or scope of the changes introduced by this PR.

- Consider all possibilities.
- Examples are layout shift, breakages for consumers, mobile responsiveness, etc.
