"""Shell scripts the Factory runs on a Trusted Device for one OpenShell launch (ADR 0205)."""

from __future__ import annotations

import shlex

T3_PORT = 3775
CREATE_BEGIN = "__SF_OPENSHELL_CREATE_BEGIN__"
CREATE_END = "__SF_OPENSHELL_CREATE_END__"
PAIR_BEGIN = "__SF_OPENSHELL_PAIR_BEGIN__"
PAIR_END = "__SF_OPENSHELL_PAIR_END__"
FORWARD = "__SF_OPENSHELL_FORWARD__"
T3_READY = "__SF_OPENSHELL_T3_READY__"
T3_NOT_READY = "__SF_OPENSHELL_T3_NOT_READY__"
PHASE = "__SF_OPENSHELL_PHASE__"
LOGS = "__SF_OPENSHELL_LOGS__"

_PATH = 'export PATH="$HOME/.local/bin:$HOME/bin:$PATH:/usr/local/bin:/usr/bin:/bin"; '


def limit_flags(limits) -> str:
    """The ``openshell sandbox create`` limit flags; an unset limit adds no flag, so the device or gateway default applies."""
    flags = []
    if limits.cpu is not None:
        flags.append(f"--cpu {limits.cpu}")
    if limits.memory_mib is not None:
        flags.append(f"--memory {limits.memory_mib}Mi")
    return " ".join(flags)


def prepare(
    *,
    image_ref: str,
    local_image: str,
    policy_b64: str,
    name: str,
    env_args: str,
    labels: str,
    resource_flags: str = "",
) -> str:
    """Pull or reuse the published image, create the sandbox, and report a device-local T3 URL."""
    return f"""set -euo pipefail
{_PATH}
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
printf '%s' {shlex.quote(policy_b64)} | base64 -d >"$tmp/openshell-policy.yaml"
printf '%s image\\n' {PHASE!r}
printf 'factory: checking for the published environment image\\n'
if docker image inspect {shlex.quote(local_image)} >/dev/null 2>&1; then
  printf 'factory: reusing the cached environment image\\n'
else
  printf 'factory: pulling %s\\n' {shlex.quote(image_ref)}
  docker pull {shlex.quote(image_ref)} 2>&1
  docker tag {shlex.quote(image_ref)} {shlex.quote(local_image)}
  printf 'factory: environment image ready\\n'
fi
printf '%s create\\n' {PHASE!r}
printf 'factory: creating the OpenShell sandbox\\n'
printf '%s\\n' {CREATE_BEGIN!r}
openshell sandbox create --name {shlex.quote(name)} --from {shlex.quote(local_image)} --detach \\
  --policy "$tmp/openshell-policy.yaml" {env_args} {labels} {resource_flags} --expose {T3_PORT} --output json \\
  -- /sandbox/.startup/openshell-startup.sh 2>&1 | tee "$tmp/create.log"
printf '%s\\n' {CREATE_END!r}
create_json="$(cat "$tmp/create.log")"
url="$(printf '%s' "$create_json" | grep -oE 'https?://[^"]+' | head -n 1 || true)"
case "$url" in
  *localhost*|*127.0.0.1*)
    ip="$(tailscale ip -4 2>/dev/null | head -n 1 || true)"
    if [ -z "$ip" ]; then ip="$(hostname -I 2>/dev/null | awk '{{print $1}}')"; fi
    if [ -n "$ip" ]; then
      port=$((18000 + ($$ % 1000)))
      mkdir -p "$HOME/.cache/software-factory/openshell-forwards"
      nohup openshell forward service --target-port {T3_PORT} --local "$ip:$port" {shlex.quote(name)} \\
        >"$tmp/forward.log" 2>&1 &
      printf '%s\\n' "$!" >"$HOME/.cache/software-factory/openshell-forwards/{name}.pid"
      for _ in $(seq 1 120); do
        if curl -fsS --max-time 2 "http://$ip:$port/.well-known/t3/environment" >/dev/null 2>&1; then
          printf '%s %s http://%s:%s\\n' {FORWARD!r} "$port" "$ip" "$port"
          break
        fi
        sleep 1
      done
    fi
    ;;
esac
"""


def pair(*, name: str, base_url: str, label: str) -> str:
    """Wait for T3 inside the sandbox, publish its URL, then mint a T3 Pairing URL."""
    runtime = """import json, pathlib, sys
base = pathlib.Path('/sandbox/.t3')
base.mkdir(parents=True, exist_ok=True)
(base / 'public_url').write_text(sys.argv[1] + '\\n')
runtime = base / 'userdata' / 'server-runtime.json'
if runtime.is_file():
    data = json.loads(runtime.read_text())
    data['devUrl'] = sys.argv[1]
    runtime.write_text(json.dumps(data, indent=2))
"""
    readiness = f"""for _ in $(seq 1 90); do
  if [ -f /sandbox/.factory-ready ]; then printf '%s\\n' {T3_READY!r}; exit 0; fi
  for file in /sandbox/.factory-startup.log /sandbox/.t3/serve.log; do
    if [ -f "$file" ]; then tail -n 2 "$file" 2>/dev/null || true; fi
  done
  sleep 2
done
printf '%s\\n' {T3_NOT_READY!r}
tail -n 100 /sandbox/.factory-startup.log 2>/dev/null || true
tail -n 100 /sandbox/.t3/serve.log 2>/dev/null || true
exit 1
"""
    return f"""set -euo pipefail
{_PATH}
name={shlex.quote(name)}
printf '%s t3\\n' {PHASE!r}
printf 'factory: waiting for T3 Code inside the sandbox\\n'
if ! openshell sandbox exec -n "$name" --no-login-shell -- bash -c {shlex.quote(readiness)}; then
  printf 'factory: T3 Code did not become ready\\n'
  exit 1
fi
printf 'factory: T3 Code is ready; attaching the sandbox URL\\n'
openshell sandbox exec -n "$name" --no-login-shell -- python3 -c {shlex.quote(runtime)} {shlex.quote(base_url)}
printf '%s pair\\n' {PHASE!r}
printf 'factory: minting the T3 Pairing URL\\n'
printf '%s\\n' {PAIR_BEGIN!r}
pairing=""
for _ in $(seq 1 30); do
  if pairing="$(openshell sandbox exec -n "$name" --no-login-shell --env HOME=/sandbox -- \\
    /usr/local/bin/t3 auth pairing create --base-dir /sandbox/.t3 --ttl 24h \\
    --label {shlex.quote(label)} --base-url {shlex.quote(base_url)} --json 2>&1)"; then
    break
  fi
  sleep 2
done
printf '%s\\n' "$pairing"
printf '%s\\n' {PAIR_END!r}
"""


def logs(*, name: str) -> str:
    """Print the sandbox startup and T3 logs, even after the sandbox leaves Ready."""
    inner = (
        'containers="$(docker ps -a --format \'{{.ID}} {{.Names}}\' --filter "name=$name" 2>/dev/null || true)"; '
        'printf \'%s\\n\' "$containers" | while read -r container container_name; do '
        '[ -n "$container" ] || continue; '
        'case "$container_name" in *-supervisor) continue;; esac; '
        'docker logs --tail 200 "$container" 2>&1 | grep -E "factory:|fatal:|Cloning|T3 Code did not become ready" || true; '
        'docker exec "$container" sh -c \'for file in /sandbox/.factory-startup.log /sandbox/.t3/serve.log; do '
        'if [ -f "$file" ]; then printf "== %s\\n" "$file"; tail -n 80 "$file"; fi; done\' 2>/dev/null || true; '
        "done"
    )
    return f"""set -uo pipefail
{_PATH}
name={shlex.quote(name)}
printf '%s\\n' {LOGS!r}
{inner}
"""


def cleanup(*, name: str, port: int | None = None) -> str:
    """Stop the create/forward, delete the sandbox, and retry until it is really gone.

    Killing the SSH channel does not guarantee that the remote `openshell sandbox
    create` has stopped. Kill that process by name, then delete and re-check; a
    sandbox that appears after the first delete is removed by a later pass.
    """
    forward = ""
    if port:
        forward = f"openshell forward stop {int(port)} {shlex.quote(name)} 2>&1 || true; "
    pid_file = "$HOME/.cache/software-factory/openshell-forwards/" + shlex.quote(name) + ".pid"
    stop_pid = (
        f"pid_file={pid_file}; "
        'if [ -r "$pid_file" ]; then '
        'pid="$(cat "$pid_file")"; '
        'if [ -n "$pid" ] && tr "\\0" " " <"/proc/$pid/cmdline" 2>/dev/null | grep -q "openshell forward service"; then '
        'kill "$pid" 2>/dev/null || true; '
        'fi; '
        'rm -f "$pid_file"; '
        'fi; '
    )
    kill_create = (
        'if command -v pkill >/dev/null 2>&1; then '
        f'pkill -f "[o]penshell sandbox create --name {shlex.quote(name)}" 2>/dev/null || true; '
        "fi; "
    )
    return f"""set -uo pipefail
{_PATH}
{kill_create}for _ in $(seq 1 15); do
  {forward}{stop_pid}openshell sandbox delete {shlex.quote(name)} >/dev/null 2>&1 || true
  if ! openshell sandbox list 2>/dev/null | grep -Fq {shlex.quote(name)}; then
    printf 'factory: sandbox {name} removed\\n'
    exit 0
  fi
  sleep 2
done
printf 'factory: sandbox {name} is still present after cleanup\\n' >&2
openshell sandbox list 2>&1 | grep -F {shlex.quote(name)} || true
exit 1
"""
