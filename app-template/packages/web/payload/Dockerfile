# Project-owned starter file. Expects the workspace layout of the App Template: the web
# app in apps/web, a committed pnpm-lock.yaml, and `output: "standalone"` in its
# Next config. Per-project values arrive through the runtime environment, never
# as edits to this file. The Node major follows the shared sandbox image.
FROM node:24-alpine AS base
RUN apk add --no-cache libc6-compat openssl
RUN corepack enable && corepack prepare pnpm@12.25.1 --activate
WORKDIR /app

FROM base AS builder
WORKDIR /app
COPY . .

ENV NEXT_TELEMETRY_DISABLED=1

RUN pnpm install --frozen-lockfile
ENV NODE_ENV=production
RUN pnpm build
RUN mkdir -p /app/apps/web/public /app/apps/web/scripts /app/apps/web/drizzle
# Trace the migration entry point with Next's bundled nft tracer. The shared
# migration SQL is loaded from a URL relative to @repo/db at runtime, so include
# that package's migrations explicitly as well as the traced imports.
RUN node --input-type=module <<'NODE'
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const root = '/app';
const entry = path.join(root, 'apps/web/scripts/migrate.mjs');
const require = createRequire(path.join(root, 'apps/web/package.json'));
const { nodeFileTrace } = require('next/dist/compiled/@vercel/nft');
const traced = await nodeFileTrace([entry], { base: root, processCwd: path.join(root, 'apps/web') });
const files = new Set([...traced.fileList].map(file => path.relative(root, path.resolve(root, file))));
const dbPackage = fs.realpathSync(require.resolve('@repo/db/package.json'));
files.add(path.relative(root, dbPackage));
const migrations = path.relative(root, path.join(path.dirname(dbPackage), 'migrations'));
files.add(migrations);
fs.writeFileSync('/tmp/migrate-files.list', [...files].sort().join('\n') + '\n');
NODE
RUN tar -cf /tmp/migrate-files.tar -C /app -T /tmp/migrate-files.list

FROM node:24-alpine AS runner
RUN apk add --no-cache libc6-compat openssl curl
WORKDIR /app

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV PORT=3000
ENV HOSTNAME="0.0.0.0"

COPY --from=builder /app/apps/web/.next/standalone ./
COPY --from=builder /app/apps/web/.next/static ./apps/web/.next/static
COPY --from=builder /app/apps/web/public ./apps/web/public
# Next's standalone trace follows the web server, not the separately invoked
# migration command. Add only the migration entry point's traced files, plus
# the shared SQL folder and the project's SQL folder.
COPY --from=builder /tmp/migrate-files.tar /tmp/migrate-files.tar
RUN tar -xf /tmp/migrate-files.tar -C /app && rm /tmp/migrate-files.tar
COPY --from=builder /app/apps/web/drizzle ./apps/web/drizzle

EXPOSE 3000
CMD ["node", "apps/web/server.js"]
