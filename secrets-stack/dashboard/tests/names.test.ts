import { describe, expect, it } from "vitest";
import { InputError, recordKind, recordName, repositoryId, variableName } from "@/lib/names";

describe("names the dashboard accepts", () => {
  it("builds owner/repo and refuses dot segments and separators", () => {
    expect(repositoryId("acme", "app.web-2")).toBe("acme/app.web-2");
    expect(() => repositoryId("acme", "..")).toThrow(InputError);
    expect(() => repositoryId("acme", "a/b")).toThrow(InputError);
    expect(() => repositoryId("", "app")).toThrow(InputError);
  });

  it("checks record names, kinds and variable names", () => {
    expect(recordName("default.env")).toBe("default.env");
    expect(() => recordName("../etc")).toThrow(InputError);
    expect(recordKind("prompt")).toBe("prompt");
    expect(() => recordKind("secret")).toThrow(InputError);
    expect(variableName("TOKEN_2")).toBe("TOKEN_2");
    expect(() => variableName("1BAD")).toThrow(InputError);
    expect(() => variableName("has-dash")).toThrow(InputError);
  });
});
