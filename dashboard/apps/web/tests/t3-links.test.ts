import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { HostT3LinksModal } from "@/components/modals/host-t3-links-modal";
import { T3LinksModal } from "@/components/modals/t3-links-modal";
import { EMPTY_T3_CONNECT } from "@/lib/t3-connect";
import {
  appendGeneratedT3Link,
  buildHostT3LinksPath,
  buildSandboxT3LinksPath,
  seedInitialT3Links,
} from "@/lib/t3-links";

describe("T3 pairing links modal helpers and rendering", () => {
  it("builds sandbox t3-links paths and seeds only tokenized pairing URLs", () => {
    expect(buildSandboxT3LinksPath("sb-1", "team a")).toBe(
      "/api/sandboxes/sb-1/t3-links?profile=team%20a",
    );
    expect(buildSandboxT3LinksPath("sb-1", null)).toBe(
      "/api/sandboxes/sb-1/t3-links",
    );

    expect(seedInitialT3Links(null)).toEqual([]);
    expect(seedInitialT3Links("https://t3.modal.host")).toEqual([]);
    expect(
      seedInitialT3Links("https://t3.modal.host/pair#token=ABC123"),
    ).toEqual([
      {
        url: "https://t3.modal.host/pair#token=ABC123",
        status: "active",
      },
    ]);
  });

  it("appends newly generated links at the end without duplicates", () => {
    const initial = [
      { id: "1", url: "https://t3.modal.host/pair#token=AAA", status: "used" as const },
      { id: "2", url: "https://t3.modal.host/pair#token=BBB", status: "active" as const },
    ];
    const appended = appendGeneratedT3Link(initial, {
      id: "3",
      url: "https://t3.modal.host/pair#token=CCC",
      status: "active",
    });
    expect(appended.map((l) => l.id)).toEqual(["1", "2", "3"]);

    const deduped = appendGeneratedT3Link(appended, {
      id: "2",
      url: "https://t3.modal.host/pair#token=BBB",
      status: "active",
    });
    expect(deduped.map((l) => l.id)).toEqual(["1", "3", "2"]);
  });

  it("renders T3LinksModal with plain non-clickable seeded URL, Copy button, and Generate button", () => {
    const html = renderToStaticMarkup(
      createElement(T3LinksModal, {
        target: {
          id: "sb-1",
          name: "my-sandbox",
          running: true,
          profile: "work",
          t3_pair_url: "https://t3.modal.host/pair#token=SEED123",
        },
        onClose: () => {},
        onToast: () => {},
        t3Connect: EMPTY_T3_CONNECT,
        t3ConnectFetchError: null,
        t3ConnectBusy: false,
        t3ConnectBusyLinks: [],
        onLogin: () => {},
        onCancelLogin: () => {},
        onDisconnect: () => {},
        onSetConnected: () => {},
      }),
    );

    expect(html).toContain("T3Code Pairing Links");
    expect(html).toContain("https://t3.modal.host/pair#token=SEED123");
    expect(html).not.toContain("<a ");
    expect(html).toContain("Copy");
    expect(html).toContain("Generate");
  });

  it("builds the Factory Host t3-links path and renders its modal", () => {
    expect(buildHostT3LinksPath()).toBe("/api/host/t3-links");

    const html = renderToStaticMarkup(
      createElement(HostT3LinksModal, {
        open: true,
        onClose: () => {},
        onToast: () => {},
      }),
    );

    expect(html).toContain("Factory Host T3Code Links");
    expect(html).not.toContain("<a ");
    expect(html).toContain("Generate");
  });

});
