"""User-safe Writing Model failures; messages never contain CLI output or credentials."""


class WritingModelUnavailable(RuntimeError):
    """The selected Writing Model could not complete; callers preserve the user's draft."""
