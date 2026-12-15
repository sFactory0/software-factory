"""Google identity and refresh requests with bounded, secret-free errors."""

import httpx

from ._models import Credentials, now

TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"


class AuthenticationRequired(ValueError):
    pass


def identity(access_token: str) -> tuple[str, str]:
    try:
        with httpx.Client(timeout=15) as client:
            response = client.get(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
            if response.status_code == 401:
                raise AuthenticationRequired("Antigravity sign-in is required.")
            response.raise_for_status()
            raw = response.json()
        subject, email = raw.get("sub") or raw.get("id"), raw.get("email")
        if not isinstance(subject, str) or not subject or not isinstance(email, str) or not email:
            raise ValueError
        if raw.get("verified_email", raw.get("email_verified")) is not True:
            raise ValueError
        return subject, email
    except AuthenticationRequired:
        raise
    except (httpx.HTTPError, ValueError, TypeError):
        raise ValueError("Google account identity could not be verified. Retry sign-in.") from None


def refresh(credentials: Credentials) -> Credentials:
    if not credentials.client_id or not credentials.client_secret:
        raise ValueError("Antigravity OAuth client credentials are not configured on the Factory Host.")
    try:
        with httpx.Client(timeout=15) as client:
            response = client.post(TOKEN_URL, data={
                "grant_type": "refresh_token", "client_id": credentials.client_id,
                "client_secret": credentials.client_secret, "refresh_token": credentials.refresh_token,
            })
            raw = response.json()
            if raw.get("error") in {"invalid_grant", "invalid_token"}:
                raise AuthenticationRequired("Antigravity sign-in is required. Sign in again from Settings → Providers.")
            response.raise_for_status()
        access = raw["access_token"]
        expires = float(raw["expires_in"])
        replacement = raw.get("refresh_token") or credentials.refresh_token
        if not isinstance(access, str) or not access or not isinstance(replacement, str) or expires <= 0:
            raise ValueError
        return credentials.model_copy(update={
            "access_token": access, "refresh_token": replacement, "expires_at": now() + expires,
        })
    except AuthenticationRequired:
        raise
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise ValueError("Antigravity token refresh is temporarily unavailable.") from None
