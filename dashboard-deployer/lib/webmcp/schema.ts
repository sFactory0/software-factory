import { z } from "zod";

export const DeploymentTargetSchema = z.enum(["dashboard", "resources", "docs", "staging"]);

export const GetDeploymentInputSchema = z.strictObject({
  target: DeploymentTargetSchema,
  deploy_id: z.string().trim().min(1).max(200).optional(),
  include_logs: z.boolean().optional().default(false),
  log_tail: z.number().int().min(1).max(200).optional().default(40),
});

export type GetDeploymentInput = z.infer<typeof GetDeploymentInputSchema>;

export const EmptyInputSchema = z.strictObject({});

function toInputJsonSchema(schema: z.ZodType): Record<string, unknown> {
  const json = z.toJSONSchema(schema, { io: "input" }) as Record<string, unknown>;
  delete json.$schema;
  return json;
}

export const GET_DEPLOYMENT_STATUS_INPUT_SCHEMA = toInputJsonSchema(EmptyInputSchema);
export const GET_DEPLOYMENT_INPUT_SCHEMA = toInputJsonSchema(GetDeploymentInputSchema);
export const GET_COMMIT_COMPARISON_INPUT_SCHEMA = toInputJsonSchema(EmptyInputSchema);
