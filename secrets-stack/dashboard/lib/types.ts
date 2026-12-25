/** The Secrets Store API's responses, as the dashboard reads them. Field names follow the host API. */

export type RecordSummary = {
  kind: string;
  name: string;
  revision: number;
  updated_at: string;
  variables?: string[];
};

export type RecordsResponse = { repository: string; records: RecordSummary[] };

export type TextRecordResponse = { kind: string; name: string; revision: number; content: string };

export type RepositorySummary = { repository: string; counts: Record<string, number> };

export type ChangeEntry = {
  id: number;
  repository: string;
  kind: string;
  name: string;
  action: string;
  actor: string;
  at: string;
  detail: string;
};

export type PendingKey = { recipient: string; private_key: string; expires_in_seconds: number };
