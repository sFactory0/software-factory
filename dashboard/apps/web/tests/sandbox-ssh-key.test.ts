import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { PrivateKeyReveal } from "@/components/settings/sandbox-ssh-key";

const PRIVATE_KEY = "-----BEGIN OPENSSH PRIVATE KEY-----\ntest-private-key-material\n-----END OPENSSH PRIVATE KEY-----\n";

describe("sandbox SSH private-key reveal", () => {
  it("shows the one-time key in a read-only dialog with copy, download and close actions", () => {
    const html = renderToStaticMarkup(createElement(PrivateKeyReveal, { privateKey: PRIVATE_KEY, onClose: () => undefined }));
    expect(html).toContain('role="dialog"');
    expect(html).toContain("shown only once");
    expect(html).toContain("cannot be retrieved again");
    expect(html).toMatch(/<textarea[^>]*id="settings-host-ssh-private-key"[^>]*>-----BEGIN OPENSSH PRIVATE KEY-----/);
    expect(html).toContain("readOnly");
    expect(html).toContain('id="settings-host-ssh-private-key-copy"');
    expect(html).toContain('id="settings-host-ssh-private-key-download"');
    expect(html).toContain('id="settings-host-ssh-private-key-close"');
  });
});
