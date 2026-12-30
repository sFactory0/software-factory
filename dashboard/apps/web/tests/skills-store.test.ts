import { afterEach, describe, expect, it, vi } from "vitest";
import type { SkillsCommitRequest, SkillsView } from "@dashboard/types";
import { SkillsApiError, type SkillsApi } from "@/lib/skills-api";
import { createSkillsStore, visibleSkills } from "@/lib/skills-store";

const skillMd = "---\nname: run-project\ndescription: Run a project.\n---\n\n# Run Project\n\n- start the app\n";
const guideMd = "# Guard\n\nKeep secrets out of the report.\n";

function fixture(overrides: Partial<SkillsView> = {}): SkillsView {
  return {
    repository: "acme/config",
    path: "skills/",
    branch: "main",
    head_sha: "head-1",
    seeded: false,
    validation_errors: [],
    skills: [
      {
        name: "run-project",
        files: [
          { path: "skills/run-project/SKILL.md", name: "SKILL.md", content: skillMd, binary: false, size: skillMd.length },
          { path: "skills/run-project/guide.md", name: "guide.md", content: guideMd, binary: false, size: guideMd.length },
        ],
      },
    ],
    ...overrides,
  };
}

function fakeApi(snapshot = fixture()) {
  const commit = vi.fn<(request: SkillsCommitRequest) => Promise<SkillsView>>();
  const load = vi.fn<() => Promise<SkillsView>>().mockResolvedValue(snapshot);
  const api: SkillsApi = { load, commit };
  return { api, commit, load };
}

const fetchMock = vi.fn();
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

describe("skills store editing and atomic commit", () => {
  it("loads skills, selects SKILL.md, edits, and commits one atomic skill change", async () => {
    const { api, commit } = fakeApi();
    const store = createSkillsStore(api);
    await store.load();
    expect(store.getSnapshot().selectedSkill).toBe("run-project");
    expect(store.getSnapshot().selectedPath).toBe("skills/run-project/SKILL.md");
    expect(store.getSnapshot().commitMessage).toBe("Update run-project skill");

    store.editFile("skills/run-project/SKILL.md", `${skillMd}- changed\n`);
    expect(visibleSkills(store.getSnapshot())[0].files.find((file) => file.name === "SKILL.md")?.modified).toBe(true);

    const updated = fixture({ head_sha: "head-2", skills: [{
      name: "run-project",
      files: [{ path: "skills/run-project/SKILL.md", name: "SKILL.md", content: `${skillMd}- changed\n`, binary: false, size: 100 }],
    }] });
    commit.mockResolvedValue(updated);
    await store.commit();

    expect(commit).toHaveBeenCalledWith({
      skill: "run-project",
      message: "Update run-project skill",
      expected_head_sha: "head-1",
      changes: [{ path: "skills/run-project/SKILL.md", content: `${skillMd}- changed\n`, deleted: false }],
    });
    const state = store.getSnapshot();
    expect(state.snapshot?.head_sha).toBe("head-2");
    expect(state.committedNotice).toContain("1 change");
    expect(state.drafts).toEqual({});
  });

  it("keeps drafts and shows a stale conflict without overwriting when the repository moved", async () => {
    const { api, commit } = fakeApi();
    const store = createSkillsStore(api);
    await store.load();
    store.editFile("skills/run-project/SKILL.md", "edited\n");
    commit.mockRejectedValue(new SkillsApiError("The config repository changed since you loaded the skills.", {
      status: 409,
      code: "skills_stale_conflict",
    }));
    await store.commit();
    const state = store.getSnapshot();
    expect(state.conflict).toContain("config repository changed");
    expect(state.drafts["skills/run-project/SKILL.md"]).toBe("edited\n");
    expect(state.snapshot?.head_sha).toBe("head-1");
  });

  it("shows validation errors and preserves the pending edit", async () => {
    const { api, commit } = fakeApi();
    const store = createSkillsStore(api);
    await store.load();
    store.editFile("skills/run-project/SKILL.md", "invalid\n");
    commit.mockRejectedValue(new SkillsApiError("Shared Agent Skills validation failed", {
      status: 400,
      code: "skills_validation_failed",
      errors: ["skills/run-project/SKILL.md: missing YAML frontmatter"],
    }));
    await store.commit();
    const state = store.getSnapshot();
    expect(state.validationErrors).toEqual(["skills/run-project/SKILL.md: missing YAML frontmatter"]);
    expect(state.drafts["skills/run-project/SKILL.md"]).toBe("invalid\n");
  });

  it("adds and removes files and sends deletions in the same skill commit", async () => {
    const { api, commit } = fakeApi();
    const store = createSkillsStore(api);
    await store.load();
    expect(store.addFile("run-project", "references/new.md")).toBe(true);
    expect(store.getSnapshot().selectedPath).toBe("skills/run-project/references/new.md");
    store.editFile("skills/run-project/references/new.md", "# New\n");
    store.removeFile("skills/run-project/guide.md");
    const updated = fixture({ head_sha: "head-2" });
    commit.mockResolvedValue(updated);
    await store.commit();
    expect(commit.mock.calls[0][0].changes).toEqual([
      { path: "skills/run-project/guide.md", content: null, deleted: true },
      { path: "skills/run-project/references/new.md", content: "# New\n", deleted: false },
    ]);
  });

  it("creates a skill from a template and deletes an existing skill as one atomic commit", async () => {
    const { api, commit } = fakeApi();
    const store = createSkillsStore(api);
    await store.load();
    expect(store.createSkill("new-skill")).toBe(true);
    expect(store.getSnapshot().selectedSkill).toBe("new-skill");
    expect(store.getSnapshot().drafts["skills/new-skill/SKILL.md"]).toContain("name: new-skill");
    commit.mockResolvedValue(fixture({
      head_sha: "head-2",
      skills: [...fixture().skills, {
        name: "new-skill",
        files: [{ path: "skills/new-skill/SKILL.md", name: "SKILL.md", content: store.getSnapshot().drafts["skills/new-skill/SKILL.md"], binary: false, size: 10 }],
      }],
    }));
    await store.commit();
    expect(commit.mock.calls[0][0]).toMatchObject({ skill: "new-skill", message: "Add new-skill skill" });
    expect(commit.mock.calls[0][0].changes).toHaveLength(1);

    store.selectSkill("run-project");
    store.deleteSkill("run-project");
    expect(store.getSnapshot().selectedSkill).toBe("run-project");
    expect(store.getSnapshot().commitMessage).toBe("Delete run-project skill");
    expect(visibleSkills(store.getSnapshot()).find((skill) => skill.name === "run-project")?.deleted).toBe(true);
    commit.mockResolvedValue(fixture({ head_sha: "head-3", skills: [] }));
    await store.commit();
    expect(commit.mock.calls[1][0].changes).toEqual([
      { path: "skills/run-project/SKILL.md", content: null, deleted: true },
      { path: "skills/run-project/guide.md", content: null, deleted: true },
    ]);
  });

  it("uses the API routes without caching and parses structured errors", async () => {
    const { skillsApi } = await import("@/lib/skills-api");
    const { SKILLS_COMMIT_PATH, SKILLS_PATH } = await import("@/lib/skills-api");
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockResolvedValueOnce(Response.json(fixture()));
    expect((await skillsApi.load()).repository).toBe("acme/config");
    expect(fetchMock).toHaveBeenLastCalledWith(SKILLS_PATH, { cache: "no-store", signal: undefined });

    fetchMock.mockResolvedValueOnce(Response.json({ detail: {
      code: "skills_validation_failed",
      message: "bad skill",
      errors: ["one", "two"],
    } }, { status: 400 }));
    await expect(skillsApi.commit({
      skill: "run-project", message: "msg", expected_head_sha: "head-1", changes: [],
    })).rejects.toMatchObject({ status: 400, code: "skills_validation_failed", errors: ["one", "two"] });
    expect(fetchMock).toHaveBeenLastCalledWith(SKILLS_COMMIT_PATH, expect.objectContaining({ method: "POST", cache: "no-store" }));
  });
});
