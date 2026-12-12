"use client";

import { useState } from "react";
import { ClipboardCheck, Copy, ExternalLink } from "lucide-react";
import { quietButton } from "./connection-fields";

const TAILSCALE_ACLS = "https://console.tailscale.com/admin/acls";

const POLICY_EXAMPLE = `{
  "tagOwners": {
    "tag:factory-host": ["autogroup:admin"],
    "tag:trusted-device": ["autogroup:admin"]
  },
  "grants": [
    { "src": ["tag:factory-host"], "dst": ["tag:trusted-device"], "ip": ["tcp:3775"] },
    { "src": ["autogroup:member"], "dst": ["tag:trusted-device"], "ip": ["tcp:3775"] },
    { "src": ["tag:trusted-device"], "dst": ["tag:factory-host"], "ip": ["tcp:22"] }
  ],
  "ssh": [
    { "action": "accept", "src": ["tag:factory-host"], "dst": ["tag:trusted-device"], "users": ["autogroup:nonroot"] }
  ]
}`;

/** A copyable scoped-grant policy that keeps the Factory Host away from personal devices. */
export function TailscalePolicyExample() {
  const [copied, setCopied] = useState(false);
  return (
    <details className="rounded-lg border border-hairline bg-canvas p-3">
      <summary className="cursor-pointer text-sm font-semibold text-ink">Recommended tailnet policy</summary>
      <p className="mt-2 text-xs text-muted">
        Replace the default allow-all ACL with these grants. The Factory Host can then reach only
        <span className="font-mono"> tag:trusted-device</span> on the T3 origin port, and use Tailscale SSH to run T3
        Code&apos;s pairing command as a non-root user. The member grant lets your own tailnet devices open a Trusted
        Device&apos;s T3Code link on the same port; the link&apos;s single-use token is still required, and you can
        narrow the source to a group. Tag each device you connect as{" "}
        <span className="font-mono">tag:trusted-device</span>, enable Tailscale SSH with{" "}
        <span className="font-mono">tailscale set --ssh</span>, and replace{" "}
        <span className="font-mono">autogroup:nonroot</span> with the T3 user for a tighter policy. Personal devices such
        as phones stay user-owned and are not in that tag, so the Factory Host cannot reach them. Change{" "}
        <span className="font-mono">3775</span> to the port in your devices&apos; T3 Pairing URLs.
      </p>
      <pre className="mt-2 overflow-x-auto rounded-lg bg-surface-soft p-3 text-xs text-ink"><code>{POLICY_EXAMPLE}</code></pre>
      <div className="mt-2 flex flex-wrap gap-2">
        <button
          type="button"
          id="settings-tailscale-copy-policy"
          className={quietButton}
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(POLICY_EXAMPLE);
              setCopied(true);
            } catch {
              setCopied(false);
            }
          }}
        >
          {copied ? <ClipboardCheck className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
          {copied ? "Copied" : "Copy policy"}
        </button>
        <a className={quietButton} href={TAILSCALE_ACLS} target="_blank" rel="noreferrer">
          <ExternalLink className="h-4 w-4" /> Open access controls
        </a>
      </div>
    </details>
  );
}
