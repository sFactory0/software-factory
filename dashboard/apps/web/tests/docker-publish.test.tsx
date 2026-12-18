import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DockerImagePanel, type DockerImagePanelProps } from "@/components/settings/docker-connection-card";
import { DOCKER_UNAVAILABLE_MESSAGE, DockerRequestError } from "@/lib/docker-connection";
import {
  DOCKER_PUBLISH_PATH,
  createDockerPublish,
  dockerHubUrl,
  dockerPublishFailure,
  type DockerPublishView,
} from "@/lib/docker-publish";

const SUGGESTED = "docker.io/example-user/software-factory-environment";

const idle: DockerPublishView = {
  job: { state: "idle", phase: "", lines: [], error: null },
  repository: null,
  suggested: SUGGESTED,
  tag: "env-abc",
  current: null,
};
const saved: DockerPublishView = { ...idle, repository: SUGGESTED, current: true };

const fetchMock = vi.fn();
const reply = (body: unknown, status = 200) => fetchMock.mockResolvedValueOnce(Response.json(body, { status }));
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

function panel(overrides: Partial<DockerImagePanelProps> = {}): string {
  const props: DockerImagePanelProps = {
    connected: true,
    view: idle,
    busy: false,
    error: "",
    onPublish: () => undefined,
    ...overrides,
  };
  return renderToStaticMarkup(createElement(DockerImagePanel, props));
}

describe("the sandbox image panel", () => {
  it("asks for a Docker sign-in while the account is not connected", () => {
    expect(panel({ connected: false })).toContain(
      "Sign in with Docker above, then publish the sandbox image for Docker Cloud launches.",
    );
  });

  it("reads loading until the status answers", () => {
    expect(panel({ view: null })).toContain("Loading the sandbox image…");
  });

  it("offers Publish sandbox image and names the repository it would create", () => {
    const html = panel();
    expect(html).toContain('id="settings-docker-publish"');
    expect(html).toContain("Publish sandbox image</button>");
    expect(html).toContain(`named ${SUGGESTED}`);
    expect(html).not.toContain("DOCKERHUB_USERNAME");
  });

  it("shows the saved repository as a Docker Hub link and reads it ready when it serves this revision", () => {
    const html = panel({ view: saved });
    expect(html).toContain('id="settings-docker-image-repository"');
    expect(html).toContain('href="https://hub.docker.com/r/example-user/software-factory-environment"');
    expect(html).toContain("Ready. Docker launches pull this image by digest.");
    expect(html).toContain("Publish sandbox image</button>");
  });

  it("offers Publish updated image when the saved repository lags the revision", () => {
    const html = panel({ view: { ...saved, current: false } });
    expect(html).toContain("Publish updated image</button>");
    expect(html).toContain("Launches keep using the saved image until you publish the update.");
  });

  it("reads progress while a publication runs and disables the button", () => {
    const html = panel({
      busy: true,
      view: { ...idle, job: { state: "running", phase: "Copying the image", lines: ["Reading GHCR"], error: null } },
    });
    expect(html).toContain('role="status"');
    expect(html).toContain("Copying the image");
    expect(html).toContain("Reading GHCR");
    expect(html).not.toContain('id="settings-docker-publish"');
  });

  it("shows the failure and offers Retry publish while keeping any saved repository visible", () => {
    const html = panel({
      view: {
        ...saved,
        job: { state: "failed", phase: "Publication failed.", lines: [], error: "Docker Hub refused to create the image repository (HTTP 500)." },
      },
    });
    expect(html).toContain('id="settings-docker-publish-error"');
    expect(html).toContain("Docker Hub refused to create the image repository (HTTP 500).");
    expect(html).toContain("Retry publish</button>");
    expect(html).toContain("example-user/software-factory-environment");
  });
});

describe("the publish client", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
  });

  it("loads the status, then starts a publication and reads it as running", async () => {
    reply(idle);
    const client = createDockerPublish();
    await client.load();
    expect(client.snapshot().view?.suggested).toBe(SUGGESTED);

    reply({ ...idle, job: { state: "running", phase: "Starting", lines: [], error: null } });
    await client.start();

    expect(client.snapshot().view?.job.state).toBe("running");
    expect(client.snapshot().busy).toBe(false);
    expect(fetchMock.mock.calls.map(([url, init]) => [url, init?.method ?? "GET"])).toEqual([
      [DOCKER_PUBLISH_PATH, "GET"],
      [DOCKER_PUBLISH_PATH, "POST"],
    ]);
    expect(fetchMock.mock.calls.every(([, init]) => init?.cache === "no-store")).toBe(true);
  });

  it("shows the step a refused start names, without the server's raw body", async () => {
    reply({ detail: "Sign in with Docker before publishing the sandbox image." }, 422);
    const client = createDockerPublish();

    await client.start();

    expect(client.snapshot().error).toBe("Sign in with Docker before publishing the sandbox image.");
    expect(client.snapshot().busy).toBe(false);
  });

  it("reads a running publication to completion on poll", async () => {
    reply({ ...idle, job: { state: "running", phase: "Copying", lines: [], error: null } });
    const client = createDockerPublish();
    await client.start();

    reply(saved);
    await client.poll();

    expect(client.snapshot().view?.job.state).toBe("idle");
    expect(client.snapshot().view?.repository).toBe(SUGGESTED);
  });

  it("maps busy and unavailable starts to fixed text", () => {
    expect(dockerPublishFailure(new DockerRequestError(409))).toBe("An image publication is already running.");
    expect(dockerPublishFailure(new DockerRequestError(503))).toBe(DOCKER_UNAVAILABLE_MESSAGE);
    expect(dockerPublishFailure(new DockerRequestError(500))).toBe("The sandbox image could not be published. Retry.");
    expect(dockerPublishFailure(new Error("socket reset"))).toBe("The sandbox image could not be published. Retry.");
  });
});

describe("the Docker Hub link", () => {
  it("links a docker.io repository and refuses anything else", () => {
    expect(dockerHubUrl(SUGGESTED)).toBe("https://hub.docker.com/r/example-user/software-factory-environment");
    expect(dockerHubUrl("ghcr.io/example-user/software-factory-environment")).toBeNull();
    expect(dockerHubUrl("docker.io/Example/repo")).toBeNull();
    expect(dockerHubUrl("docker.io/owner")).toBeNull();
  });
});
