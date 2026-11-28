export type CodexLoginStatus = "starting" | "pending" | "saving" | "succeeded" | "cancelled" | "expired" | "failed" | "unknown";

export interface CodexLoginAttempt {
  id: string;
  status: CodexLoginStatus;
  started_at: string;
  expires_at: string;
  finished_at: string | null;
  verification_url: string | null;
  user_code: string | null;
  error: string | null;
}

export interface CodexProfileView {
  profile: "A" | "B" | "C";
  role: string;
  saved_login: boolean;
  state: string;
  owner: string | null;
  account: string | null;
  last_login_at: string | null;
  attempt: CodexLoginAttempt | null;
}

export interface CodexProfilePool {
  modal_profile: string | null;
  environment: string;
  testing: boolean;
  volume_prefix: string;
  profiles: CodexProfileView[];
}
