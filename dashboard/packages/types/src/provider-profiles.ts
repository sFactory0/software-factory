export type ProviderLoginStatus =
  | "starting"
  | "pending"
  | "saving"
  | "succeeded"
  | "cancelled"
  | "expired"
  | "failed"
  | "unknown";

export interface ProviderLoginAttemptBase {
  id: string;
  status: ProviderLoginStatus;
  started_at: string;
  expires_at: string;
  finished_at: string | null;
  error: string | null;
}

export interface ProviderProfileView<TAttempt extends ProviderLoginAttemptBase = ProviderLoginAttemptBase> {
  profile: "A" | "B" | "C";
  role: string;
  saved_login: boolean;
  state: string;
  owner: string | null;
  /** Set while a launch's reservation is protected from a refresh; the claim can be cleared after this time. */
  clearable_at?: string | null;
  account: string | null;
  last_login_at: string | null;
  attempt: TAttempt | null;
}

export interface ProviderProfilePool<TAttempt extends ProviderLoginAttemptBase = ProviderLoginAttemptBase> {
  modal_profile: string | null;
  environment: string;
  testing: boolean;
  volume_prefix: string;
  profiles: ProviderProfileView<TAttempt>[];
}
