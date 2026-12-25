import { describe, expect, it } from "vitest";
import { basicHeader, constantTimeEqual, isAuthorized, parseBasic } from "@/lib/basic-auth";

describe("Basic credentials", () => {
  it("reads the user and password, keeping colons in the password", () => {
    const header = `Basic ${btoa("admin:pass:with:colons")}`;
    expect(parseBasic(header)).toEqual({ user: "admin", pass: "pass:with:colons" });
  });

  it("refuses a header that is not Basic, is not base64, or has no separator", () => {
    expect(parseBasic(null)).toBeNull();
    expect(parseBasic("Bearer abc")).toBeNull();
    expect(parseBasic("Basic !!!not-base64")).toBeNull();
    expect(parseBasic(`Basic ${btoa("no-separator")}`)).toBeNull();
  });

  it("accepts only the configured user and password", () => {
    const good = `Basic ${btoa("admin:correct")}`;
    expect(isAuthorized(good, "admin", "correct")).toBe(true);
    expect(isAuthorized(`Basic ${btoa("admin:wrong")}`, "admin", "correct")).toBe(false);
    expect(isAuthorized(`Basic ${btoa("root:correct")}`, "admin", "correct")).toBe(false);
    expect(isAuthorized(null, "admin", "correct")).toBe(false);
  });

  it("round-trips a non-ASCII password through the server-side header", () => {
    const header = basicHeader("admin", "pässwörd-ß");
    expect(parseBasic(header)).toEqual({ user: "admin", pass: "pässwörd-ß" });
  });

  it("compares lengths and bytes without stopping at the first difference", () => {
    expect(constantTimeEqual("abc", "abc")).toBe(true);
    expect(constantTimeEqual("abc", "abd")).toBe(false);
    expect(constantTimeEqual("abc", "abcd")).toBe(false);
    expect(constantTimeEqual("", "")).toBe(true);
  });
});
