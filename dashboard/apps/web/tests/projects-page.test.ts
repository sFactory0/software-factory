import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ProjectsSchema } from "@dashboard/types";
import { ProjectsPage } from "@/components/projects-page";

const projects = [{
  repo: "loan-tracker",
  features: [
    { id: "web", version: "2.0.0", verified_commit: "a".repeat(40) },
    { id: "database", version: "1.2.0", verified_commit: "b".repeat(40) },
  ],
}];

describe("Projects page", () => {
  it("accepts the shape GET /api/projects serves", () => {
    expect(ProjectsSchema.parse(projects)).toEqual(projects);
  });

  it("lists each connected project and its recorded features", () => {
    const html = renderToStaticMarkup(createElement(ProjectsPage, { projects, error: null }));
    expect(html).toContain("loan-tracker");
    expect(html).toContain("web");
    expect(html).toContain("2.0.0");
    expect(html).toContain("aaaaaaa");
    expect(html).toContain("database");
    expect(html).toContain("1.2.0");
  });

  it("shows the empty and error states without a project name", () => {
    expect(renderToStaticMarkup(createElement(ProjectsPage, { projects: [], error: null }))).toContain(
      "No projects are connected yet",
    );
    const failed = renderToStaticMarkup(createElement(ProjectsPage, { projects: null, error: "unavailable" }));
    expect(failed).toContain("Projects could not be loaded");
    expect(failed).toContain("unavailable");
  });
});
