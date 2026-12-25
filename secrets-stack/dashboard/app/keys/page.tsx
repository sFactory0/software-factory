import { BackupButton } from "@/components/backup-button";
import { KeyPanel } from "@/components/key-panel";
import { pageError } from "@/lib/describe";
import { storeRequest } from "@/lib/store-client";

export const dynamic = "force-dynamic";

export default async function KeysPage() {
  let activeKey: boolean | null = null;
  let error: string | null = null;
  try {
    activeKey = (await storeRequest<{ active_key: boolean }>("/health")).active_key;
  } catch (caught) {
    error = pageError(caught);
  }

  return (
    <section>
      <h1>Age key</h1>
      <p className="meta">
        Every record is encrypted to this key. Rotation re-encrypts all of them, and an interrupted rotation is
        recovered with the key you copied.
      </p>
      <BackupButton />
      {error ? <p role="alert" className="error">{error}</p> : null}
      {activeKey !== null ? <KeyPanel activeKey={activeKey} /> : null}
    </section>
  );
}
