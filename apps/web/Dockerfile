FROM oven/bun:1.4.2 AS base
WORKDIR /app
COPY package.json bun.lock ./
RUN bun install --frozen-lockfile
COPY . .
EXPOSE 3000

FROM base AS development
CMD ["bun", "run", "dev"]

FROM base AS production
RUN bun run build
ENV NODE_ENV=production
CMD ["bun", "run", "start"]
