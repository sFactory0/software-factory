import { createElement, type ComponentType, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  AdoptionPreviewSchema,
  ProjectDetailSchema,
  ProjectDetectionSchema,
  ProjectProvisionResultSchema,
  ProjectsSchema,
  ProjectStatusSchema,
} from "@dashboard/types";
import { FactoryLinksProvider } from "@/components/factory-links-context";
import { InstanceRoleProvider, type InstanceRole } from "@/components/instance-role";
import { ProjectsPage } from "@/components/projects-page";
import type { FactoryExternalLink } from "@/lib/factory-links";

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

  it("validates interactive project detail, detection, preview, and provision schemas", () => {
    const detail = ProjectDetailSchema.parse({
      repo: "example-service",
      features: [{ id: "web", version: "2.0.0", verified_commit: "c".repeat(40) }],
      feature_catalog: [
        { id: "web", version: "2.0.0", requires: [], detectable: true, provisionable: false, verifiable: true },
        { id: "database", version: "1.2.0", requires: ["web"], detectable: true, provisionable: true, verifiable: true },
      ],
      integration_apps: [],
      provision_readiness: { ready: false, missing: ["RESOURCE_PLANE_DOMAIN"] },
    });
    expect(detail.provision_readiness.missing).toEqual(["RESOURCE_PLANE_DOMAIN"]);

    const detection = ProjectDetectionSchema.parse({
      repository: "example-org/example-service",
      connected: true,
      default_branch: "main",
      commit: "c".repeat(40),
      services: [{ feature: "database", adopted: false, libraries: ["pg"], files: ["src/db/index.ts"] }],
      unrecognized_libraries: [{ library: "mongoose", suggested_feature: "database", files: ["src/mongo.ts"] }],
    });
    expect(detection.services[0].libraries).toEqual(["pg"]);

    const preview = AdoptionPreviewSchema.parse({
      repo: "example-service",
      requested_features: ["auth"],
      dependencies: ["web", "database"],
      all_features: ["web", "database", "auth"],
      provisionable_features: ["database", "auth"],
      unverified_features: ["web", "database", "auth"],
      signup_emails: ["operator@example.com"],
      resources: [{ feature: "database", kind: "postgres", name: "example-service-db", env_keys: "DATABASE_URL" }],
      exact_text: "Adopt features for example-service",
      sha256: "d".repeat(64),
    });
    expect(preview.all_features).toEqual(["web", "database", "auth"]);

    const provision = ProjectProvisionResultSchema.parse({
      repo: "example-service",
      confirmed_features: ["web", "database", "auth"],
      resource_plane_project: "example-service",
      resources: [{ feature: "database", kind: "postgres", name: "example-service-db", created: true }],
      added_keys: ["DATABASE_URL", "BETTER_AUTH_SECRET"],
      kept_keys: [],
      replaced_keys: [],
      wrote_staging_env: true,
    });
    expect(provision.wrote_staging_env).toBe(true);

    const status = ProjectStatusSchema.parse({
      repo: "example-service",
      sections: [
        {
          key: "recorded",
          title: "Recorded features",
          source: "Project Store",
          state: "known",
          lines: ["web 2.0.0 verified at cccccccccccc"],
        },
        {
          key: "deployment",
          title: "Deployed app",
          source: "Hosted App /api/health",
          state: "unknown",
          error: "APPS_BASE_DOMAIN is not set",
        },
      ],
      next_action: "Deployment is not confirmed.",
    });
    expect(status.sections[1].state).toBe("unknown");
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

  it("links the Deployment Dashboard from the project workspace, and hides it on a Staging Factory", () => {
    const deployer: FactoryExternalLink = {
      id: "deployer",
      label: "Deployer",
      title: "Deployment Dashboard (deploy.apps.example.com)",
      href: "https://deploy.apps.example.com",
    };
    const RoleProvider = InstanceRoleProvider as unknown as ComponentType<{ role: InstanceRole; children?: ReactNode }>;
    const LinksProvider = FactoryLinksProvider as unknown as ComponentType<{ links: FactoryExternalLink[]; children?: ReactNode }>;
    const render = (role: InstanceRole, links: FactoryExternalLink[]) =>
      renderToStaticMarkup(
        createElement(
          RoleProvider,
          { role },
          createElement(
            LinksProvider,
            { links },
            createElement(ProjectsPage, { projects, error: null, initialRepo: "loan-tracker" }),
          ),
        ),
      );

    const live = render("live", [deployer]);
    expect(live).toContain('href="https://deploy.apps.example.com"');
    expect(live).toContain("Deployment Dashboard");

    const staging = render("staging", [deployer]);
    expect(staging).not.toContain("deploy.apps.example.com");
    expect(staging).not.toContain("Deployment Dashboard");

    // Without the shell's links (APPS_BASE_DOMAIN unset), the workspace shows no link.
    expect(render("live", [])).not.toContain("Deployment Dashboard");
  });

  it("renders project environment names with a mask and no values", () => {
    const html = renderToStaticMarkup(
      createElement(ProjectsPage, {
        projects: [{ repo: "loan-tracker", features: [] }],
        error: null,
        initialRepo: "loan-tracker",
        initialDetail: {
          repo: "loan-tracker",
          features: [],
          feature_catalog: [],
          integration_apps: [],
          provision_readiness: { ready: true, missing: [] },
          environments: [
            {
              name: "staging.env",
              variables: [{ name: "DATABASE_URL", masked_value: "••••••••" }],
              error: null,
            },
          ],
        },
      }),
    );
    expect(html).toContain("DATABASE_URL");
    expect(html).toContain("••••••••");
    expect(html).not.toContain("postgres://");
  });

  it("renders Connect, Detect evidence, Provision readiness, confirmed selection prompt, and Step-4 launcher", () => {
    const sampleProjects = [{
      repo: "example-service",
      features: [{ id: "web", version: "2.0.0", verified_commit: "c".repeat(40) }],
    }];
    const html = renderToStaticMarkup(
      createElement(ProjectsPage, {
        projects: sampleProjects,
        error: null,
        initialRepo: "example-service",
        initialDetail: {
          repo: "example-service",
          features: [{ id: "web", version: "2.0.0", verified_commit: "c".repeat(40) }],
          feature_catalog: [
            { id: "web", version: "2.0.0", requires: [], detectable: true, provisionable: false, verifiable: true },
            { id: "database", version: "1.2.0", requires: ["web"], detectable: true, provisionable: true, verifiable: true },
            { id: "auth", version: "1.0.0", requires: ["web", "database"], detectable: true, provisionable: true, verifiable: true },
          ],
          integration_apps: [],
          provision_readiness: { ready: false, missing: ["RESOURCE_PLANE_DOMAIN"] },
          environments: [],
        },
        initialDetection: {
          repository: "example-org/example-service",
          connected: true,
          default_branch: "main",
          commit: "c".repeat(40),
          services: [{ feature: "database", adopted: false, libraries: ["pg"], files: ["src/db.ts"] }],
          adopted: [],
          stale: [],
          behind: [],
          unrecognized_libraries: [{ library: "mongoose", suggested_feature: "database", files: ["src/mongo.ts"] }],
          legacy_entries: [],
          unknown_entries: [],
          feature_catalog: [],
        },
        initialProvisionResult: {
          repo: "example-service",
          confirmed_features: ["web", "database", "auth"],
          resource_plane_project: "example-service",
          resources: [{ feature: "database", kind: "postgres", name: "example-service-db", created: true }],
          added_keys: ["DATABASE_URL", "SIGNUP_ALLOWLIST"],
          kept_keys: [],
          replaced_keys: [],
          wrote_staging_env: true,
        },
      }),
    );
    expect(html).toContain("Step 1 — Connect an existing repository");
    expect(html).toContain("Steps 2–5 — Detect, compare, confirm &amp; provision");
    expect(html).toContain("src/db.ts");
    expect(html).toContain("mongoose");
    expect(html).toContain("RESOURCE_PLANE_DOMAIN");
    expect(html).toContain("Host provisioning complete for");
    expect(html).toContain("DATABASE_URL, SIGNUP_ALLOWLIST");
    expect(html).toContain("Step 6 — Launch integration sandbox ($adopt-project)");
    expect(html).toContain("Review and confirm the feature selection above");
    expect(html).not.toContain("Decisions for example-service");
  });

  it("renders Comparison proposals with File and Decline actions", () => {
    const repos = [{ repo: "example-service", features: [] }];
    const html = renderToStaticMarkup(
      createElement(ProjectsPage, {
        projects: repos,
        error: null,
        initialRepo: "example-service",
        initialDetail: {
          repo: "example-service",
          features: [],
          feature_catalog: [],
          integration_apps: [],
          provision_readiness: { ready: true, missing: [] },
          environments: [],
          comparison: {
            compared_commit: "c".repeat(40),
            areas: [{ area: "web", verdict: "same", reason: "Both use the same health contract." }],
            proposals: [{
              id: "auth-rotate-sessions",
              area: "auth",
              title: "Rotate sessions after a password change",
              criterion: "safer-default",
              status: "draft",
            }],
          },
        },
      }),
    );
    expect(html).toContain("Comparison · example-service");
    expect(html).toContain("File");
    expect(html).toContain("Decline");
  });

  it("shows the seven-step method, diagram, and expandable skill at the bottom", () => {
    const workflow = {
      steps: Array.from({ length: 7 }, (_, index) => ({
        id: `step-${index + 1}`,
        number: index + 1,
        title: ["Connect", "Detect", "Compare", "Confirm", "Provision", "Integrate", "Verify"][index],
        summary: `Summary ${index + 1}`,
        writes: `Writes ${index + 1}`,
        runs_in: "Project API",
      })),
      diagram: "flowchart TB\n  A --> B",
    };
    const skill = {
      markdown: "# Connect a Factory Project\n\nRead this before connecting.",
      sha256: "f".repeat(64),
      source_url: "https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/adopt-project/SKILL.md",
    };
    const html = renderToStaticMarkup(
      createElement(ProjectsPage, { projects: [], error: null, initialWorkflow: workflow, initialSkill: skill }),
    );
    expect(html).toContain("How adoption works");
    expect(html).toContain("Connect");
    expect(html).toContain("Verify");
    expect(html).toContain("Read the adopt-project skill");
    expect(html).toContain("Connect a Factory Project");
    expect(html).toContain("sha256 ffffffffffff");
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
