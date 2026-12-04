# The l402-notes MCP server (stdio), built and run in Docker: no Node on the host.
#   deps:    pinned Node; `npm ci` from the lockfile, then `npm audit signatures`
#            (registry signatures + the SDK's SLSA provenance, see decisions.md)
#   test:    typecheck + vitest with FakePaymentClient (no node, no network)
#   runtime: compiled JS, production deps only, runs as nobody
# Tests: docker build --target test -t l402-agent-market/mcp-server:test mcp-server && docker run --rm l402-agent-market/mcp-server:test
# Run:   see README ("Use it from Claude Code"); the command must keep -i and no -t.
FROM node:24.13.0-bookworm-slim@sha256:4660b1ca8b28d6d1906fd644abe34b2ed81d15434d26d845ef0aced307cf4b6f AS deps
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-fund --no-audit --loglevel=error && npm audit signatures
COPY tsconfig.json tsconfig.build.json vitest.config.ts ./
COPY src ./src
COPY test ./test

FROM deps AS test
ENV NO_COLOR=1
CMD ["sh", "-c", "npm run --silent typecheck && npm test"]

FROM deps AS build
RUN npm run build && npm prune --omit=dev --no-fund --no-audit

# Runtime (default target, last stage).
FROM node:24.13.0-bookworm-slim@sha256:4660b1ca8b28d6d1906fd644abe34b2ed81d15434d26d845ef0aced307cf4b6f AS runtime
WORKDIR /app
# lnd-buyer's REST cert is a CA-signed leaf; Node's fetch (used by the SDK's
# WASM build) trusts the CA from here. Read once at process start.
ENV NODE_ENV=production \
    NODE_EXTRA_CA_CERTS=/agent-creds/ca.pem
COPY --from=build /app/package.json ./
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/dist ./dist
# nobody, as the buyer agent: reads the pay-only macaroon from agent-creds.
USER 65534:65534
# The SDK's npm build imports its .wasm as an ES module (Node 24: works,
# with an ExperimentalWarning on stderr that this flag silences).
ENTRYPOINT ["node", "--disable-warning=ExperimentalWarning", "dist/index.js"]
