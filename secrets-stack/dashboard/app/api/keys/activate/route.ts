import { errorResponse, json, readObject, requireString, sensitiveJson } from "@/lib/http";
import { storeRequest } from "@/lib/store-client";

/** Confirms a generated key by its public recipient. The private key never travels in this request. */
export async function POST(request: Request) {
  try {
    const body = await readObject(request);
    const recipient = requireString(body, "recipient", 200);
    return sensitiveJson(await storeRequest("/api/keys/activate", { method: "POST", body: { recipient } }));
  } catch (error) {
    return errorResponse(error);
  }
}
