"""Gate shared by the Builder model choices and the Writing Model options."""

import os
from collections.abc import Mapping

from ._service import SignInService


def signing_key(env: Mapping[str, str], store=None) -> str | None:
    """The OpenCode Go key in this context: the saved sign-in on the Factory Host, else the environment."""
    if os.environ.get("FACTORY_BACKEND_LOCAL") == "1":
        return SignInService(store).export()
    return env.get("OPENCODE_GO_API_KEY")


def is_available(env: Mapping[str, str], store=None) -> bool:
    """Whether OpenCode is offered: the host sign-in on the Factory Host, else the environment variable."""
    return bool(signing_key(env, store))
