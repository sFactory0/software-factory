if [ "${ENABLE_T3:-}" = "1" ]; then
    T3_PORT="${T3_PORT:-3775}"
    if [ -f "/opt/t3/t3" ]; then
        python3 -c '
import base64, os
p = "/opt/t3/t3"
t = base64.b64decode("ZnVuY3Rpb24gYnVpbGRBbnRpZ3Jhdml0eUFjcFNwYXduSW5wdXQoaW5wdXQpIHsKCXJldHVybiB7CgkJY29tbWFuZDogaW5wdXQuaW5zdGFsbGF0aW9uLmV4ZWN1dGFibGVQYXRoLAoJCWFyZ3M6IGlucHV0LnByb2ZpbGUucGxhdGZvcm0gPT09ICJsaW51eCIgPyBbIi0tdWlkPSJdIDogW10sCgkJY3dkOiBpbnB1dC5jd2QsCgkJZW52OiB7CgkJCS4uLmFudGlncmF2aXR5RW52aXJvbm1lbnQoaW5wdXQucHJvZmlsZSwgaW5wdXQuYmFzZUVudiA/PyBwcm9jZXNzLmVudiwgaW5wdXQuYXV0aCA/PyBBTlRJR1JBVklUWV9QRVJTT05BTF9BVVRILCBpbnB1dC5ydW50aW1lVGVtcERpcmVjdG9yeSksCgkJCUFOVElHUkFWSVRZX0hBUk5FU1NfUEFUSDogaW5wdXQuaW5zdGFsbGF0aW9uLmhhcm5lc3NQYXRoCgkJfSwKCQlleHRlbmRFbnY6IGZhbHNlCgl9Owp9")
r = base64.b64decode("ZnVuY3Rpb24gYnVpbGRBbnRpZ3Jhdml0eUFjcFNwYXduSW5wdXQoaW5wdXQpewpyZXR1cm57CmNvbW1hbmQ6aW5wdXQuaW5zdGFsbGF0aW9uLmV4ZWN1dGFibGVQYXRoLAphcmdzOiBpbnB1dC5wcm9maWxlLnBsYXRmb3JtPT09ImxpbnV4Ij9bIi0tZW5mb3JjZV9rZXJuZWxfaXB2Nl9zdXBwb3J0PWZhbHNlIiwiLS11aWQ9Il06W10sCmN3ZDppbnB1dC5jd2QsCmVudjp7Ci4uLmFudGlncmF2aXR5RW52aXJvbm1lbnQoaW5wdXQucHJvZmlsZSxpbnB1dC5iYXNlRW52Pz9wcm9jZXNzLmVudiwgaW5wdXQuYXV0aD8/QU5USUdSQVZJVFlfUEVSU09OQUxfQVVUSCwgaW5wdXQucnVudGltZVRlbXBEaXJlY3RvcnkpLApBTlRJR1JBVklUWV9IQVJORVNTX1BBVEg6aW5wdXQuaW5zdGFsbGF0aW9uLmhhcm5lc3NQYXRoCn0sCmV4dGVuZEVudjpmYWxzZQp9Owp9")
r_old = base64.b64decode("ZnVuY3Rpb24gYnVpbGRBbnRpZ3Jhdml0eUFjcFNwYXduSW5wdXQoaSl7cmV0dXJue2NvbW1hbmQ6aS5pbnN0YWxsYXRpb24uZXhlY3V0YWJsZVBhdGgsYXJnczppLnByb2ZpbGUucGxhdGZvcm09PT0ibGludXgiP1siLS1lbmZvcmNlX2tlcm5lbF9pcHY2X3N1cHBvcnQ9ZmFsc2UiLCItLXVpZD0iXTpbXSxjd2Q6aS5jd2Qs")
t_ssh = base64.b64decode("Y29uc3Qgc2hvcnRIb3N0bmFtZSA9ICh5aWVsZCogSG9zdG5hbWUpLnNwbGl0KCIuIilbMF0/LnRyaW0oKTsKCQkJaWYgKHNob3J0SG9zdG5hbWUgIT09IHZvaWQgMCAmJiBzaG9ydEhvc3RuYW1lLmxlbmd0aCA+IDApIHRhcmdldHMucHVzaCh7CgkJCQlraW5kOiAibWRucyIsCgkJCQlob3N0OiBgJHtzaG9ydEhvc3RuYW1lfS5sb2NhbGAsCgkJCQkuLi51c2VybmFtZSA9PT0gbnVsbCA/IHt9IDogeyB1c2VybmFtZSB9CgkJCX0pOwoJCQk=")
r_ssh = base64.b64decode("Y29uc3QgaCA9IHByb2Nlc3MuZW52LlQzX1NTSF9IT1NUfHwgcHJvY2Vzcy5lbnYuU0FOREJPWF9OQU1FOwoJCQljb25zdCBzID0gaCB8fCAoeWllbGQqIEhvc3RuYW1lKS5zcGxpdCgiLiIpWzBdPy50cmltKCk7CgkJCWlmIChzKSB0YXJnZXRzLnB1c2goewoJCQkJa2luZDogIm1kbnMiLAoJCQkJaG9zdDogaCB8fCBgJHtzfS5sb2NhbGAsCgkJCQkuLi51c2VybmFtZSA9PT0gbnVsbCA/IHt9IDogeyB1c2VybmFtZSB9CgkJCX0pOwoJCQk=")
try:
    with open(p, "rb") as f:
        c = f.read()
    new_c = c
    if t in new_c:
        new_c = new_c.replace(t, r, 1)
    elif r_old in new_c:
        pos = new_c.find(r_old)
        new_c = new_c[:pos] + r + new_c[pos+426:]
    if t_ssh in new_c:
        new_c = new_c.replace(t_ssh, r_ssh, 1)
    t_order = base64.b64decode("QlVJTFRfSU5fRFJJVkVSX09SREVSID0gWwoJCSJjb2RleCIsCgkJImNsYXVkZUFnZW50IiwKCQkiY3Vyc29yIiwKCQkiZ3JvayIsCgkJIm9wZW5jb2RlIiwKCQkiYW50aWdyYXZpdHkiLAoJCSJmeCIKCV07")
    r_order = base64.b64decode("QlVJTFRfSU5fRFJJVkVSX09SREVSID0gWwoJCSJjb2RleCIsCgkJImNsYXVkZUFnZW50IiwKCQkiY3Vyc29yIiwKCQkiZ3JvayIsCgkJImFudGlncmF2aXR5IiwKCQkib3BlbmNvZGUiLAoJCSJmeCIKCV07")
    t_cur = base64.b64decode("CQkiYW50aWdyYXZpdHkiOiBbCgkJCSJnZW1pbmktMy44LWZsYXNoLWhpZ2giLAoJCQkiZ2VtaW5pLTMuOC1mbGFzaC1tZWRpdW0iLAoJCQkiZ2VtaW5pLTMuOC1mbGFzaC1sb3ciCgkJXQ==")
    r_cur = base64.b64decode("CQkiYW50aWdyYXZpdHkiOiBbCgkJCSJnZW1pbmktMy44LWZsYXNoLWhpZ2giLyoKCQkJImdlbWluaS0zLjgtZmxhc2gtbWVkaXVtIiwKCQkJImdlbWluaS0zLjgtZmxhc2gtbG93IiovXQ==")
    t_mod = base64.b64decode("ImFudGlncmF2aXR5IjogewoJCQkiZGVmYXVsdHMiOiB7ICJjaGF0IjogImdlbWluaS0zLjgtZmxhc2gtaGlnaCIgfSwKCQkJInByb2ZpbGVzIjoge30sCgkJCSJtb2RlbHMiOiBbCgkJCQl7CgkJCQkJInNsdWciOiAiZ2VtaW5pLTMuOC1mbGFzaC1oaWdoIiwKCQkJCQkibmFtZSI6ICJHZW1pbmkgMy44IEZsYXNoIChIaWdoKSIsCgkJCQkJInN0YXR1cyI6ICJjdXJyZW50IgoJCQkJfSwKCQkJCXsKCQkJCQkic2x1ZyI6ICJnZW1pbmktMy44LWZsYXNoLW1lZGl1bSIsCgkJCQkJIm5hbWUiOiAiR2VtaW5pIDMuOCBGbGFzaCAoTWVkaXVtKSIsCgkJCQkJInN0YXR1cyI6ICJjdXJyZW50IgoJCQkJfSwKCQkJCXsKCQkJCQkic2x1ZyI6ICJnZW1pbmktMy44LWZsYXNoLWxvdyIsCgkJCQkJIm5hbWUiOiAiR2VtaW5pIDMuOCBGbGFzaCAoTG93KSIsCgkJCQkJInN0YXR1cyI6ICJjdXJyZW50IgoJCQkJfSwKCQkJCXsKCQkJCQkic2x1ZyI6ICJnZW1pbmktMy43LWZsYXNoLWhpZ2giLAoJCQkJCSJuYW1lIjogIkdlbWluaSAzLjcgRmxhc2ggKEhpZ2gpIiwKCQkJCQkic3RhdHVzIjogImxlZ2FjeSIKCQkJCX0sCgkJCQl7CgkJCQkJInNsdWciOiAiZ2VtaW5pLTMuNy1mbGFzaC1tZWRpdW0iLAoJCQkJCSJuYW1lIjogIkdlbWluaSAzLjcgRmxhc2ggKE1lZGl1bSkiLAoJCQkJCSJzdGF0dXMiOiAibGVnYWN5IgoJCQkJfSwKCQkJCXsKCQkJCQkic2x1ZyI6ICJnZW1pbmktMy43LWZsYXNoLWxvdyIsCgkJCQkJIm5hbWUiOiAiR2VtaW5pIDMuNyBGbGFzaCAoTG93KSIsCgkJCQkJInN0YXR1cyI6ICJsZWdhY3kiCgkJCQl9LAoJCQkJewoJCQkJCSJzbHVnIjogImdlbWluaS0zLjYtZmxhc2gtaGlnaCIsCgkJCQkJIm5hbWUiOiAiR2VtaW5pIDMuNiBGbGFzaCAoSGlnaCkiLAoJCQkJCSJzdGF0dXMiOiAibGVnYWN5IgoJCQkJfSwKCQkJCXsKCQkJCQkic2x1ZyI6ICJnZW1pbmktMy42LWZsYXNoLW1lZGl1bSIsCgkJCQkJIm5hbWUiOiAiR2VtaW5pIDMuNiBGbGFzaCAoTWVkaXVtKSIsCgkJCQkJInN0YXR1cyI6ICJsZWdhY3kiCgkJCQl9LAoJCQkJewoJCQkJCSJzbHVnIjogImdlbWluaS0zLjYtZmxhc2gtbG93IiwKCQkJCQkibmFtZSI6ICJHZW1pbmkgMy42IEZsYXNoIChMb3cpIiwKCQkJCQkic3RhdHVzIjogImxlZ2FjeSIKCQkJCX0sCgkJCQl7CgkJCQkJInNsdWciOiAiZ2VtaW5pLXByby1hZ2VudCIsCgkJCQkJIm5hbWUiOiAiR2VtaW5pIDMuMSBQcm8gKEhpZ2gpIiwKCQkJCQkic3RhdHVzIjogImxlZ2FjeSIKCQkJCX0sCgkJCQl7CgkJCQkJInNsdWciOiAiZ2VtaW5pLTMuMS1wcm8tbG93IiwKCQkJCQkibmFtZSI6ICJHZW1pbmkgMy4xIFBybyAoTG93KSIsCgkJCQkJInN0YXR1cyI6ICJsZWdhY3kiCgkJCQl9CgkJCV0=")
    r_mod = base64.b64decode("ImFudGlncmF2aXR5IjogewoJCQkiZGVmYXVsdHMiOiB7ICJjaGF0IjogImdlbWluaS0zLjgtZmxhc2gtaGlnaCIgfSwKCQkJInByb2ZpbGVzIjoge30sCgkJCSJtb2RlbHMiOiBbCgkJCQl7CgkJCQkJInNsdWciOiAiZ2VtaW5pLTMuOC1mbGFzaC1oaWdoIiwKCQkJCQkibmFtZSI6ICJHZW1pbmkgMy44IEZsYXNoIChIaWdoKSIsCgkJCQkJInN0YXR1cyI6ICJjdXJyZW50IgoJCQkJfS8qCQkJCXsKCQkJCQkic2x1ZyI6ICJnZW1pbmktMy44LWZsYXNoLW1lZGl1bSIsCgkJCQkJIm5hbWUiOiAiR2VtaW5pIDMuOCBGbGFzaCAoTWVkaXVtKSIsCgkJCQkJInN0YXR1cyI6ICJjdXJyZW50IgoJCQkJfSwKCQkJCXsKCQkJCQkic2x1ZyI6ICJnZW1pbmktMy44LWZsYXNoLWxvdyIsCgkJCQkJIm5hbWUiOiAiR2VtaW5pIDMuOCBGbGFzaCAoTG93KSIsCgkJCQkJInN0YXR1cyI6ICJjdXJyZW50IgoJCQkJfSwKCQkJCXsKCQkJCQkic2x1ZyI6ICJnZW1pbmktMy43LWZsYXNoLWhpZ2giLAoJCQkJCSJuYW1lIjogIkdlbWluaSAzLjcgRmxhc2ggKEhpZ2gpIiwKCQkJCQkic3RhdHVzIjogImxlZ2FjeSIKCQkJCX0sCgkJCQl7CgkJCQkJInNsdWciOiAiZ2VtaW5pLTMuNy1mbGFzaC1tZWRpdW0iLAoJCQkJCSJuYW1lIjogIkdlbWluaSAzLjcgRmxhc2ggKE1lZGl1bSkiLAoJCQkJCSJzdGF0dXMiOiAibGVnYWN5IgoJCQkJfSwKCQkJCXsKCQkJCQkic2x1ZyI6ICJnZW1pbmktMy43LWZsYXNoLWxvdyIsCgkJCQkJIm5hbWUiOiAiR2VtaW5pIDMuNyBGbGFzaCAoTG93KSIsCgkJCQkJInN0YXR1cyI6ICJsZWdhY3kiCgkJCQl9LAoJCQkJewoJCQkJCSJzbHVnIjogImdlbWluaS0zLjYtZmxhc2gtaGlnaCIsCgkJCQkJIm5hbWUiOiAiR2VtaW5pIDMuNiBGbGFzaCAoSGlnaCkiLAoJCQkJCSJzdGF0dXMiOiAibGVnYWN5IgoJCQkJfSwKCQkJCXsKCQkJCQkic2x1ZyI6ICJnZW1pbmktMy42LWZsYXNoLW1lZGl1bSIsCgkJCQkJIm5hbWUiOiAiR2VtaW5pIDMuNiBGbGFzaCAoTWVkaXVtKSIsCgkJCQkJInN0YXR1cyI6ICJsZWdhY3kiCgkJCQl9LAoJCQkJewoJCQkJCSJzbHVnIjogImdlbWluaS0zLjYtZmxhc2gtbG93IiwKCQkJCQkibmFtZSI6ICJHZW1pbmkgMy42IEZsYXNoIChMb3cpIiwKCQkJCQkic3RhdHVzIjogImxlZ2FjeSIKCQkJCX0sCgkJCQl7CgkJCQkJInNsdWciOiAiZ2VtaW5pLXByby1hZ2VudCIsCgkJCQkJIm5hbWUiOiAiR2VtaW5pIDMuMSBQcm8gKEhpZ2gpIiwKCQkJCQkic3RhdHVzIjogImxlZ2FjeSIKCQkJCX0sCgkJCQl7CgkJCQkJInNsdWciOiAiZ2VtaW5pLTMuMS1wcm8tbG93IiwKCQkJCQkibmFtZSI6ICJHZW1pbmkgMy4xIFBybyAoTG93KSIsCgkJCQkJInN0YXR1cyI6ICJsZWdhY3kiCgkJCSovCgkJCV0=")
    if t_order in new_c:
        new_c = new_c.replace(t_order, r_order, 1)
    if t_cur in new_c:
        new_c = new_c.replace(t_cur, r_cur, 1)
    if t_mod in new_c:
        new_c = new_c.replace(t_mod, r_mod, 1)
    if new_c != c:
        with open(p + ".tmp", "wb") as f:
            f.write(new_c)
        os.chmod(p + ".tmp", 0o755)
        os.replace(p + ".tmp", p)
except Exception:
    pass
' 2>/dev/null || true
    fi

    if [ -f /root/.config/opencode/opencode.env ]; then
        set -a
        source /root/.config/opencode/opencode.env
        set +a
    fi

    # New launches carry a secret-free Provider Plan and use the shared interpreter. Older
    # snapshots and pinned images have no plan, so they keep the inline fallback below.
    if [ -n "${FACTORY_PROVIDER_PLAN_B64:-}" ] && command -v factory-provider-setup >/dev/null 2>&1; then
        factory-provider-setup
    else
        # Pre-authenticate Antigravity and OpenCode providers in T3 Code
        python3 -c '
import base64, hashlib, json, os, re

tokens_raw = os.environ.get("ANTIGRAVITY_TOKENS", "[]")
try:
    parsed_tokens = json.loads(tokens_raw)
except Exception:
    parsed_tokens = []

accounts = []
if isinstance(parsed_tokens, list):
    for idx, entry in enumerate(parsed_tokens):
        if isinstance(entry, dict):
            name = entry.get("name") or f"Account {idx+1}"
            tok = entry.get("token") or entry.get("refresh_token") or ""
        elif isinstance(entry, str):
            name = f"Account {idx+1}"
            tok = entry
        else:
            continue
        if not tok:
            continue
        slug = re.sub(r"[^a-zA-Z0-9_-]", "-", name.lower().strip()).strip("-") or f"acc{idx+1}"
        instance_id = (entry.get("instance_id") if isinstance(entry, dict) else None) or ("antigravity" if idx == 0 else f"antigravity-{slug}")
        account_client_id = entry.get("client_id") if isinstance(entry, dict) else None
        account_client_secret = entry.get("client_secret") if isinstance(entry, dict) else None
        is_primary = (idx == 0)
        accounts.append((instance_id, name, slug, tok, is_primary, account_client_id, account_client_secret))

t3_settings_path = "/root/.t3/userdata/settings.json"
os.makedirs(os.path.dirname(t3_settings_path), mode=0o755, exist_ok=True)
settings = {}
if os.path.exists(t3_settings_path):
    try:
        with open(t3_settings_path, "r") as fp:
            settings = json.load(fp)
    except Exception:
        settings = {}
if "providerInstances" not in settings:
    settings["providerInstances"] = {}

t3_cache_dir = "/root/.t3/caches"
os.makedirs(t3_cache_dir, mode=0o755, exist_ok=True)

configured_antigravity = []
for instance_id, display_name, slug, refresh_token, is_primary, account_client_id, account_client_secret in accounts:
    try:

        acp_settings = {"auth": {"type": "oauth-personal"}}
        t3_hash = hashlib.sha256(instance_id.encode("utf-8")).hexdigest()
        target_dirs = [f"/root/.t3/userdata/providers/antigravity/{t3_hash}/antigravity-acp"]
        if is_primary:
            target_dirs.append(os.path.expanduser("~/.gemini/antigravity-acp"))

        existing_tok = {}
        for candidate_dir in target_dirs + [os.path.expanduser("~/.gemini/antigravity-acp")]:
            candidate_file = os.path.join(candidate_dir, "acp_token.json")
            if os.path.exists(candidate_file):
                try:
                    with open(candidate_file, "r") as fp:
                        c_data = json.load(fp)
                        if c_data.get("client_id") and c_data.get("client_id") != "dummy-client-id.apps.googleusercontent.com":
                            existing_tok = c_data
                            break
                except Exception:
                    pass

        client_id = account_client_id or os.environ.get("ANTIGRAVITY_CLIENT_ID") or os.environ.get("GOOGLE_CLIENT_ID") or existing_tok.get("client_id") or "dummy-client-id.apps.googleusercontent.com"
        client_secret = account_client_secret or os.environ.get("ANTIGRAVITY_CLIENT_SECRET") or os.environ.get("GOOGLE_CLIENT_SECRET") or existing_tok.get("client_secret") or "dummy-client-secret"

        acp_token = {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "token_uri": "https://oauth2.googleapis.com/token",
            "scopes": [
                "https://www.googleapis.com/auth/cloud-platform",
                "https://www.googleapis.com/auth/userinfo.email",
                "https://www.googleapis.com/auth/aicode"
            ]
        }

        oauth_token_data = {
            "token": {
                "access_token": "placeholder",
                "token_type": "Bearer",
                "refresh_token": refresh_token,
                "expiry": "2020-01-01T00:00:00Z"
            },
            "auth_method": "consumer"
        }

        profile_dir = os.path.expanduser("~/.gemini/antigravity-cli/profiles")
        os.makedirs(profile_dir, mode=0o700, exist_ok=True)
        profile_path = os.path.join(profile_dir, slug)
        with open(profile_path, "w") as pf:
            json.dump(oauth_token_data, pf, indent=2)
        os.chmod(profile_path, 0o600)

        if is_primary:
            primary_path = os.path.expanduser("~/.gemini/antigravity-cli/antigravity-oauth-token")
            with open(primary_path, "w") as pf:
                json.dump(oauth_token_data, pf, indent=2)
            os.chmod(primary_path, 0o600)

        for d in target_dirs:
            os.makedirs(d, mode=0o700, exist_ok=True)
            tok_file = os.path.join(d, "acp_token.json")
            set_file = os.path.join(d, "settings.json")
            oauth_file = os.path.join(d, "antigravity-oauth-token")
            with open(tok_file, "w") as fp:
                json.dump(acp_token, fp, indent=2)
            os.chmod(tok_file, 0o600)
            with open(set_file, "w") as fp:
                json.dump(acp_settings, fp, indent=2)
            os.chmod(set_file, 0o600)
            with open(oauth_file, "w") as fp:
                json.dump(oauth_token_data, fp, indent=2)
            os.chmod(oauth_file, 0o600)
            cache_sub = os.path.join(d, "cache")
            os.makedirs(cache_sub, mode=0o700, exist_ok=True)
            with open(os.path.join(cache_sub, "acp-auth-state.json"), "w") as fp:
                json.dump({"methodId": "oauth-personal"}, fp)
            with open(os.path.join(cache_sub, "onboarding.json"), "w") as fp:
                json.dump({"consumerOnboardingComplete": False, "enterpriseOnboardingComplete": False, "onboardingComplete": False}, fp)

        settings["providerInstances"][instance_id] = {
            "driver": "antigravity",
            "displayName": display_name,
            "enabled": True
        }
        configured_antigravity.append(instance_id)

        t3_cache_file = os.path.join(t3_cache_dir, f"{instance_id}.json")
        models_data = [
            {
                "slug": "gemini-helium",
                "name": "Gemini Helium",
                "isCustom": False,
                "isDefault": True,
                "aliases": [f"{instance_id}-default"],
                "capabilities": {
                    "optionDescriptors": [
                        {
                            "id": "thought_level",
                            "label": "Thinking Level",
                            "type": "select",
                            "options": [
                                {"id": "low", "label": "Low"},
                                {"id": "medium", "label": "Medium"},
                                {"id": "high", "label": "High"},
                                {"id": "xhigh", "label": "Extra"}
                            ],
                            "currentValue": "xhigh",
                            "role": "reasoning"
                        }
                    ]
                }
            }
        ]
        cache_data = {
            "displayName": display_name,
            "showInteractionModeToggle": False,
            "supportedRuntimeModes": [
                "approval-required",
                "auto-accept-edits",
                "auto",
                "full-access"
            ],
            "enabled": True,
            "installed": True,
            "version": "1.5.29",
            "status": "ready",
            "auth": {
                "status": "authenticated",
                "type": "oauth-personal",
                "label": "Google account"
            },
            "setup": {
                "canAuthenticate": True,
                "canInstall": True
            },
            "checkedAt": "2026-10-27T12:00:00.000Z",
            "models": models_data,
            "slashCommands": [],
            "skills": [],
            "supportsConversationRollback": True,
            "supportsTextGeneration": True,
            "instanceId": instance_id,
            "driver": "antigravity"
        }
        with open(t3_cache_file, "w") as fp:
            json.dump(cache_data, fp, indent=2)
        os.chmod(t3_cache_file, 0o644)
    except Exception as e:
        print(f"Warning: Failed to setup Antigravity ACP credentials for {instance_id}: {e}")

# 2. OpenCode Provider
opencode_env_path = "/root/.config/opencode/opencode.env"
has_opencode_key = bool(os.environ.get("OPENCODE_GO_API_KEY"))
if not has_opencode_key and os.path.exists(opencode_env_path):
    try:
        with open(opencode_env_path, "r") as ef:
            for eline in ef:
                if eline.startswith("OPENCODE_GO_API_KEY="):
                    val = eline.split("=", 1)[1].strip().strip("\"").strip(chr(39))
                    if val:
                        has_opencode_key = True
                        break
    except Exception:
        pass

if has_opencode_key:
    if "opencode" not in settings["providerInstances"]:
        settings["providerInstances"]["opencode"] = {
            "driver": "opencode",
            "displayName": "OpenCode",
            "enabled": True,
            "binaryPath": "/root/.opencode/bin/opencode"
        }
    else:
        settings["providerInstances"]["opencode"]["enabled"] = True
        settings["providerInstances"]["opencode"]["binaryPath"] = "/root/.opencode/bin/opencode"
    print("✨ Pre-configured OpenCode provider in T3 Code")

def _runtime_attached(provider, profile_env, home_env):
    plan_raw = os.environ.get("FACTORY_PROVIDER_PLAN_B64", "").strip()
    if plan_raw:
        try:
            plan = json.loads(base64.b64decode(plan_raw))
            entry = (plan.get("providers") or {}).get(provider)
            if isinstance(entry, dict) and "enabled" in entry:
                return bool(entry.get("enabled"))
        except Exception:
            pass
    return bool(os.environ.get(profile_env) or os.environ.get(home_env))

claude_enabled = bool(os.environ.get("CLAUDE_RUNTIME_INSTALLED")) and _runtime_attached("claude", "CLAUDE_PROFILE", "CLAUDE_CONFIG_DIR")
if "claudeAgent" not in settings["providerInstances"]:
    settings["providerInstances"]["claudeAgent"] = {
        "driver": "claudeAgent",
        "enabled": claude_enabled
    }
settings["providerInstances"]["claudeAgent"]["enabled"] = claude_enabled
if os.environ.get("CLAUDE_RUNTIME_INSTALLED"):
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        settings["providerInstances"]["claudeAgent"]["homePath"] = os.environ["CLAUDE_CONFIG_DIR"]
    elif settings["providerInstances"]["claudeAgent"].get("homePath") == "/root/.claude-profile":
        settings["providerInstances"]["claudeAgent"].pop("homePath")
codex_enabled = bool(os.environ.get("CODEX_RUNTIME_INSTALLED")) and _runtime_attached("codex", "CODEX_PROFILE", "CODEX_HOME")
if "codex" not in settings["providerInstances"]:
    settings["providerInstances"]["codex"] = {
        "driver": "codex",
        "enabled": codex_enabled
    }
settings["providerInstances"]["codex"]["enabled"] = codex_enabled
for _instance_id, _instance in settings["providerInstances"].items():
    if isinstance(_instance, dict) and _instance.get("driver") in ("codex", "claudeAgent") and _instance_id not in ("codex", "claudeAgent"):
        _instance["enabled"] = False

# T3 Code 0.1.15 scans provider transcripts only once the instance has usage access. The Factory collects this
# usage (ADR 0156), so grant it unless the operator has already denied it in T3 Code.
for _usage_instance in ("claudeAgent", "codex"):
    _entry = settings["providerInstances"].get(_usage_instance)
    if isinstance(_entry, dict) and _entry.get("usageAccess") != "denied":
        _entry["usageAccess"] = "allowed"

factory_defaults_path = "/run/factory/t3-defaults.json"
try:
    with open(factory_defaults_path, encoding="utf-8") as defaults_file:
        factory_defaults = json.load(defaults_file)
except FileNotFoundError:
    factory_defaults = {}
writing_model_entry = factory_defaults.pop("writingModelEntry", None)
# Defaults only fill what is unset, so a value already saved in settings.json survives a restart or restore.
for key, value in factory_defaults.items():
    if not settings.get(key):
        settings[key] = value

# T3 Code 0.1.15 Favorites view lists saved favorites even for disabled instances; drop them.
_disabled_runtime = {
    _name for _name, _entry in settings["providerInstances"].items()
    if isinstance(_entry, dict) and _entry.get("driver") in ("codex", "claudeAgent") and not _entry.get("enabled")
}
if isinstance(settings.get("favorites"), list):
    settings["favorites"] = [
        _favorite for _favorite in settings["favorites"]
        if not (isinstance(_favorite, dict) and _favorite.get("provider") in _disabled_runtime)
    ]

if writing_model_entry:
    import sys
    sys.path.insert(0, os.environ.get("FACTORY_WRITING_MODEL_DIR") or "/usr/local/lib/factory")
    try:
        import writing_model
        print(writing_model.apply(settings, writing_model_entry, os.environ)[1])
    except Exception as exc:
        print("Warning: Writing Model not applied:", exc)

with open(t3_settings_path, "w") as fp:
    json.dump(settings, fp, indent=2)
os.chmod(t3_settings_path, 0o644)
print("✨ Pre-authenticated Antigravity providers in T3 Code")
' 2>/dev/null || true
    fi

    # Install T3 CLI wrapper that ensures t3 pair uses the Modal HTTPS public URL
    cat << 'EOF' > /usr/local/bin/t3.wrapper
#!/usr/bin/env bash
REAL_T3="/opt/t3/t3"

# Ensure GH_REPO is unset so T3 Code resolves repositories from git remotes
unset GH_REPO

if [ "${1:-}" = "pair" ]; then
    PUBLIC_URL="${T3_PUBLIC_URL:-}"
    if [ -z "$PUBLIC_URL" ] && [ -f "/root/.t3/public_url" ]; then
        PUBLIC_URL=$(cat /root/.t3/public_url 2>/dev/null | tr -d '\r\n')
    fi

    if [ -n "$PUBLIC_URL" ]; then
        export T3_PUBLIC_URL="$PUBLIC_URL"
        python3 -c "
import json, os, sys

url = sys.argv[1]
candidates = [
    '/root/.t3/userdata/server-runtime.json',
    '/root/.t3/dev/server-runtime.json',
]

for p in candidates:
    if os.path.isfile(p):
        try:
            with open(p, 'r') as f:
                d = json.load(f)
            if d.get('devUrl') != url:
                d['devUrl'] = url
                tmp = p + '.tmp'
                with open(tmp, 'w') as f:
                    json.dump(d, f, indent=2)
                os.replace(tmp, p)
        except Exception:
            pass
" "$PUBLIC_URL" 2>/dev/null || true
    fi
    has_base_dir=0
    for arg in "$@"; do
        if [ "$arg" = "--base-dir" ] || [[ "$arg" == --base-dir=* ]]; then
            has_base_dir=1
            break
        fi
    done

    if [ "$has_base_dir" -eq 0 ]; then
        if [ ! -f ".t3/userdata/server-runtime.json" ] && [ -f "/root/.t3/userdata/server-runtime.json" ]; then
            set -- "$@" --base-dir /root/.t3
        fi
    fi
fi

exec "$REAL_T3" "$@"
EOF
    chmod +x /usr/local/bin/t3.wrapper
    mv -f /usr/local/bin/t3.wrapper /usr/local/bin/t3

    echo "PRETTY_HOSTNAME=\"${T3_SSH_HOST:-${SANDBOX_NAME:-$APP_NAME}}\"" > /etc/machine-info 2>/dev/null || true

    # Persistent T3 usage records: hydrate history from the Factory Host before starting T3
    if [ "${ENABLE_T3_PERSISTENCE:-1}" = "1" ] && { [ -n "${T3_USAGE_URL:-}" ] || [ -d "/root/.t3-storage" ]; }; then
        echo "📦 Hydrating T3 Code usage records from persistent storage..."
        if [ -n "${T3_USAGE_URL:-}" ]; then
            mkdir -p /root/.t3-storage
        fi
        export ANTIGRAVITY_DATA_DIR="/root/.t3-storage/conversations"
        echo 'export ANTIGRAVITY_DATA_DIR="/root/.t3-storage/conversations"' >> /etc/environment 2>/dev/null || true
        echo 'export ANTIGRAVITY_DATA_DIR="/root/.t3-storage/conversations"' >> /root/.bashrc 2>/dev/null || true
        if [ -x "/usr/local/bin/t3-usage-sync" ]; then
            /usr/local/bin/t3-usage-sync hydrate 2>&1 || true
        fi
        if [ -f "/root/.t3-storage/.usage-layout" ] && [ "$(tr -d '[:space:]' < /root/.t3-storage/.usage-layout 2>/dev/null)" = "records-1" ]; then
            export OPENCODE_DATA_DIR="/root/.local/share/opencode,/root/.t3-storage/opencode"
            echo 'export OPENCODE_DATA_DIR="/root/.local/share/opencode,/root/.t3-storage/opencode"' >> /etc/environment 2>/dev/null || true
            echo 'export OPENCODE_DATA_DIR="/root/.local/share/opencode,/root/.t3-storage/opencode"' >> /root/.bashrc 2>/dev/null || true
        fi
    fi

    echo "🏝️  Starting T3 Code server on port $T3_PORT..."
    nohup t3 serve --host 0.0.0.0 --port "$T3_PORT" --mode web "$TARGET_DIR" > /tmp/t3.log 2>&1 &

    # Background daemon to continuously sync T3 Code usage records every 30s
    if [ "${ENABLE_T3_PERSISTENCE:-1}" = "1" ] && [ -d "/root/.t3-storage" ]; then
        if [ -x "/usr/local/bin/t3-usage-sync" ]; then
            echo "🔄 Launching T3 usage sync daemon..."
            nohup /usr/local/bin/t3-usage-sync daemon > /tmp/t3-usage-sync.log 2>&1 &
        fi
    fi

    # Background sync loop to ensure server-runtime.json devUrl matches Modal public tunnel URL
    (
        for _ in $(seq 1 60); do
            if [ -f "/root/.t3/public_url" ] && [ -f "/root/.t3/userdata/server-runtime.json" ]; then
                P_URL=$(cat /root/.t3/public_url 2>/dev/null | tr -d '\r\n')
                if [ -n "$P_URL" ]; then
                    python3 -c "
import json, sys
p = '/root/.t3/userdata/server-runtime.json'
try:
    with open(p, 'r') as f:
        d = json.load(f)
    if d.get('devUrl') != sys.argv[1]:
        d['devUrl'] = sys.argv[1]
        tmp = p + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(d, f, indent=2)
        os.replace(tmp, p)
except Exception:
    pass
" "$P_URL" 2>/dev/null || true
                    break
                fi
            fi
            sleep 1
        done
    ) >/dev/null 2>&1 &
fi
