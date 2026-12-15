"""Shared setup for Test Run route tests: a ready OpenCode Sign-in in the isolated Factory store."""

from sandbox.sign_ins import SignIns

KEY = "sk-test-0123456789abcdef"


def seed_opencode(factory, key: str = KEY) -> str:
    """Create the ready OpenCode card the Writing Model catalog requires. Returns the Sign-in id."""
    signs = SignIns(factory.database)
    card = signs.create_account("opencode", "OpenCode")
    sign_in_id = card["sign_ins"][0]["id"]
    signs.set_credentials(sign_in_id, {"key": key.encode("utf-8")}, account_hint=key[-4:])
    return sign_in_id
