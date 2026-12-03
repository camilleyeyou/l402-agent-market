# The page, built and served from docker-compose: no Node needed on the host.
#   build:   a pinned Node image runs `npm ci` (exact pins from the lockfile)
#            and `npm run build` (tsc + vite build) -> /web/dist
#   runtime: a pinned, non-root nginx serves /web/dist on :8080 and proxies
#            /api/* to the buyer agent (see nginx.conf)
# Tests: docker build --target test -t l402-agent-market/web:test web && docker run --rm l402-agent-market/web:test
FROM node:24.13.0-bookworm-slim@sha256:4660b1ca8b28d6d1906fd644abe34b2ed81d15434d26d845ef0aced307cf4b6f AS deps
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-fund --no-audit --loglevel=error
COPY . .

FROM deps AS test
CMD ["npm", "test"]

FROM deps AS build
RUN npm run build

# Runtime (default target, last stage).
FROM nginxinc/nginx-unprivileged:1.30.6-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03 AS runtime
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 8080
