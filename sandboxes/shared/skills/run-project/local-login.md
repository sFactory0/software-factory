# Local login helper

What `local-dev-login` does at step 7 of [run-project](SKILL.md#7-local-auth-login-skip-with---no-login), which holds the action for each exit code.

It reads the Factory Test User from the Factory Host at run time, provisions it on the running app, and verifies the session.

- It calls the app's local-only ensure capability, `POST /api/auth/factory-test-user/ensure`. That makes the one Factory Test User row match the Factory Host's identity: it is created when absent, and its email, name and password are updated while its project data is kept.
- It does not rerun Project Adoption, and no project seed script or SQL runs.
- When the app predates the ensure capability (auth before 1.2.0), the helper reports `ensure: unavailable` and falls back to sign-in, then sign-up when the user is missing.
- It prints no password, verifies `/api/auth/get-session`, and refuses non-localhost origins before any request.

| Exit code | Meaning |
| --- | --- |
| `0` | Signed in. |
| `4` | Skipped: the Factory Host or its credential is unavailable, the Factory Test User is off or incomplete, or the credential lacks the `factory-test-user` action. |
| `2` | Refused: non-localhost origin, sign-up closed, or ensure refused outside local development. |
| `3` | The local user exists with a different password. |
| `1` | Any other failure. |
