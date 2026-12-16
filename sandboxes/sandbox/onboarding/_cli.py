"""`modal-sandbox onboard` local Official Release onboarding server."""

from __future__ import annotations

import argparse
import threading
import webbrowser

from ._service import OnboardingService
from ._web import create_onboarding_app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="modal-sandbox onboard",
        description="Open the pre-dashboard Official Release onboarding wizard on this computer.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Local bind address (default 127.0.0.1).")
    parser.add_argument("--port", type=int, default=8777, help="Local port (default 8777; 0 chooses a free port).")
    parser.add_argument("--no-open", action="store_true", help="Do not open a browser window.")
    args = parser.parse_args(argv)
    if args.host not in {"127.0.0.1", "localhost", "::1"}:
        parser.error("The onboarding wizard only binds to loopback (127.0.0.1/localhost/::1).")
    try:
        import uvicorn
    except ImportError:
        parser.error("uvicorn is required to run the onboarding wizard.")
    app = create_onboarding_app(OnboardingService())
    config = uvicorn.Config(app, host=args.host, port=args.port, log_level="warning")
    server = uvicorn.Server(config)
    if not args.no_open:
        def open_when_bound() -> None:
            for _ in range(100):
                if server.started:
                    break
                threading.Event().wait(0.05)
            port = server.servers[0].sockets[0].getsockname()[1] if server.servers and server.servers[0].sockets else args.port
            host = "127.0.0.1" if args.host in {"::1", "localhost"} else args.host
            webbrowser.open(f"http://{host}:{port}/")
        threading.Thread(target=open_when_bound, daemon=True).start()
    server.run()
    return 0
