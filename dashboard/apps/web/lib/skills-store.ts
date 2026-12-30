import type { SkillsCommitChange, SkillsView } from "@dashboard/types";
import { SkillsApiError, skillsApi, type SkillsApi } from "@/lib/skills-api";

const SKILLS_PREFIX = "skills/";
const SKILL_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;

export type VisibleSkillFile = {
  path: string;
  name: string;
  content: string;
  binary: boolean;
  size: number;
  modified: boolean;
  isNew: boolean;
};

export type VisibleSkill = {
  name: string;
  isNew: boolean;
  files: VisibleSkillFile[];
  deleted: boolean;
  hasChanges: boolean;
};

export type SkillsState = {
  snapshot: SkillsView | null;
  loading: boolean;
  committing: boolean;
  error: string | null;
  conflict: string | null;
  validationErrors: string[];
  committedNotice: string | null;
  selectedSkill: string | null;
  selectedPath: string | null;
  drafts: Record<string, string>;
  deleted: string[];
  localSkills: string[];
  commitMessage: string;
};

const INITIAL: SkillsState = {
  snapshot: null,
  loading: false,
  committing: false,
  error: null,
  conflict: null,
  validationErrors: [],
  committedNotice: null,
  selectedSkill: null,
  selectedPath: null,
  drafts: {},
  deleted: [],
  localSkills: [],
  commitMessage: "",
};

export function defaultSkillMessage(name: string, isNew = false): string {
  return `${isNew ? "Add" : "Update"} ${name} skill`;
}

function newSkillTemplate(name: string): string {
  return [
    "---",
    `name: ${name}`,
    `description: Describe what ${name} does.`,
    "---",
    "",
    `# ${name}`,
    "",
    "Describe the workflow, rules, and completion conditions for this skill.",
    "",
  ].join("\n");
}

function skillPrefix(name: string): string {
  return `${SKILLS_PREFIX}${name}/`;
}

function messageOf(cause: unknown, fallback: string): string {
  return cause instanceof Error && cause.message ? cause.message : fallback;
}

function validNewFilePath(relative: string): boolean {
  if (!relative || relative.startsWith("/") || relative.includes("\\") || relative.includes("\0")) {
    return false;
  }
  return relative.split("/").every((part) => part !== "" && part !== "." && part !== "..");
}

export function visibleSkills(state: SkillsState): VisibleSkill[] {
  const snapshot = state.snapshot;
  if (!snapshot) return [];
  const deleted = new Set(state.deleted);
  const skills: VisibleSkill[] = [];
  const present = new Set<string>();
  const draftPaths = Object.keys(state.drafts).sort();
  for (const serverSkill of snapshot.skills) {
    present.add(serverSkill.name);
    const serverPaths = new Set(serverSkill.files.map((file) => file.path));
    const files: VisibleSkillFile[] = [];
    for (const file of serverSkill.files) {
      if (deleted.has(file.path)) continue;
      const draft = state.drafts[file.path];
      const content = draft !== undefined ? draft : file.content ?? "";
      files.push({
        path: file.path,
        name: file.name,
        content,
        binary: file.binary,
        size: file.size,
        modified: draft !== undefined && draft !== file.content,
        isNew: false,
      });
    }
    for (const path of draftPaths) {
      if (!path.startsWith(skillPrefix(serverSkill.name)) || serverPaths.has(path)) continue;
      const relative = path.slice(skillPrefix(serverSkill.name).length);
      files.push({
        path,
        name: relative,
        content: state.drafts[path],
        binary: false,
        size: new TextEncoder().encode(state.drafts[path]).length,
        modified: true,
        isNew: true,
      });
    }
    files.sort((a, b) => a.path.localeCompare(b.path));
    const hasChanges = files.some((file) => file.modified || file.isNew)
      || serverSkill.files.some((file) => deleted.has(file.path));
    const allDeleted = serverSkill.files.length > 0
      && serverSkill.files.every((file) => deleted.has(file.path));
    skills.push({ name: serverSkill.name, isNew: false, files, deleted: allDeleted, hasChanges });
  }
  for (const name of state.localSkills) {
    if (present.has(name)) continue;
    const files = draftPaths
      .filter((path) => path.startsWith(skillPrefix(name)))
      .map((path) => ({
        path,
        name: path.slice(skillPrefix(name).length),
        content: state.drafts[path],
        binary: false,
        size: new TextEncoder().encode(state.drafts[path]).length,
        modified: true,
        isNew: true,
      }));
    if (files.length === 0) continue;
    skills.push({ name, isNew: true, files, deleted: false, hasChanges: true });
  }
  return skills.sort((a, b) => a.name.localeCompare(b.name));
}

function firstFile(skills: VisibleSkill[], name: string | null): string | null {
  if (!name) return null;
  const skill = skills.find((item) => item.name === name);
  if (!skill) return null;
  const preferred = skill.files.find((file) => file.name === "SKILL.md");
  return (preferred ?? skill.files[0])?.path ?? null;
}

function changesForSkill(state: SkillsState, skill: VisibleSkill): SkillsCommitChange[] {
  const snapshot = state.snapshot;
  if (!snapshot) return [];
  const server = snapshot.skills.find((item) => item.name === skill.name);
  const deleted = new Set(state.deleted);
  const changes: SkillsCommitChange[] = [];
  const serverPaths = new Set<string>();
  for (const file of server?.files ?? []) {
    serverPaths.add(file.path);
    if (deleted.has(file.path)) {
      changes.push({ path: file.path, content: null, deleted: true });
      continue;
    }
    const draft = state.drafts[file.path];
    if (draft !== undefined && draft !== file.content) {
      changes.push({ path: file.path, content: draft, deleted: false });
    }
  }
  for (const path of Object.keys(state.drafts).sort()) {
    if (!path.startsWith(skillPrefix(skill.name)) || serverPaths.has(path)) continue;
    if (deleted.has(path)) continue;
    changes.push({ path, content: state.drafts[path], deleted: false });
  }
  return changes;
}

export function createSkillsStore(api: SkillsApi = skillsApi) {
  let state: SkillsState = INITIAL;
  const listeners = new Set<() => void>();
  let loadSequence = 0;

  function publish(patch: Partial<SkillsState>): void {
    state = { ...state, ...patch };
    listeners.forEach((listener) => listener());
  }

  async function load(): Promise<void> {
    const sequence = ++loadSequence;
    publish({ loading: true, error: null });
    try {
      const snapshot = await api.load();
      if (sequence !== loadSequence) return;
      const current = snapshot.skills.some((skill) => skill.name === state.selectedSkill)
        ? state.selectedSkill
        : snapshot.skills[0]?.name ?? null;
      const skills = visibleSkills({ ...state, snapshot, drafts: {}, deleted: [], localSkills: [] });
      publish({
        snapshot,
        loading: false,
        error: null,
        conflict: null,
        validationErrors: [],
        committedNotice: null,
        selectedSkill: current,
        selectedPath: firstFile(skills, current),
        drafts: {},
        deleted: [],
        localSkills: [],
        commitMessage: current ? defaultSkillMessage(current, false) : "",
      });
    } catch (cause) {
      if (sequence !== loadSequence) return;
      publish({ loading: false, error: messageOf(cause, "Shared Agent Skills could not be loaded.") });
    }
  }

  function selectSkill(name: string): void {
    const skill = visibleSkills(state).find((item) => item.name === name);
    if (!skill) return;
    publish({
      selectedSkill: name,
      selectedPath: firstFile(visibleSkills(state), name),
      commitMessage: defaultSkillMessage(name, skill.isNew),
      validationErrors: [],
      committedNotice: null,
    });
  }

  function selectPath(path: string): void {
    const skill = visibleSkills(state).find((item) => item.name === state.selectedSkill);
    if (!skill?.files.some((file) => file.path === path)) return;
    publish({ selectedPath: path, validationErrors: [], committedNotice: null });
  }

  function editFile(path: string, content: string): void {
    const skill = visibleSkills(state).find((item) => item.files.some((file) => file.path === path));
    if (!skill) return;
    publish({
      drafts: { ...state.drafts, [path]: content },
      validationErrors: [],
      committedNotice: null,
    });
  }

  function addFile(skillName: string, relative: string): boolean {
    const clean = relative.trim();
    const skill = visibleSkills(state).find((item) => item.name === skillName);
    if (!skill || !validNewFilePath(clean)) {
      publish({ validationErrors: ["Enter a relative file path inside the skill."] });
      return false;
    }
    const path = `${skillPrefix(skillName)}${clean}`;
    if (skill.files.some((file) => file.path === path)) {
      publish({ validationErrors: [`'${clean}' already exists in ${skillName}.`] });
      return false;
    }
    publish({
      drafts: { ...state.drafts, [path]: "" },
      deleted: state.deleted.filter((item) => item !== path),
      selectedPath: path,
      validationErrors: [],
      committedNotice: null,
    });
    return true;
  }

  function removeFile(path: string): void {
    const skill = visibleSkills(state).find((item) => item.files.some((file) => file.path === path));
    if (!skill) return;
    const file = skill.files.find((item) => item.path === path);
    const drafts = { ...state.drafts };
    delete drafts[path];
    const deleted = file?.isNew ? state.deleted : [...new Set([...state.deleted, path])];
    const nextSkill = visibleSkills({ ...state, drafts, deleted }).find((item) => item.name === state.selectedSkill);
    const nextPath = state.selectedPath === path
      ? firstFile(nextSkill ? [nextSkill] : [], nextSkill?.name ?? null)
      : state.selectedPath;
    publish({
      drafts,
      deleted,
      selectedPath: nextPath,
      validationErrors: [],
      committedNotice: null,
    });
  }

  function resetFile(path: string): void {
    const drafts = { ...state.drafts };
    delete drafts[path];
    const skill = visibleSkills({ ...state, drafts }).find((item) => item.name === state.selectedSkill);
    publish({
      drafts,
      selectedPath: skill?.files.some((file) => file.path === (state.selectedPath ?? path)) ? state.selectedPath : firstFile(skill ? [skill] : [], state.selectedSkill),
      validationErrors: [],
    });
  }

  function createSkill(name: string): boolean {
    const clean = name.trim();
    if (!SKILL_NAME.test(clean)) {
      publish({
        validationErrors: [
          "A skill name may contain only letters, digits, dots, underscores, and hyphens.",
        ],
      });
      return false;
    }
    if (visibleSkills(state).some((skill) => skill.name === clean)) {
      publish({ validationErrors: [`A skill named '${clean}' already exists.`] });
      return false;
    }
    const path = `${skillPrefix(clean)}SKILL.md`;
    publish({
      localSkills: [...new Set([...state.localSkills, clean])],
      drafts: { ...state.drafts, [path]: newSkillTemplate(clean) },
      selectedSkill: clean,
      selectedPath: path,
      commitMessage: defaultSkillMessage(clean, true),
      validationErrors: [],
      committedNotice: null,
    });
    return true;
  }

  function deleteSkill(name: string): void {
    const skill = visibleSkills(state).find((item) => item.name === name);
    if (!skill) return;
    const drafts = { ...state.drafts };
    for (const path of Object.keys(drafts)) {
      if (path.startsWith(skillPrefix(name))) delete drafts[path];
    }
    if (skill.isNew) {
      const localSkills = state.localSkills.filter((item) => item !== name);
      const nextState = { ...state, drafts, localSkills };
      const nextSkills = visibleSkills(nextState);
      const nextSkill = nextSkills.find((item) => item.name === name) ?? nextSkills[0] ?? null;
      publish({
        drafts,
        localSkills,
        selectedSkill: nextSkill?.name ?? null,
        selectedPath: firstFile(nextSkills, nextSkill?.name ?? null),
        commitMessage: nextSkill ? defaultSkillMessage(nextSkill.name, nextSkill.isNew) : "",
        validationErrors: [],
        committedNotice: null,
      });
      return;
    }
    const server = state.snapshot?.skills.find((item) => item.name === name);
    const deleted = [...new Set([...state.deleted, ...(server?.files.map((file) => file.path) ?? [])])];
    publish({
      drafts,
      deleted,
      selectedSkill: name,
      selectedPath: null,
      commitMessage: `Delete ${name} skill`,
      validationErrors: [],
      committedNotice: null,
    });
  }

  function discardSkillChanges(): void {
    const name = state.selectedSkill;
    if (!name) return;
    const drafts = { ...state.drafts };
    for (const path of Object.keys(drafts)) {
      if (path.startsWith(skillPrefix(name))) delete drafts[path];
    }
    const deleted = state.deleted.filter((path) => !path.startsWith(skillPrefix(name)));
    const localSkills = state.localSkills.filter((item) => item !== name);
    const nextState = { ...state, drafts, deleted, localSkills };
    const nextSkills = visibleSkills(nextState);
    const nextSkill = nextSkills.find((item) => item.name === name) ?? nextSkills[0] ?? null;
    publish({
      drafts,
      deleted,
      localSkills,
      selectedSkill: nextSkill?.name ?? null,
      selectedPath: firstFile(nextSkills, nextSkill?.name ?? null),
      commitMessage: nextSkill ? defaultSkillMessage(nextSkill.name, nextSkill.isNew) : "",
      validationErrors: [],
    });
  }

  function updateCommitMessage(message: string): void {
    publish({ commitMessage: message });
  }

  async function commit(): Promise<void> {
    if (state.committing || !state.snapshot || !state.selectedSkill) return;
    const skill = visibleSkills(state).find((item) => item.name === state.selectedSkill);
    if (!skill) return;
    const changes = changesForSkill(state, skill);
    if (changes.length === 0) {
      publish({ validationErrors: ["No changes to commit."], committedNotice: null });
      return;
    }
    const message = state.commitMessage.trim();
    if (!message) {
      publish({ validationErrors: ["A commit message is required."], committedNotice: null });
      return;
    }
    publish({ committing: true, error: null, validationErrors: [], committedNotice: null });
    try {
      const updated = await api.commit({
        skill: skill.name,
        message,
        expected_head_sha: state.snapshot.head_sha,
        changes,
      });
      const drafts = { ...state.drafts };
      for (const path of Object.keys(drafts)) {
        if (path.startsWith(skillPrefix(skill.name))) delete drafts[path];
      }
      const deleted = state.deleted.filter((path) => !path.startsWith(skillPrefix(skill.name)));
      const localSkills = state.localSkills.filter((item) => item !== skill.name);
      const current = updated.skills.some((item) => item.name === skill.name)
        ? skill.name
        : updated.skills[0]?.name ?? null;
      const context = { ...state, snapshot: updated, drafts, deleted, localSkills };
      const skills = visibleSkills(context);
      const nextSkill = skills.find((item) => item.name === current) ?? null;
      const nextPath = nextSkill?.files.some((file) => file.path === state.selectedPath)
        ? state.selectedPath
        : firstFile(skills, current);
      publish({
        snapshot: updated,
        committing: false,
        error: null,
        conflict: null,
        validationErrors: [],
        committedNotice: `Committed ${changes.length} change${changes.length === 1 ? "" : "s"} to ${updated.branch}.`,
        selectedSkill: current,
        selectedPath: nextPath,
        drafts,
        deleted,
        localSkills,
        commitMessage: current ? defaultSkillMessage(current, false) : "",
      });
    } catch (cause) {
      if (cause instanceof SkillsApiError && (cause.status === 409 || cause.code === "skills_stale_conflict")) {
        publish({ committing: false, conflict: cause.message, validationErrors: [] });
        return;
      }
      if (cause instanceof SkillsApiError && cause.status === 400) {
        publish({
          committing: false,
          validationErrors: cause.errors.length ? cause.errors : [cause.message],
        });
        return;
      }
      publish({
        committing: false,
        error: messageOf(cause, "Shared Agent Skills could not be committed."),
      });
    }
  }

  return {
    getSnapshot: (): SkillsState => state,
    subscribe: (listener: () => void): (() => void) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    load,
    selectSkill,
    selectPath,
    editFile,
    addFile,
    removeFile,
    resetFile,
    createSkill,
    deleteSkill,
    discardSkillChanges,
    updateCommitMessage,
    commit,
  };
}

export type SkillsStore = ReturnType<typeof createSkillsStore>;
