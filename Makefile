# l402-agent-market: an AI agent buys documents over Lightning (regtest only).
#
#   make setup   # .env from .env.example, pull and build the images
#   make up      # regtest network, channel, paywall, agent, page
#   make demo    # one task end to end, prints the report
#                #   (make demo BUDGET=30 shows the wallet's refusal)
#   make down    # stop everything; regtest data is kept for the next `make up`
#   make test    # unit tests in Docker (pricer, seller API, agent, page, MCP server); no node, no key
#   make clean   # stop and delete all regtest data (a fresh chain next time)
#
# Needs Docker (with Compose v2), make, curl and python3. No Node, no
# Anthropic key: without a key the agent runs in scripted mode with real
# payments. Open http://127.0.0.1:8080 to watch.

SHELL := /bin/bash
COMPOSE := docker compose
WEB_URL := http://127.0.0.1:8080

.PHONY: setup up demo down test clean

.env:
	cp .env.example .env
	@echo "Wrote .env from .env.example (no Anthropic key: scripted mode)."

setup: .env
	$(COMPOSE) pull --quiet bitcoind lnd-seller lnd-buyer aperture buyer-tls
	$(COMPOSE) build pricer seller-api buyer-agent web
	docker build -q -t l402-agent-market/mcp-server:stretch2 mcp-server

up: .env
	infra/scripts/init-network.sh
	@echo
	@echo "==> Starting the buyer agent and the page"
	@$(COMPOSE) up -d --quiet-pull --wait buyer-agent web || { \
	  echo; echo "The agent or the page did not become healthy. Agent log:"; \
	  $(COMPOSE) logs --tail 20 buyer-agent; exit 1; }
	@echo
	@echo "Agent: $$(curl -s http://127.0.0.1:8090/health)"
	@echo "Ready. Open $(WEB_URL), or run: make demo"

demo:
	scripts/demo.sh

down:
	$(COMPOSE) --profile tools down

test:
	@set -eo pipefail; \
	for svc in pricer seller-api buyer-agent web mcp-server; do \
	  echo "==> $$svc"; \
	  docker build -q --target test -t l402-agent-market/$$svc:test $$svc > /dev/null; \
	  docker run --rm l402-agent-market/$$svc:test 2>&1 | tail -4; \
	done

# Deletes the regtest chain, wallets and channel (test data only).
clean:
	$(COMPOSE) --profile tools down --volumes --remove-orphans
