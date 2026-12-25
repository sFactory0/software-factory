import { errorResponse, sensitiveJson } from "@/lib/http";
import { storeRequest, storeSettings } from "@/lib/store-client";

/**
 * Mints a backup grant and returns the URL that downloads the archive directly from the host, so the
 * archive never passes through this function (ADR 0199 decision 4).
 */
export async function POST() {
  try {
    const settings = storeSettings();
    const grant = await storeRequest<{ grant: string; expires_in_seconds: number }>("/api/backup-grant", { method: "POST" });
    const url = `${settings.publicOrigin}/api/backup?grant=${encodeURIComponent(grant.grant)}`;
    return sensitiveJson({ url, expires_in_seconds: grant.expires_in_seconds });
  } catch (error) {
    return errorResponse(error);
  }
}
