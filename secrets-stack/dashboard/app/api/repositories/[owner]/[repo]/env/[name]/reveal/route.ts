import { errorResponse, readObject, requireString, sensitiveJson } from "@/lib/http";
import { recordName, repositoryId, variableName } from "@/lib/names";
import { storeRequest } from "@/lib/store-client";

type Params = { params: Promise<{ owner: string; repo: string; name: string }> };

/** Reveals one value. The response carries the value, so it is no-store, and the Store API logs the reveal by name. */
export async function POST(request: Request, context: Params) {
  try {
    const { owner, repo, name } = await context.params;
    const body = await readObject(request);
    const variable = variableName(requireString(body, "name", 256));
    repositoryId(owner, repo);
    const path = `/api/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/env/${recordName(name)}/reveal`;
    return sensitiveJson(await storeRequest(path, { method: "POST", body: { name: variable } }));
  } catch (error) {
    return errorResponse(error);
  }
}
