import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import RepositoryPage from "@/app/repositories/[owner]/[repo]/page";
import { KeyPanel } from "@/components/key-panel";
import { RepositoryEnvPanel } from "@/components/repository-env-panel";
import { TextRecordPanel } from "@/components/text-record-panel";

describe("env records", () => {
  it("shows variable names with a mask, never a value", () => {
    const markup = renderToStaticMarkup(
      <RepositoryEnvPanel
        repository="acme/app"
        record={{ kind: "env", name: "default.env", revision: 3, updated_at: "2026-12-25T00:00:00Z", variables: ["TOKEN", "REGION"] }}
      />,
    );

    expect(markup).toContain("TOKEN");
    expect(markup).toContain("REGION");
    expect(markup).toContain("••••••••");
    expect(markup).toContain("Reveal");
  });
});

describe("text records", () => {
  it("shows a prompt's content in its editor", () => {
    const markup = renderToStaticMarkup(
      <TextRecordPanel
        repository="acme/app"
        record={{ kind: "prompt", name: "review", revision: 1, updated_at: "2026-12-25T00:00:00Z" }}
        content="Be terse and cite files."
        viewable
      />,
    );

    expect(markup).toContain("Be terse and cite files.");
  });

  it("never shows a file record's content", () => {
    const markup = renderToStaticMarkup(
      <TextRecordPanel
        repository="acme/app"
        record={{ kind: "file", name: "resource_plane_ssh", revision: 1, updated_at: "2026-12-25T00:00:00Z" }}
        content={null}
        viewable={false}
      />,
    );

    expect(markup).toContain("never shown");
    expect(markup).not.toContain("<textarea");
  });
});

describe("key panel", () => {
  it("offers a new key and no private key before one is generated", () => {
    const markup = renderToStaticMarkup(<KeyPanel activeKey={false} />);

    expect(markup).toContain("No age key is active");
    expect(markup).toContain("Generate a new key");
    expect(markup).not.toContain("Generated private key");
  });
});

describe("repository page", () => {
  beforeEach(() => {
    vi.stubEnv("SECRETS_API_ORIGIN", "https://api.example.test/secrets-api");
    vi.stubEnv("SECRETS_API_PUBLIC_ORIGIN", "https://api.example.test/secrets-api");
    vi.stubEnv("WEB_UI_USERNAME", "admin");
    vi.stubEnv("WEB_UI_PASSWORD", "operator-pass");
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.unstubAllGlobals();
  });

  it("loads only text content and renders names, never env values", async () => {
    const responses: Record<string, unknown> = {
      "/api/repositories/acme/app/records": {
        repository: "acme/app",
        records: [
          { kind: "env", name: "default.env", revision: 1, updated_at: "2026-12-25T00:00:00Z", variables: ["TOKEN"] },
          { kind: "prompt", name: "review", revision: 2, updated_at: "2026-12-25T00:00:00Z" },
          { kind: "file", name: "resource_plane_ssh", revision: 1, updated_at: "2026-12-25T00:00:00Z" },
        ],
      },
      "/api/repositories/acme/app/records/prompt/review": { kind: "prompt", name: "review", revision: 2, content: "Be terse." },
    };
    const calls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: URL) => {
        const path = new URL(String(url)).pathname.replace("/secrets-api", "");
        calls.push(path);
        return Response.json(responses[path] ?? {});
      }),
    );

    const element = await RepositoryPage({ params: Promise.resolve({ owner: "acme", repo: "app" }) });
    const markup = renderToStaticMarkup(element);

    expect(markup).toContain("TOKEN");
    expect(markup).toContain("Be terse.");
    expect(markup).not.toContain("resource_plane_ssh\" ");
    expect(calls.some((path) => path.includes("/records/env/"))).toBe(false);
    expect(calls.some((path) => path.includes("/records/file/"))).toBe(false);
  });

  it("refuses an invalid repository name without calling the host", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const element = await RepositoryPage({ params: Promise.resolve({ owner: "acme", repo: ".." }) });
    expect(renderToStaticMarkup(element)).toContain("not valid");
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
