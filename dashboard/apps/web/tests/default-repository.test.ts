import { describe, expect, it } from "vitest";
import { defaultRepoSelection } from "@/lib/default-repository";

const catalog = {
  repos: [
    { full_name: "sFactory0/software-factory", name: "software-factory", owner: "sFactory0", private: false, default_branch: "develop" },
    { full_name: "sFactory0/app", name: "app", owner: "sFactory0", private: false, default_branch: "main" },
  ],
};

describe("Default Repository selection", () => {
  it("preselects the repository with its default branch from the cached Repository Catalog", () => {
    expect(defaultRepoSelection({ default_repository: "sFactory0/software-factory" }, catalog)).toEqual({
      repo: "sFactory0/software-factory",
      branch: "develop",
    });
    expect(defaultRepoSelection({ default_repository: "SFACTORY0/APP" }, catalog)?.branch).toBe("main");
  });

  it("falls back to main before the catalog is refreshed and respects a cleared setting", () => {
    expect(defaultRepoSelection({ default_repository: "sFactory0/other" }, catalog)).toEqual({ repo: "sFactory0/other", branch: "main" });
    expect(defaultRepoSelection({ default_repository: "sFactory0/other" }, null)?.branch).toBe("main");
    expect(defaultRepoSelection({ default_repository: null }, catalog)).toBeNull();
    expect(defaultRepoSelection({ default_repository: "  " }, catalog)).toBeNull();
    expect(defaultRepoSelection(null, catalog)).toBeNull();
  });
});
