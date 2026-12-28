# The pinned T3 Code release, shared by the Factory Backend and the Factory Host server.
FROM debian:bookworm-slim AS t3-runtime
ARG T3_VERSION=0.1.15
ARG T3_SHA256=ea80913cdfb6c823614cac110dc86b32dc7a9fb3369cedacea029ef08414e7a4
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates \
    && curl -fsSL "https://github.com/pingdotgg/t3code/releases/download/v${T3_VERSION}/t3-${T3_VERSION}-linux-x64.tar.gz" -o /tmp/t3.tar.gz \
    && echo "${T3_SHA256}  /tmp/t3.tar.gz" | sha256sum -c - \
    && mkdir -p /opt/t3 \
    && tar -xzf /tmp/t3.tar.gz -C /opt/t3 --strip-components=1 \
    && rm /tmp/t3.tar.gz \
    && rm -rf /var/lib/apt/lists/*

FROM python:3.12-slim AS backend-base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/sandboxes \
    AGY_CLI_DISABLE_AUTO_UPDATE=1 \
    OPENCODE_DISABLE_AUTOUPDATE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    openssh-client \
    git \
    gnupg \
    && rm -rf /var/lib/apt/lists/*

# Pinned official Node.js release matching the sandbox image, verified by SHA-256 and size before extracting into /usr
ARG NODE_VERSION=24.24.0
ARG NODE_SHA256=dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937
ARG NODE_SIZE_BYTES=58536341
RUN curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.gz" -o /tmp/node.tar.gz \
    && echo "${NODE_SHA256}  /tmp/node.tar.gz" | sha256sum -c - \
    && test "$(stat -c %s /tmp/node.tar.gz)" -eq "${NODE_SIZE_BYTES}" \
    && tar -xzf /tmp/node.tar.gz -C /usr --strip-components=1 --no-same-owner --exclude='*/CHANGELOG.md' --exclude='*/LICENSE' --exclude='*/README.md' \
    && rm -f /tmp/node.tar.gz

# Pinned SOPS binary matching sandbox containers, verified against its SHA-256 before it is installed (ADR 0131 decision 4)
ARG SOPS_SHA256=e5bec3346a873ae91d871550f3e698c1aad962aff462a080e40f25fde17fef6b
RUN curl -fsSL https://github.com/getsops/sops/releases/download/v3.13.3/sops-v3.13.3.linux.amd64 -o /tmp/sops \
    && echo "${SOPS_SHA256}  /tmp/sops" | sha256sum -c - \
    && install -m 0755 /tmp/sops /usr/local/bin/sops \
    && rm -f /tmp/sops

# OpenCode CLI for the OpenCode Writing Model (Scratchpad Issue drafting, ADR 0115): the npm package the official
# installer downloads, verified against its sha512 before extraction
ARG OPENCODE_SHA512=e297e99b4aa662eac53d625edf47affe1c3a053b9bd2681d2e4060aae913b10c703a1fc3205d1eac9b01d2649b4fa5523094bc8bf6721e530e41502f49f6ef44
RUN curl -fsSL https://registry.npmjs.org/@opencode/cli-linux-x64/-/cli-linux-x64-2.6.7.tgz -o /tmp/opencode.tgz \
    && echo "${OPENCODE_SHA512}  /tmp/opencode.tgz" | sha512sum -c - \
    && tar -xzf /tmp/opencode.tgz -C /tmp package/bin/opencode \
    && install -D -m 0755 /tmp/package/bin/opencode /root/.opencode/bin/opencode \
    && ln -sf /root/.opencode/bin/opencode /usr/local/bin/opencode \
    && rm -rf /tmp/opencode.tgz /tmp/package

# Provider CLIs for in-process quota refresh and profile login verification. Each npm tarball is verified against its
# sha512 (the registry's integrity value) before npm installs it (ADR 0039).
ARG CODEX_SHA512=d48385ccbd9783cead2ddc3a903a371a829b91010d8108bb4c8eab944bcdd77d91ee7812c3b48d3884284dc9cacd2659f247fd37d1b29c2c1e4a86856ea93612
ARG CLAUDE_CODE_SHA512=b6f4a1e9b2ef11b77dec03c3df5027a233ab442dc099c463e51f2c17c408422b6edf1dae70e6f590a9939060f0e35923bdaf821897e992dfb0628ba4eb2bf9e9
ARG VERCEL_SHA512=8061d7bddf8735831613fc5051f16427b812fca02b099b3279ea17d3229cd0c0b25d3901590a33b2f68b85957217e788f716b82289e896a31e14f360fc4564b9
RUN curl -fsSL https://registry.npmjs.org/@openai/codex/-/codex-0.171.0.tgz -o /tmp/codex.tgz \
    && echo "${CODEX_SHA512}  /tmp/codex.tgz" | sha512sum -c - \
    && npm install -g /tmp/codex.tgz \
    && rm -f /tmp/codex.tgz \
    && curl -fsSL https://registry.npmjs.org/@anthropic-ai/claude-code/-/claude-code-2.1.332.tgz -o /tmp/claude-code.tgz \
    && echo "${CLAUDE_CODE_SHA512}  /tmp/claude-code.tgz" | sha512sum -c - \
    && npm install -g /tmp/claude-code.tgz \
    && rm -f /tmp/claude-code.tgz \
    && curl -fsSL https://registry.npmjs.org/vercel/-/vercel-69.1.0.tgz -o /tmp/vercel.tgz \
    && echo "${VERCEL_SHA512}  /tmp/vercel.tgz" | sha512sum -c - \
    && npm install -g /tmp/vercel.tgz \
    && rm -f /tmp/vercel.tgz \
    && curl -fsSL https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.29-4984632496750592/linux-x64/cli_linux_x64.tar.gz -o /tmp/antigravity.tar.gz \
    && echo "c1a8daa2fba8a7e03d2281c524bf48ff8f76d83d8f91b8dda24d9638b913eed3c98a83bc7b2d3e46ca285ce908bc363ac0d04332a37b53ffa24bab989f892c26  /tmp/antigravity.tar.gz" | sha512sum -c - \
    && tar -xzf /tmp/antigravity.tar.gz -C /usr/local/bin \
    && chmod 0755 /usr/local/bin/antigravity \
    && rm -f /tmp/antigravity.tar.gz

COPY --from=t3-runtime /opt/t3 /opt/t3
RUN ln -sf /opt/t3/t3 /usr/local/bin/t3

WORKDIR /app

# Install Python runtime and docs dependencies from the committed hash-verified lock (ADR 0248).
# Keep them in the backend-base stage so the `api` and `t3-host` images inherit them, and the host
# service installer uses the same lock.
COPY requirements-host.lock /app/requirements-host.lock
RUN pip install --no-cache-dir --require-hashes -r requirements-host.lock

COPY pyproject.toml GLOSSARY.md /app/
COPY sandboxes /app/sandboxes
COPY scripts /app/scripts
COPY app-template /app/app-template
RUN pip install --no-cache-dir --no-deps /app

FROM backend-base AS api
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --retries=5 --start-period=15s \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["uvicorn", "sandbox.server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]

# Persistent native T3 Code Server for administering the Factory Host itself.
FROM backend-base AS t3-host
RUN apt-get update && apt-get install -y --no-install-recommends docker.io \
    && rm -rf /var/lib/apt/lists/*
ENV HOME=/host/root \
    T3CODE_HOME=/state \
    WORKSTATION_KIND=factory-host \
    WORKSTATION_BACKEND=host \
    WORKSTATION_ISOLATION=none \
    WORKSTATION_CONTEXT_FILE=/etc/factory/workstation.json \
    WORKSTATION_CONTEXT_MARKDOWN=/etc/factory/workstation.md \
    WORKSTATION_CAPABILITIES=docker,factory-host,t3
COPY sandboxes/t3-host/entrypoint.sh /usr/local/bin/factory-t3-host-entrypoint
RUN chmod 0755 /usr/local/bin/factory-t3-host-entrypoint
ENTRYPOINT ["/usr/local/bin/factory-t3-host-entrypoint"]
