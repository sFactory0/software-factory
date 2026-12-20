import { z } from "zod";
import raw from "./timezones.json";

export const TimezonesSchema = z.object({
  factory_default_timezone: z.string().min(1),
});

export type FactoryTimezones = z.infer<typeof TimezonesSchema>;

/**
 * Default timezone facts pinned to the backend constants by `test_default_timezone_pins.py` (ADR 0148).
 */
export const FACTORY_TIMEZONES: FactoryTimezones = TimezonesSchema.parse(raw);

export const FACTORY_DEFAULT_TIMEZONE = FACTORY_TIMEZONES.factory_default_timezone;
