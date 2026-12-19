/**
 * Shown in Settings → Providers in a Local Factory (ADR 0131, decision 6): Sign-in status is read locally inside each
 * sandbox, so no public HTTPS status endpoint is required.
 */
export function LocalFactoryStatusNotice() {
  return (
    <p
      id="local-factory-status-notice"
      role="note"
      className="rounded-lg border border-hairline bg-canvas px-3 py-2 text-xs sm:text-sm text-muted"
    >
      This is a Local Factory. Inside a sandbox, <code>codexprofile status</code> and <code>claudeprofile status</code>{" "}
      report local authentication without a Factory Backend status endpoint. Sign-in leases and everything else here
      work against localhost.
    </p>
  );
}
