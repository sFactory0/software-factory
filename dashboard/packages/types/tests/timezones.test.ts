import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { FACTORY_DEFAULT_TIMEZONE, FACTORY_TIMEZONES, TimezonesSchema } from "../src/index";

describe("factory timezone facts", () => {
  it("parses FACTORY_DEFAULT_TIMEZONE cleanly from timezones.json", () => {
    const raw = JSON.parse(readFileSync(new URL("../src/timezones.json", import.meta.url), "utf8")) as {
      factory_default_timezone: string;
    };
    expect(FACTORY_TIMEZONES).toEqual(raw);
    expect(FACTORY_DEFAULT_TIMEZONE).toBe(raw.factory_default_timezone);
    expect(() => new Intl.DateTimeFormat("en-US", { timeZone: FACTORY_DEFAULT_TIMEZONE })).not.toThrow();
  });

  it("rejects missing or empty timezone declarations", () => {
    expect(TimezonesSchema.safeParse({}).success).toBe(false);
    expect(TimezonesSchema.safeParse({ factory_default_timezone: "" }).success).toBe(false);
  });
});
