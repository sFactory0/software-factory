export interface QuotaWindow {
  remaining_pct: number;
  reset_at: string | null;
}

export interface QuotaProfile {
  provider: "antigravity" | "codex";
  profile: string;
  checked_at: string | null;
  quota: { five_hour: QuotaWindow; weekly: QuotaWindow } | null;
  last_ping_at: string | null;
  action: string;
  error: string | null;
}

export interface QuotaRun {
  id: string;
  source: "cron" | "manual" | "check";
  started_at: string;
  finished_at: string | null;
  status: string;
  profiles: QuotaProfile[];
  error: string | null;
}

export interface QuotaState {
  enabled: boolean;
  active_run: QuotaRun | null;
  last_run: QuotaRun | null;
  profiles: QuotaProfile[];
  history: QuotaRun[];
}
