# syntax=docker/dockerfile:1

# --- Build ---------------------------------------------------------------
FROM node:24-alpine AS build

# pnpm is the only package manager in this image. Corepack resolves the exact
# version from package.json's `packageManager` field, so the lockfile and the
# tool that reads it cannot drift apart.
#
# The download prompt must be disabled: a Docker build has no TTY, and corepack
# would otherwise stop waiting for a confirmation it can never receive.
RUN corepack enable
ENV COREPACK_ENABLE_DOWNLOAD_PROMPT=0

# Non-interactive, and pnpm refuses to rewrite a lockfile that disagrees with
# package.json instead of silently resolving new versions.
ENV CI=true

WORKDIR /app

# Dependencies first: the layer is reused until the manifest, lockfile or
# install policy changes. The install policy files are copied on purpose --
# .npmrc and pnpm-workspace.yaml carry the supply-chain rules, so a build
# without them would not be the same install.
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .npmrc ./
RUN pnpm install --frozen-lockfile

COPY . .
RUN pnpm run build

# --- Serve ---------------------------------------------------------------
FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=5 \
    CMD wget --quiet --tries=1 --spider http://127.0.0.1/ || exit 1
