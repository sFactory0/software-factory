import { errorResponse, json, optionalRevision, readObject, requireString, revisionFromQuery } from "@/lib/http";
import { InputError } from "@/lib/names";
import { recordName, repositoryId, variableName } from "@/lib/names";
import { storeRequest } from "@/lib/store-client";

type Params = { params: Promise<{ owner: string; repo: string; name: string; variable: string }> };

async function target(params: Params["params"]) {
  const { owner, repo, name, variable } = await params;
  repositoryId(owner, repo);
  return `/api/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/env/${recordName(name)}/variables/${variableName(variable)}`;
}

/** Sets one variable. The Store API rewrites only that line; the dashboard never receives the file. */
export async function PUT(request: Request, context: Params) {
  try {
    const body = await readObject(request);
    const value = requireString(body, "value", 8192);
    const expectedRevision = optionalRevision(body, "expected_revision");
    if (expectedRevision === null) {
      return errorResponse(new InputError("expected_revision is required to edit a variable."));
    }
    return json(await storeRequest(await target(context.params), { method: "PUT", body: { value, expected_revision: expectedRevision } }));
  } catch (error) {
    return errorResponse(error);
  }
}

export async function DELETE(request: Request, context: Params) {
  try {
    const expectedRevision = revisionFromQuery(request);
    return json(await storeRequest(await target(context.params), { method: "DELETE", query: { expected_revision: expectedRevision } }));
  } catch (error) {
    return errorResponse(error);
  }
}
