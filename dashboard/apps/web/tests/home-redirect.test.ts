import { describe, expect, it } from "vitest";
import Home from "@/app/page";

/** The digest Next.js attaches to the error `redirect()` throws: `NEXT_REDIRECT;<type>;<url>;<status>;`. */
function redirectDigest(render: () => unknown): string | undefined {
  try {
    render();
  } catch (err) {
    return (err as { digest?: string }).digest;
  }
  return undefined;
}

describe("the Factory Dashboard landing route", () => {
  it("redirects / to the Sandboxes page, because the Builder that used to live there is retired (ADR 0239)", () => {
    expect(redirectDigest(() => Home())).toMatch(/^NEXT_REDIRECT;(replace|push);\/sandboxes;\d+;$/);
  });
});
