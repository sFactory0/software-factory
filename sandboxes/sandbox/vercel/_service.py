"""Vercel connection: sign in once on the Factory Host for Factory Dashboard and Factory Docs releases."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from sandbox.vercel._client import VercelApi, VercelApiError
from sandbox.vercel._credentials import VercelCredentials
from sandbox.vercel._device import DeviceFlow, Transport, VercelAuthError
from sandbox.vercel._errors import VercelError


class VercelService:
    def __init__(
        self,
        store,
        *,
        transport: Transport | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.store = store
        self.transport = transport
        self.clock = clock
        self.device = DeviceFlow(transport, clock=clock)
        self.credentials = VercelCredentials(self.store, device=self.device, clock=clock)

    # ---- connection and sign-in -------------------------------------------------------------------

    def connection_view(self, attempt_override: dict[str, Any] | None = None) -> dict[str, Any]:
        connection = self.store.connection()
        attempt = attempt_override if attempt_override is not None else self.store.attempt()
        if attempt and attempt.get("expires_at", 0) <= self.clock() and attempt.get("status") in (None, "pending"):
            self.store.clear_attempt()
            attempt = {"status": "expired", "detail": "Sign-in expired. Start again."}
        return {
            "connected": connection is not None,
            "account": None if connection is None else {
                "id": connection["account_id"], "name": connection["account_name"],
                "email": connection["account_email"],
            },
            "team": None if connection is None or not connection["team_id"] else {
                "id": connection["team_id"], "slug": connection["team_slug"], "name": connection["team_name"],
            },
            "teams": [] if connection is None else connection["teams"],
            "attempt": self._public_attempt(attempt),
            "error": None,
        }

    @staticmethod
    def _public_attempt(attempt: dict[str, Any] | None) -> dict[str, Any] | None:
        if not attempt:
            return None
        return {
            "status": attempt.get("status") or "pending",
            "detail": attempt.get("detail") or "",
            "user_code": attempt.get("user_code"),
            "verification_uri": attempt.get("verification_uri"),
            "verification_uri_complete": attempt.get("verification_uri_complete"),
            "expires_at": attempt.get("expires_at"),
        }

    def sign_in_start(self) -> dict[str, Any]:
        live = self.store.attempt()
        if live and live.get("status") == "pending" and live.get("expires_at", 0) > self.clock():
            return self.connection_view(live)
        try:
            started = self.device.start()
        except VercelAuthError as exc:
            raise VercelError(str(exc), status=502, code=exc.code) from None
        started.update(status="pending", detail="Open the Vercel page and enter the code. This page updates automatically.")
        self.store.save_attempt(started, next_poll_at=self.clock() + started["interval"])
        return self.connection_view(started)

    def sign_in_poll(self) -> dict[str, Any]:
        attempt = self.store.attempt()
        if attempt is None:
            return self.connection_view()
        if attempt.get("expires_at", 0) <= self.clock():
            self.store.clear_attempt()
            return self.connection_view({"status": "expired", "detail": "Sign-in expired. Start again."})
        if self.clock() < float(attempt.get("next_poll_at") or 0):
            return self.connection_view(attempt)
        try:
            state, body = self.device.poll(str(attempt["device_code"]))
        except VercelAuthError as exc:
            self.store.clear_attempt()
            raise VercelError(str(exc), status=502, code=exc.code) from None
        if state in ("pending", "slow_down"):
            attempt["status"] = "pending"
            attempt["detail"] = "Waiting for Vercel approval…"
            if state == "slow_down":
                attempt["interval"] = int(attempt.get("interval") or 5) + 5
            self.store.save_attempt(attempt, next_poll_at=self.clock() + int(attempt["interval"]))
            return self.connection_view(attempt)
        if state == "failed":
            attempt.update(status="failed", detail="Vercel approval was denied or expired. Start again.")
            attempt.pop("device_code", None)
            self.store.save_attempt(attempt)
            return self.connection_view(attempt)
        return self._finish_sign_in(body)

    def _finish_sign_in(self, tokens: dict[str, Any]) -> dict[str, Any]:
        token = str(tokens["access_token"])
        expires_at = self.clock() + int(tokens.get("expires_in") or 3600)
        try:
            account = VercelApi(token, team_id=None, transport=self.transport).user()
            teams = VercelApi(token, team_id=None, transport=self.transport).teams()
        except VercelApiError as exc:
            # The token is valid, so keep it and let the card offer a refresh instead of another sign-in.
            self.store.save_connection(
                account_id="", account_name=None, account_email=None, teams=[], team=None,
                access_token=token, refresh_token=tokens.get("refresh_token"), expires_at=expires_at,
            )
            view = self.connection_view()
            view["error"] = str(exc)
            return view
        teams = [self._team_public(team) for team in teams]
        default_team = next((team for team in teams if team.get("id") == account.get("defaultTeamId")), None)
        self.store.save_connection(
            account_id=str(account.get("id") or ""),
            account_name=account.get("name"),
            account_email=account.get("email"),
            teams=teams,
            team=default_team,
            access_token=token,
            refresh_token=tokens.get("refresh_token"),
            expires_at=expires_at,
        )
        return self.connection_view()

    def sign_in_cancel(self) -> dict[str, Any]:
        self.store.clear_attempt()
        return self.connection_view()

    def disconnect(self) -> dict[str, Any]:
        connection = self.store.connection()
        if connection:
            self.device.revoke(connection["access_token"])
        self.store.clear_connection()
        return self.connection_view()

    def refresh_account(self) -> dict[str, Any]:
        connection = self.store.connection()
        if connection is None:
            raise VercelError("Vercel is not connected.", status=401, code="not_connected")
        token = self._access_token()
        connection = self.store.connection() or connection
        try:
            account = VercelApi(token, team_id=None, transport=self.transport).user()
            teams = VercelApi(token, team_id=None, transport=self.transport).teams()
        except VercelApiError as exc:
            raise VercelError(str(exc), status=exc.status or 502) from None
        teams = [self._team_public(team) for team in teams]
        team = next((item for item in teams if item.get("id") == connection["team_id"]), None)
        self.store.save_connection(
            account_id=str(account.get("id") or ""), account_name=account.get("name"),
            account_email=account.get("email"), teams=teams, team=team,
            access_token=token, refresh_token=connection["refresh_token"], expires_at=connection["expires_at"],
        )
        return self.connection_view()

    @staticmethod
    def _team_public(team: dict[str, Any]) -> dict[str, Any]:
        return {"id": str(team.get("id") or ""), "slug": team.get("slug"), "name": team.get("name")}

    def select_team(self, team_id: str | None) -> dict[str, Any]:
        connection = self.store.connection()
        if connection is None:
            raise VercelError("Vercel is not connected.", status=401, code="not_connected")
        team = None if not team_id else next(
            (item for item in connection["teams"] if item.get("id") == team_id), None
        )
        if team_id and team is None:
            raise VercelError("That Vercel team is not one the connected account belongs to.", status=400)
        self.store.set_team(team)
        return self.connection_view()

    # ---- internals --------------------------------------------------------------------------------

    def access_token(self) -> str:
        """The current token for a separate read-only integration; never returned to a browser."""
        return self._access_token()

    def _access_token(self) -> str:
        return self.credentials.access_token()
