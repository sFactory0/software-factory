FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/sandboxes \
    AGY_CLI_DISABLE_AUTO_UPDATE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    openssh-client \
    git \
    gnupg \
    && curl -fsSL https://deb.nodesource.com/setup_24.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# Pinned SOPS binary matching sandbox containers
RUN curl -fsSL https://github.com/getsops/sops/releases/download/v3.13.3/sops-v3.13.3.linux.amd64 -o /usr/local/bin/sops \
    && chmod +x /usr/local/bin/sops

# OpenCode binary for the OpenCode Writing Model (Scratchpad Issue drafting, ADR 0115)
RUN curl -fsSL https://opencode.ai/v2/install | bash \
    && ln -sf /root/.opencode/bin/opencode /usr/local/bin/opencode

# Provider CLIs for in-process quota refresh and profile login verification
RUN npm install -g @openai/codex@0.171.0 @anthropic-ai/claude-code@2.1.332 \
    && curl -fsSL https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.15-5514532022517760/linux-x64/cli_linux_x64.tar.gz -o /tmp/antigravity.tar.gz \
    && echo "af3f0be58b8475940d79f9abea19e762ecc3d265ea9f56cff8dd805e27ba299b44a305a79504a7ffe6ebdfa29a294c56edc4caed1875990bfaf2fef1508ec8b0  /tmp/antigravity.tar.gz" | sha512sum -c - \
    && tar -xzf /tmp/antigravity.tar.gz -C /usr/local/bin \
    && chmod 0755 /usr/local/bin/antigravity \
    && rm -f /tmp/antigravity.tar.gz

WORKDIR /app

# Install Python runtime dependencies before copying sources to maximize build layer caching
RUN pip install --no-cache-dir \
    "modal>=1.6.4" \
    "qrcode>=7.4.2" \
    "fastapi>=0.100.0" \
    "uvicorn>=0.30.0" \
    "pydantic>=2.0.0" \
    "httpx>=0.27.0" \
    "python-dotenv>=1.0.0" \
    "PyYAML>=6.0.2"

COPY pyproject.toml GLOSSARY.md /app/
COPY sandboxes /app/sandboxes
COPY app-template /app/app-template
RUN pip install --no-cache-dir --no-deps /app

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --retries=5 --start-period=15s \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["uvicorn", "sandbox.server:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
