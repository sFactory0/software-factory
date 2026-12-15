import { z } from "zod";

/** The providers whose Quota Pings can be switched on or off, in display order. */
export const QUOTA_PING_PROVIDERS = ["codex", "claude", "antigravity", "opencode"] as const;
export type QuotaPingProvider = (typeof QUOTA_PING_PROVIDERS)[number];

/**
 * The Quota Refresher's settings, as the Factory Backend stores them. `interval_minutes` is how
 * often scheduled runs happen; `no_ping` is the daily window (HH:MM, may wrap midnight) in which
 * scheduled runs still check quotas but send no pings.
 */
export const QuotaPolicySchema = z.object({
  ping: z.object({
    antigravity: z.boolean(),
    codex: z.boolean(),
    claude: z.boolean(),
    opencode: z.boolean(),
  }),
  interval_minutes: z.number().int(),
  no_ping: z.object({
    enabled: z.boolean(),
    start: z.string(),
    end: z.string(),
    timezone: z.string(),
  }),
});
export type QuotaPolicy = z.infer<typeof QuotaPolicySchema>;

export interface QuotaWindow {
  remaining_pct: number;
  reset_at: string | null;
}

/** The windows observed for one Sign-in. `monthly` is reported only by OpenCode; older rows lack it. */
export interface QuotaNumbers {
  five_hour: QuotaWindow;
  weekly: QuotaWindow;
  monthly?: QuotaWindow | null;
}

/**
 * Quota observation of one provider Sign-in row. `profile` is the row's saved key: a Provider Account card's id for
 * current rows, or the legacy slot letter or name of older ones.
 */
export interface QuotaSignIn {
  provider: QuotaPingProvider;
  profile: string;
  /** The card's name, when the row was recorded for a Provider Account card. */
  display_name?: string | null;
  /** The Sign-in the check leased, such as "Sign-in 2". Absent on rows recorded before cards carried Sign-ins. */
  sign_in_name?: string | null;
  /** Why no Sign-in could be leased; set when `action` is "skipped". */
  skip_reason?: string | null;
  checked_at: string | null;
  quota: QuotaNumbers | null;
  last_ping_at: string | null;
  reset_pending?: boolean;
  action: string;
  error: string | null;
}

export interface QuotaRun {
  id: string;
  source: "cron" | "manual" | "check";
  started_at: string;
  finished_at: string | null;
  status: string;
  profiles: QuotaSignIn[];
  error: string | null;
}

/** One saved change of the Quota Refresher settings; `summary` says what changed. */
export interface QuotaSettingChange {
  changed_at: string;
  summary: string;
}

export interface QuotaState {
  policy: QuotaPolicy;
  /** When the last scheduled run was claimed, and when the next one is due; null before the first. */
  last_scheduled_at: string | null;
  next_scheduled_at: string | null;
  active_run: QuotaRun | null;
  last_run: QuotaRun | null;
  profiles: QuotaSignIn[];
  history: QuotaRun[];
  history_page: number;
  history_page_size: number;
  history_total: number;
  settings_history: QuotaSettingChange[];
}
