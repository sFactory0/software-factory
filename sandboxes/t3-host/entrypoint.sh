#!/bin/sh
# Write the Factory Host's Workstation Context before the persistent T3 server starts.
set -eu

hostname="$(hostname 2>/dev/null || echo factory-host)"
mkdir -p /etc/factory
cat >/etc/factory/workstation.json <<EOF
{
  "kind": "factory-host",
  "label": "Factory Host",
  "backend": "host",
  "isolation": "none",
  "hostname": "$hostname",
  "resources": {"cpu": {"request": "unknown", "limit": "unknown"}, "memory": {"request_mib": "unknown", "limit_mib": "unknown"}, "burst": "unknown"},
  "capabilities": ["docker", "factory-host", "t3"],
  "access": {"factory_host": "admin"}
}
EOF
cat >/etc/factory/workstation.md <<EOF
## Workstation Context

You are on the **Factory Host**, the VPS that administers the factory.

- Kind: \`factory-host\`
- Backend: \`host\`
- Isolation: \`none\`
- Hostname: \`$hostname\`
- Capabilities: \`docker\`, \`factory-host\`, \`t3\`
- CPU: request unknown, limit unknown
- Memory: request unknown, limit unknown
- Burst: unknown

This identity describes where you run, not what you may access. Factory Host credentials belong to this host; never copy them into a project's sandbox or deployed runtime.
EOF
for target in /host/root/.config/opencode/AGENTS.md /host/root/.codex/AGENTS.md /host/root/.claude/CLAUDE.md; do
	mkdir -p "$(dirname "$target")"
	touch "$target"
	if ! grep -q '^## Workstation Context' "$target" 2>/dev/null; then
		printf '\n' >>"$target"
		cat /etc/factory/workstation.md >>"$target"
	fi
done
export WORKSTATION_KIND=factory-host
export WORKSTATION_LABEL="Factory Host"
export WORKSTATION_BACKEND=host
export WORKSTATION_ISOLATION=none
export WORKSTATION_CONTEXT_FILE=/etc/factory/workstation.json
export WORKSTATION_CONTEXT_MARKDOWN=/etc/factory/workstation.md
export WORKSTATION_CAPABILITIES=docker,factory-host,t3
export WORKSTATION_ACCESS_FACTORY_HOST=admin
export WORKSTATION_CPU_REQUEST=unknown
export WORKSTATION_CPU_LIMIT=unknown
export WORKSTATION_MEMORY_REQUEST_MIB=unknown
export WORKSTATION_MEMORY_LIMIT_MIB=unknown
export WORKSTATION_BURST=unknown

exec t3 serve --base-dir /state --host 0.0.0.0 --port 3775 --mode web /host/root
