"""Synthetic OpenCode Go endpoints for quota tests: nothing here reaches the network."""

import httpx

from sandbox.quotas import _opencode

KEY = "sk-live-0123456789abcd"
USAGE_URL = _opencode.USAGE_URL
CHAT_URL = _opencode.CHAT_URL


def window(percent, resets_at=None, status="ok"):
    item = {"status": status, "percent": percent}
    if resets_at is not None:
        item["resetsAt"] = resets_at
    return item


def usage_body(rolling=0, weekly=10, monthly=20, resets=None):
    """A documented usage body; the three arguments are percentages used, `resets` maps a window name to its resetsAt."""
    resets = resets or {}
    return {"usage": {"rolling": window(rolling, resets.get("rolling")), "weekly": window(weekly, resets.get("weekly")),
                      "monthly": window(monthly, resets.get("monthly"))}}


def transport(handler):
    return httpx.MockTransport(handler)


def account(handler):
    return _opencode.OpenCodeAccount(KEY, transport=transport(handler))


class FakeOpenCode:
    """Scripted usage and chat endpoints; `after_ping` may change `usage` once a completion has been accepted."""

    def __init__(self):
        self.usage = usage_body()
        self.usage_status = 200
        self.chat_status = 200
        self.after_ping = None
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        url = str(request.url)
        if url == USAGE_URL and request.method == "GET":
            return httpx.Response(self.usage_status, json=self.usage if self.usage_status == 200 else {"error": KEY})
        if url == CHAT_URL and request.method == "POST":
            if self.chat_status < 300 and self.after_ping:
                self.after_ping(self)
            return httpx.Response(self.chat_status, json={"choices": []} if self.chat_status < 300 else {"error": KEY})
        return httpx.Response(404)

    @property
    def pings(self):
        return [request for request in self.requests if str(request.url) == CHAT_URL]
