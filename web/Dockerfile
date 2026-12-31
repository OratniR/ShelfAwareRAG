# =============================================================
# Next.js 15 Standalone Dockerfile (ARM64 / Raspberry Pi 5 Optimized)
# =============================================================

FROM node:22.14-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci || npm install

FROM node:22.14-alpine AS builder
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
# Guard against OOM when building directly on Raspberry Pi 5
ENV NODE_OPTIONS="--max-old-space-size=1536"
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:22.14-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV PORT=3000
ENV HOSTNAME="0.0.0.0"

COPY --from=builder /app/public ./public
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static

EXPOSE 3000
CMD ["node", "server.js"]
