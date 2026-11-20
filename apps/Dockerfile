# Builds one QueueBrew web surface (ticket, staff, or admin) from the Bun workspace.
# Build from the repository root: docker build -f apps/Dockerfile --build-arg APP=ticket .
FROM oven/bun:1.4.2 AS base
WORKDIR /app
COPY package.json bun.lock ./
COPY apps/admin/package.json apps/admin/
COPY apps/staff/package.json apps/staff/
COPY apps/ticket/package.json apps/ticket/
COPY packages/shared/package.json packages/shared/
COPY tests/e2e/package.json tests/e2e/
RUN bun install --frozen-lockfile
COPY packages packages
COPY apps apps
ARG APP=ticket
ENV APP=${APP}
WORKDIR /app/apps/${APP}

FROM base AS development
CMD ["bun", "run", "dev"]

FROM base AS production
# Server-side only: the Next.js rewrites proxy /api/* to this origin.
ARG API_INTERNAL_URL=http://api:8080
ENV API_INTERNAL_URL=${API_INTERNAL_URL}
RUN bun run build
ENV NODE_ENV=production
CMD ["bun", "run", "start"]
