"""VPS wall-clock scheduler; provider credentials stay on Factory Backend."""

import base64
import os
import time
import urllib.error
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def refresh() -> None:
    origin = os.environ["SANDBOX_CONTROL_PLANE_URL"].rstrip("/")
    if not (origin.startswith("https://") or origin.startswith("http://factory-backend:")):
        raise ValueError("Quota scheduler requires an HTTPS or factory-backend control plane origin")
    credentials = f"{os.environ['WEB_UI_USERNAME']}:{os.environ['WEB_UI_PASSWORD']}"
    request = urllib.request.Request(
        origin + "/api/quotas/refresh",
        data=b'{"source":"cron"}',
        headers={"Content-Type": "application/json",
                 "Authorization": "Basic " + base64.b64encode(credentials.encode()).decode()},
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=60) as response:
            print(f"Quota refresher dispatched: HTTP {response.status}", flush=True)
    except urllib.error.HTTPError as exc:
        print(f"Quota refresher dispatch rejected: HTTP {exc.code}", flush=True)
    except (urllib.error.URLError, TimeoutError):
        print("Quota refresher dispatch failed: connection error or timeout", flush=True)


if __name__ == "__main__":
    while True:
        time.sleep(max(1, 1800 - time.time() % 1800))
        refresh()
