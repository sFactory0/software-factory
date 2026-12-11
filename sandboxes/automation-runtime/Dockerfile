ARG NODE_MAJOR=24
ARG PYTHON_VERSION=3.12
FROM node:${NODE_MAJOR}-bookworm-slim AS node

FROM python:${PYTHON_VERSION}-slim-bookworm AS base

ARG T3_VERSION=0.1.15
ARG T3_SHA256=ea80913cdfb6c823614cac110dc86b32dc7a9fb3369cedacea029ef08414e7a4
ARG PNPM_VERSION=12.25.1
ENV HOME=/home/automation \
    T3CODE_HOME=/state/t3 \
    AGY_CLI_DISABLE_AUTO_UPDATE=1

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -sf ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -sf ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/*
RUN npm install --global pnpm@${PNPM_VERSION}
RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh \
    && uv --version
RUN curl -fsSL "https://github.com/pingdotgg/t3code/releases/download/v${T3_VERSION}/t3-${T3_VERSION}-linux-x64.tar.gz" -o /tmp/t3.tar.gz \
    && echo "${T3_SHA256}  /tmp/t3.tar.gz" | sha256sum -c - \
    && mkdir -p /opt/t3 \
    && tar -xzf /tmp/t3.tar.gz -C /opt/t3 --strip-components=1 \
    && ln -s /opt/t3/t3 /usr/local/bin/t3 \
    && rm /tmp/t3.tar.gz
RUN curl -fsSL https://opencode.ai/v2/install | HOME=/opt/opencode bash \
    && ln -s /opt/opencode/.opencode/bin/opencode /usr/local/bin/opencode \
    && chmod -R a+rX /opt/opencode
RUN useradd --create-home --uid 10001 automation \
    && mkdir -p /state/t3 /workspace /root/.config/opencode \
    && chmod 0755 /root/.config/opencode \
    && chown -R automation:automation /home/automation /state /workspace
RUN mkdir -p /etc/codex /etc/claude-code
COPY sandboxes/automation-runtime/control.mjs /opt/factory-runtime/control.mjs
COPY sandboxes/shared/repo_bootstrap.py /usr/local/bin/repo-bootstrap
RUN chmod 0755 /usr/local/bin/repo-bootstrap

USER automation
WORKDIR /workspace
ENTRYPOINT ["t3", "serve", "--base-dir", "/state/t3", "--host", "127.0.0.1", "--port", "3775", "/workspace"]

FROM base AS verification
COPY --chown=automation:automation sandboxes/automation-runtime/verification /opt/factory-verification
RUN chmod +x /opt/factory-verification/*.mjs \
    && ln -s antigravity.mjs /opt/factory-verification/agy

FROM base AS runtime
USER root
RUN npm install --global @openai/codex@0.171.0 @anthropic-ai/claude-code@2.1.332 \
    && curl -fsSL https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.15-5514532022517760/linux-x64/cli_linux_x64.tar.gz -o /tmp/antigravity.tar.gz \
    && echo "af3f0be58b8475940d79f9abea19e762ecc3d265ea9f56cff8dd805e27ba299b44a305a79504a7ffe6ebdfa29a294c56edc4caed1875990bfaf2fef1508ec8b0  /tmp/antigravity.tar.gz" | sha512sum -c - \
    && tar -xzf /tmp/antigravity.tar.gz -C /usr/local/bin \
    && chmod 0755 /usr/local/bin/antigravity \
    && rm /tmp/antigravity.tar.gz
USER automation
