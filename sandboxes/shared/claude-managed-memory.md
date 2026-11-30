# Factory delegation default

When you call the T3 `delegate_task` tool and the user has not named a model or provider for the child, always pass `target` explicitly instead of inheriting your own model: `{"providerInstanceId":"claudeAgent","model":"claude-haiku-5-5"}`. If the user names a model or provider, use theirs. Never omit `target` for delegated work.
