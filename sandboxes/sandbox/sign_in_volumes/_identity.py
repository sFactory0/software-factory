"""The account identity a Sign-in's saved files name, read locally (no network). The import uses it to deduplicate.

Codex carries its account email in the id token; Claude keeps it in its config's ``oauthAccount``. The same identity
rules the login flows publish under, so an imported login and a new login for one account land on one card.
"""

from __future__ import annotations

import base64
import json
from typing import Any, Mapping

MAX_IDENTITY = 320


def identity_from_files(provider: str, files: Mapping[str, bytes]) -> str | None:
    try:
        if provider == "codex":
            tokens = json.loads(files["auth.json"]).get("tokens") or {}
            claims = _jwt_claims(tokens.get("id_token"))
            email = claims.get("email") or (claims.get("https://api.openai.com/profile") or {}).get("email")
        elif provider == "claude":
            account = json.loads(files[".claude.json"]).get("oauthAccount") or {}
            email = account.get("emailAddress") or account.get("email")
        else:
            return None
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    if not isinstance(email, str) or not email.strip():
        return None
    return email.strip()[:MAX_IDENTITY]


def _jwt_claims(token: Any) -> dict[str, Any]:
    if not isinstance(token, str) or token.count(".") < 2:
        return {}
    payload = token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    return claims if isinstance(claims, dict) else {}
