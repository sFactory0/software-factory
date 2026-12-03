import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { AntigravitySignInsSchema, type AntigravitySignIn } from "@dashboard/types";
import { AntigravitySignInCard, antigravityRankLabel } from "@/components/antigravity-sign-in-card";

vi.mock("@/components/search-query", () => ({ useSearchQuery: () => ({ searchQuery: "" }) }));
import { AntigravitySignInsPage } from "@/components/antigravity-sign-ins-page";

const signIn: AntigravitySignIn = {
  id: "sign-in-id", name: "Personal", instance_id: "antigravity", email: "me@example.invalid",
  signed_in: true, sign_in_required: false, attempt: null,
};

function card(overrides: Partial<AntigravitySignIn> = {}, props: { rank?: string; isPrimary?: boolean } = {}) {
  return renderToStaticMarkup(createElement(AntigravitySignInCard, {
    signIn: { ...signIn, ...overrides }, busy: false, now: 0, act: async () => true, ...props,
  }));
}

describe("Antigravity Sign-in management", () => {
  it("has a shared Sign-in page without Modal Profile controls", () => {
    const html = renderToStaticMarkup(createElement(AntigravitySignInsPage));
    expect(html).toContain("Antigravity Sign-ins");
    expect(html).toContain("Sign-in name");
    expect(html).toContain("Add sign-in");
    expect(html).toContain("Loading Antigravity Sign-ins");
    expect(html).toContain("across all Modal Profiles");
    expect(html).not.toContain("Add account");
    expect(html).not.toContain("Antigravity Profiles");
    expect(html).not.toContain("<select");
  });

  it("shows saved identity, Sign-in actions, and reauthentication without A/B/C slots", () => {
    expect(card()).toContain("me@example.invalid");
    expect(card()).toContain("Sign in again");
    expect(card()).toContain("Rename");
    expect(card()).toContain("Remove");
    expect(card({}, { rank: "Primary", isPrimary: true })).toContain("Primary");
    expect(card({}, { rank: "Primary", isPrimary: true })).not.toContain("Set primary");
    const secondary = card({}, { rank: "Secondary", isPrimary: false });
    expect(secondary).toContain("Secondary");
    expect(secondary).toContain("Set primary");
    expect(antigravityRankLabel(0)).toBe("Primary");
    expect(antigravityRankLabel(1)).toBe("Secondary");
    expect(antigravityRankLabel(2)).toBe("Tertiary");
    expect(antigravityRankLabel(3)).toBe("Account 4");
    expect(card({ signed_in: false, sign_in_required: true })).toContain("Sign-in required");
    expect(card({ signed_in: false, sign_in_required: false })).toContain("Sign in with Google");
  });

  it("shows the browser-and-paste flow and lets a saved login coexist with a pending replacement", () => {
    const html = card({ attempt: {
      id: "attempt-id", status: "waiting", authorization_url: "https://accounts.google.com/o/oauth2/auth",
      expires_at: 900, error: null,
    } });
    expect(html).toContain("Signed in");
    expect(html).toContain("Open Google sign-in");
    expect(html).toContain("Authorization code or final browser URL");
    expect(html).toContain('autoComplete="off"');
    expect(html).toContain("Cancel login");
    expect(html).toContain("15:00 remaining");
  });

  it("reads the wire `accounts` list and requires a known attempt lifecycle", () => {
    expect(AntigravitySignInsSchema.parse({ accounts: [signIn] }).accounts).toHaveLength(1);
    expect(AntigravitySignInsSchema.safeParse({ accounts: [{ ...signIn, attempt: { status: "unrecognized" } }] }).success).toBe(false);
  });
});
