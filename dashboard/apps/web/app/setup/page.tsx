import { Suspense } from "react";
import { SetupPage } from "@/components/setup/setup-page";

/** First-run onboarding. Providers reads search params, so the client page sits behind Suspense like Settings. */
export default function SetupRoute() {
  return (
    <Suspense fallback={<p role="status" className="text-sm text-muted">Loading setup…</p>}>
      <SetupPage />
    </Suspense>
  );
}
