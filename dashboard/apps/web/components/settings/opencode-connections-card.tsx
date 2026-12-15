"use client";

import Link from "next/link";
import { OPENCODE_CONSOLE_URL, providerTabHref } from "@/lib/provider-links";
import { ConnectionCard, SecretField, quietButton } from "./connection-fields";
import { Context7Connect } from "./context7-connect";

const EXA_KEYS_URL = "https://dashboard.exa.ai/api-keys";
const CONTEXT7_KEYS_URL = "https://context7.com/dashboard";

/**
 * The OpenCode-family credentials in one place (ADR 0126 amendment): the Exa web-search and Context7 keys Host
 * Configuration stores. The OpenCode Go key is a Sign-in, so it is managed in Providers, beside the other Sign-ins.
 */
export function OpenCodeConnectionsCard() {
  return (
    <ConnectionCard
      id="settings-opencode"
      title="OpenCode, Exa, and Context7"
      description="One host-wide credential for each service. New sandboxes and snapshot restores receive the current value; removing one clears a captured copy."
    >
      <div id="settings-opencode-go" className="space-y-2 scroll-mt-4">
        <p className="text-sm text-muted">
          The OpenCode Go key is a Sign-in. Save it in{" "}
          <Link href={providerTabHref("opencode")} className="text-primary hover:underline">
            Providers → OpenCode
          </Link>
          .
        </p>
        <a className={quietButton} href={OPENCODE_CONSOLE_URL} target="_blank" rel="noreferrer">
          Open the OpenCode console
        </a>
      </div>
      <div id="settings-exa" className="space-y-2 scroll-mt-4">
        <SecretField
          itemKey="exa_api_key"
          label="Exa API key"
          help="OpenCode's native web search uses this key. Create one in the Exa dashboard, then paste it here."
          placeholder="Paste the Exa API key"
        />
        <a className={quietButton} href={EXA_KEYS_URL} target="_blank" rel="noreferrer">
          Open Exa API keys
        </a>
      </div>
      <div id="settings-context7" className="space-y-2 scroll-mt-4">
        <Context7Connect />
        <SecretField
          itemKey="context7_api_key"
          label="Context7 API key"
          help="The Context7 MCP server uses this key for documentation lookups. Connect with the device flow above, or paste a key created in the Context7 dashboard."
          placeholder="Paste the Context7 API key"
        />
        <a className={quietButton} href={CONTEXT7_KEYS_URL} target="_blank" rel="noreferrer">
          Open Context7 dashboard
        </a>
      </div>
    </ConnectionCard>
  );
}
