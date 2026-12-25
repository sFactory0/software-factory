import { errorResponse, sensitiveJson } from "@/lib/http";
import { storeRequest } from "@/lib/store-client";

/** Generates a key. The response carries the new private key once, so it is no-store. */
export async function POST() {
  try {
    return sensitiveJson(await storeRequest("/api/keys/pending", { method: "POST" }));
  } catch (error) {
    return errorResponse(error);
  }
}
