FROM node:22-bookworm-slim AS build

WORKDIR /app

ARG BACKEND_URL=http://api:8000
ARG APP_VERSION=local
ARG UPDATE_ENABLED=false
ENV BACKEND_URL=$BACKEND_URL
ENV NEXT_PUBLIC_APP_VERSION=$APP_VERSION
ENV NEXT_PUBLIC_UPDATE_ENABLED=$UPDATE_ENABLED

COPY package.json package-lock.json ./
RUN npm ci

COPY . ./
RUN mkdir -p public \
    && printf '{"version":"%s"}\n' "$APP_VERSION" > public/build-info.json \
    && npm run build

FROM node:22-bookworm-slim AS runtime

ENV NODE_ENV=production \
    PORT=3000 \
    HOSTNAME=0.0.0.0

WORKDIR /app

COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
COPY --from=build /app/public ./public

EXPOSE 3000

CMD ["node", "server.js"]
