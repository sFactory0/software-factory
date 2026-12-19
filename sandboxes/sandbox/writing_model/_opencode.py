"""OpenCode CLI adapter for the Writing Model: free or OpenCode Go models, no tools."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from ._errors import WritingModelUnavailable

DEFAULT_TIMEOUT_SECS = 45
_PASSTHROUGH_ENV = {
    "PATH", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
}


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except OSError:
        return False


def resolve_opencode_binary(explicit_path: str | None = None) -> str:
    """Locates the OpenCode CLI executable on PATH or standard install paths."""
    candidates = [
        explicit_path, os.environ.get("OPENCODE_BIN"), shutil.which("opencode"),
        "/root/.opencode/bin/opencode", str(Path.home() / ".opencode" / "bin" / "opencode"),
    ]
    for candidate in candidates:
        if candidate and _is_file(Path(candidate)) and os.access(candidate, os.X_OK):
            return str(candidate)
    raise WritingModelUnavailable("The OpenCode CLI is not installed in the Factory Backend image.")


def extract_text(stdout: str) -> str:
    """Concatenates assistant text chunks from `opencode run --format json` NDJSON output."""
    chunks: list[str] = []
    for line in (stdout or "").splitlines():
        try:
            event = json.loads(line.strip())
        except json.JSONDecodeError:
            continue
        part = event.get("part") if isinstance(event, dict) and event.get("type") == "text" else None
        if isinstance(part, dict) and isinstance(part.get("text"), str):
            chunks.append(part["text"])
    return "".join(chunks).strip()


def _error_messages(stdout: str) -> list[str]:
    messages = []
    for line in (stdout or "").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        error = event.get("error") if isinstance(event, dict) else None
        if isinstance(event, dict) and event.get("type") == "error" and isinstance(error, dict):
            data = error.get("data") or {}
            messages.append(str(error.get("message") or (data.get("message") if isinstance(data, dict) else "")))
    return messages


def run_opencode(model: str, prompt: str, *, timeout_secs: int = DEFAULT_TIMEOUT_SECS,
                 opencode_bin: str | None = None, api_key: str | None = None,
                 effort: str | None = None) -> str:
    """Run one tool-less completion in an isolated HOME with a stripped environment.

    ``api_key`` is passed only for OpenCode Go models; free models keep no credentials.
    """
    binary = resolve_opencode_binary(opencode_bin)
    target_model = f"{model}#{effort}" if effort and "#" not in model else model
    with tempfile.TemporaryDirectory(prefix="sf-writing-model-") as tmp_home:
        home = Path(tmp_home)
        env = {k: v for k, v in os.environ.items() if k in _PASSTHROUGH_ENV}
        config: dict = {
            "mcp": {}, "lsp": False,
            "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
        }
        if api_key:
            config["provider"] = {"opencode-go": {"env": ["{env:OPENCODE_GO_API_KEY}"]}}
            env["OPENCODE_GO_API_KEY"] = api_key
        env.update({
            "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local" / "share"), "XDG_STATE_HOME": str(home / ".local" / "state"),
            "OPENCODE_CONFIG_CONTENT": json.dumps(config),
            "NO_COLOR": "1",
        })
        try:
            res = subprocess.run([binary, "run", "--format", "json", "-m", target_model, prompt], cwd=str(home),
                                 env=env, text=True, capture_output=True, timeout=timeout_secs, check=False)
        except subprocess.TimeoutExpired:
            raise WritingModelUnavailable("The OpenCode Writing Model timed out. Your draft is saved; retry later.") from None
        if res.returncode != 0:
            if any("free usage limit" in m.lower() for m in _error_messages(res.stdout)):
                raise WritingModelUnavailable(
                    "The OpenCode Writing Model has reached its free usage limit. Your draft is saved; "
                    "retry later or choose another Writing Model in Factory Settings.")
            raise WritingModelUnavailable("The OpenCode Writing Model is unavailable. Your draft is saved; retry later.")
        text = extract_text(res.stdout)
        if not text:
            raise WritingModelUnavailable("The OpenCode Writing Model returned no text. Your draft is saved; retry later.")
        return text
