import { z } from "zod";

export const IssueFieldsSchema = z.object({
  repo: z.string(),
  kind: z.enum(["auto", "bug", "feature"]),
  raw_text: z.string(),
  title: z.string(),
  body: z.string(),
  answers: z.string(),
  acknowledge_unknowns: z.boolean(),
});
export type IssueFields = z.infer<typeof IssueFieldsSchema>;

export const IssueDraftSchema = IssueFieldsSchema.extend({
  id: z.string(), version: z.number().int(),
  status: z.enum(["draft", "publishing", "unknown", "published", "discarded"]),
  improved: z.boolean(), questions: z.array(z.string()),
  model: z.string(), template: z.string(), updated_at: z.string(),
  attempt_id: z.string().nullable(), issue_url: z.string().nullable(),
  issue_number: z.number().int().nullable(), error: z.string().nullable(),
});
export type IssueDraft = z.infer<typeof IssueDraftSchema>;

export function issueFields(draft: IssueFields): IssueFields {
  return IssueFieldsSchema.parse(draft);
}

export function issuePublicationBody(draft: IssueDraft, fields: IssueFields): string {
  let body = fields.body.trimEnd();
  if (fields.acknowledge_unknowns && draft.questions.length) {
    body += "\n\n## Unresolved information\n" + draft.questions.map(
      (q) => `- Unknown / not confirmed: ${q}`,
    ).join("\n");
  }
  return body + `\n\n<!-- software-factory-issue-draft:${draft.id} -->`;
}
