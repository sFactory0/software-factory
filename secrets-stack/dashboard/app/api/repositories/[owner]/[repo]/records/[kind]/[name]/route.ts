import { errorResponse, json, readObject, optionalRevision, requireString, revisionFromQuery, sensitiveJson } from "@/lib/http";
import { recordKind, recordName, repositoryId } from "@/lib/names";
import { storeRequest } from "@/lib/store-client";

type Params = { params: Promise<{ owner: string; repo: string; kind: string; name: string }> };

async function target(params: Params["params"]) {
  const { owner, repo, kind, name } = await params;
  repositoryId(owner, repo);
  return `/api/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/records/${recordKind(kind)}/${recordName(name)}`;
}

/** Text kinds only: the Store API refuses env and file content, which is never shown whole. */
export async function GET(_request: Request, context: Params) {
  try {
    return sensitiveJson(await storeRequest(await target(context.params)));
  } catch (error) {
    return errorResponse(error);
  }
}

export async function PUT(request: Request, context: Params) {
  try {
    const body = await readObject(request);
    const content = requireString(body, "content", 262144);
    const expectedRevision = optionalRevision(body, "expected_revision");
    return json(
      await storeRequest(await target(context.params), { method: "PUT", body: { content, expected_revision: expectedRevision } }),
    );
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
