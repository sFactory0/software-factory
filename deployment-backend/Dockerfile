FROM node:24-bookworm-slim AS node

FROM python:3.12-slim AS base
ARG FACTORY_REVISION=unknown
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 FACTORY_REVISION=${FACTORY_REVISION}
WORKDIR /app
COPY --from=node /usr/local/ /usr/local/
RUN apt-get update && apt-get install -y --no-install-recommends \
    git openssh-client ca-certificates age \
    && rm -rf /var/lib/apt/lists/* \
    && npm install --global wrangler@4 vercel@69.1.0
COPY pyproject.toml readme.md ./
COPY sandboxes ./sandboxes
RUN pip install --no-cache-dir .

FROM base AS api
EXPOSE 8000
CMD ["python", "-m", "sandbox.deployment_host._server"]

FROM base AS worker
RUN pip install --no-cache-dir zensical
ENTRYPOINT ["python", "-m", "sandbox.deployment_host._worker"]
