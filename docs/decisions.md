# Decisions

Phase 0 answers, checked against the source on 2026-12-02. Links are pinned to
the commits read:

- aperture `6f2a6f0` (main). Newest Docker image is `v0.6.3`; tag `v0.6.4` has no image yet.
- L402sdk `ab4d23e` (main), PyPI `l402sdk==0.2.1`, npm `@lightninglabs/l402-ai@0.2.1`
- lightning-agent-tools `a94fcbf` (main)

Phase 1 must re-check anything below that depends on the pinned Aperture image
rather than on `main`.

---

## 1. Aperture network name on regtest

**Answer: `network: "regtest"`.** `simnet` in the sample is only an example value.

- `config.go` accepts `regtest`, `simnet`, `testnet`, `mainnet`, `signet`:
  https://github.com/lightninglabs/aperture/blob/6f2a6f039c0f9a60d5f61d963870e8d4c688fc43/config.go#L67
- The SDK's own regtest test stack uses `network: "regtest"` with
  `macdir: ".../data/chain/bitcoin/regtest"`:
  https://github.com/lightninglabs/L402sdk/blob/ab4d23e958aa6699b17271bb4d6f1bba42d70c05/tests/regtest/aperture/aperture.yaml
- So does the toolkit's regtest template:
  https://github.com/lightninglabs/lightning-agent-tools/blob/a94fcbff33b6ae5a18197908ae7b6f9be1a55592/skills/aperture/templates/aperture-regtest.yaml

**Related finding:** Aperture loads only `invoice.macaroon` from `macdir`
(`aperture.go`, `invoiceMacaroonName`), so mounting the seller's macaroon
directory read-only is enough. It does not need `admin.macaroon`.
https://github.com/lightninglabs/aperture/blob/6f2a6f039c0f9a60d5f61d963870e8d4c688fc43/aperture.go#L113-L115

## 2. Python SDK surface

**Answer: the Python docs are thin, but the binding is small, typed and has
a real regtest integration test. That is enough to build on, so the buyer
stays in Python.** The TypeScript fallback is not needed. (`l402-ai` would be
the better choice only if the agent moved to the Vercel AI SDK.)

The Python API, read from the PyO3 source rather than the README:

```python
from l402 import L402Client, Budget          # pip install l402sdk==0.2.1

client = L402Client.with_lnd_grpc(
    "https://lnd-buyer:10009",                # address
    "/lnd/tls.cert",                          # tls_cert_path
    "/lnd/data/chain/bitcoin/regtest/admin.macaroon",  # macaroon_path
    budget=Budget(per_request_max=25, total_max=500),  # also hourly_max, daily_max, domain_budgets
    max_fee_sats=10,
)
r = client.get(url)            # or client.post(url, body_json_str)
r.status, r.paid, r.cached_token, r.receipt, r.json(), r.headers
client.total_spent(); client.receipts()
```

There is also `with_lnd_rest(url, macaroon_hex, budget=, max_fee_sats=, ca_pem=)`.

> **Phase 3 (2026-12-02):** against our lnd the agent passes `ca.pem` (not
> lnd's own `tls.cert`, which rustls rejects) and a baked pay-only macaroon
> (not `admin.macaroon`). See "Phase 3" below.
Source: https://github.com/lightninglabs/L402sdk/blob/ab4d23e958aa6699b17271bb4d6f1bba42d70c05/crates/l402-python/src/lib.rs#L822-L1010

LangChain tools: `l402_langchain.create_l402_client(backend="lnd-grpc", url=, tls_cert_path=, macaroon_path=, budget={...})`,
then `L402FetchTool(client=client)` (tool name `l402_fetch`; input is a URL string,
or JSON `{"url","body"}` for POST), `L402BudgetTool(client=client)`, and
`PaymentCallbackHandler(on_payment=..., max_payment_alert=..., on_alert=...)`.
https://github.com/lightninglabs/L402sdk/blob/ab4d23e958aa6699b17271bb4d6f1bba42d70c05/packages/l402-langchain/src/l402_langchain/config.py
https://github.com/lightninglabs/L402sdk/tree/ab4d23e958aa6699b17271bb4d6f1bba42d70c05/packages/l402-langchain

Gotchas to design around:

- **The README package names are wrong.** `pip install l402` installs an
  unrelated Fewsats package. The real names are **`l402sdk`** (import `l402`)
  and **`l402sdk-langchain`** (import `l402_langchain`). `l402-langchain` does
  not exist on PyPI. Checked with the PyPI JSON API.
- Calls are **synchronous** (each one blocks on an internal Tokio runtime).
  In async LangGraph nodes, wrap them in `asyncio.to_thread`.
- A budget refusal raises a plain **`ValueError("BudgetExceeded: ...")`**, so
  we match on the prefix. Payment failures raise `RuntimeError("PaymentFailed: ...")`.
- `post` takes only a body string, sent as `application/json`. Custom headers
  cannot be set.
- The token cache is **in memory and keyed by the exact URL string**. The
  Python binding exposes no persistent store, so a restart forgets all tokens.
- Status is alpha (0.2.x). Pin exact versions, with hashes (below).
- The Python binding has **no mock Lightning backend**. `l402-mock` is a Rust
  mock server, and the client still needs a real node to pay.
  **Decided (2026-12-02):** our own small `PaymentClient` interface, a real
  implementation wrapping `L402Client` (it owns `asyncio.to_thread` and the
  `BudgetExceeded` text match), and a fake for unit tests and CI.
  `check-phase3.sh` keeps at least one real paid call on regtest.

**Hash pins (2026-12-02).** `buyer-agent/requirements-l402.txt` pins
`l402sdk==0.2.1` with all 39 file hashes (every wheel plus the sdist),
generated from PyPI's `digests.sha256`. It has no dependencies, so it
installs alone with `pip install --require-hashes`. A `pip download` with
`--require-hashes` verified one wheel on 2026-12-02.
`buyer-agent/requirements-l402-langchain.txt` pins `l402sdk-langchain==0.2.1`
(2 hashes). It needs `langchain-core` and `pydantic`, so in hash-checking
mode it installs only as part of a full hashed lock (phase 3, if used).

**Package provenance (checked 2026-12-02).** PyPI lists
`github.com/lightninglabs/L402sdk` as homepage and repository for both
`l402sdk` and `l402sdk-langchain`, but that is self-declared metadata.
Stronger evidence: lightninglabs/L402sdk CI run
[46647988984](https://github.com/lightninglabs/L402sdk/actions/runs/46647988984)
(push to `main`, commit `ab4d23e`) has jobs "Publish to PyPI", finished
12:54:20 UTC, and "Publish l402-langchain / Publish to PyPI", finished
12:57:02 UTC, on 2026-12-01. PyPI shows `l402sdk` 0.2.1 uploaded at 12:53:23
and `l402sdk-langchain` 0.2.1 at 12:56:59 that day. The workflow uploads
with an API token (`secrets.PYPI_API_TOKEN`), not trusted publishing, so
PyPI has no signed attestation (the provenance endpoint returns 404).

Plan: the agent pays through `PaymentClient` rather than `L402FetchTool`,
so each step can emit the events the screen needs. Keep
`l402sdk-langchain` out unless it saves real code.

## 3. Charging per answer (token reuse)

> **Superseded in part (2026-12-02):** the research below talks about
> `/v1/answer/...`. The decided design sells **one doc per payment** at
> `GET /v1/docs/{doc_id}`; see "Decided" at the end of this section. The
> reasoning (time pass vs metering, per-URL cache, path binding) still holds.

**Answer: neither option fits.** A short timeout sells a time pass: inside the
window, every answer is free. Metering is built for LLM token bundles: it
needs a `"model"` key in the request body, a `pricesrpc` price server
(`meterd`) and per-model token rates. Neither gives one payment per answer.

**Recommendation: give each answer its own URL, e.g. `GET /v1/answer/{doc_id}`,
with a static `price: 25`.** The SDK caches tokens per exact URL, so each new
answer URL gets a fresh 402 and a fresh 25-sat payment. Re-reading an answer
already bought reuses the cached token for free, which is the behaviour we
want. Keep `timeout` modest (e.g. 3600 s) as hygiene.

**Limit, stated plainly:** with a static price, Aperture binds the token to
the *service*, not the path. A client that copied the token by hand could
read other answers with it. Our agent won't, but the server does not enforce
it. lnget makes this visible: it caches **per domain**, so in manual tests a
second answer would go through on the first token.

**Upgrade path if server-side enforcement is wanted:** set
`dynamicprice.enabled: true` (not `metered`). Aperture then names each token's
resource as service name plus request path, so a token works only for the
exact answer it bought. This needs a tiny gRPC server that implements only
`GetPrice`, returning 25. It is Aperture's documented extension point, not a
custom L402 implementation, but it adds one service.

Sources:
- Metering design and the `model` requirement: https://github.com/lightninglabs/aperture/blob/6f2a6f039c0f9a60d5f61d963870e8d4c688fc43/docs/metering.md and the `metered` comment in https://github.com/lightninglabs/aperture/blob/6f2a6f039c0f9a60d5f61d963870e8d4c688fc43/sample-conf.yaml#L341-L368
- Per-path token naming: https://github.com/lightninglabs/aperture/blob/6f2a6f039c0f9a60d5f61d963870e8d4c688fc43/proxy/service.go#L194-L204 and the "Public paths" section of the README
- SDK per-URL cache: https://github.com/lightninglabs/L402sdk/blob/ab4d23e958aa6699b17271bb4d6f1bba42d70c05/crates/l402-core/src/client.rs#L298-L345
- lnget per-domain cache: https://github.com/lightninglabs/lightning-agent-tools/blob/a94fcbff33b6ae5a18197908ae7b6f9be1a55592/skills/lnget/SKILL.md (sections "Token Management" and "L402 Flow")
- Price server API: https://github.com/lightninglabs/aperture/tree/6f2a6f039c0f9a60d5f61d963870e8d4c688fc43/pricesrpc

**Decided (2026-12-02): one payment = one doc.** The paid endpoint is
`GET /v1/docs/{doc_id}` (no query string). It returns the full note
(title, body, source) at a static 25 sats, matched by Aperture
`pathregexp: '^/v1/docs/.*$'`. The seller does search only, with no LLM;
the buyer agent writes the answer from the docs it bought.

- **Phases 1–4 (static price):** enforced by the client. The SDK caches per
  exact URL, so each new doc is one purchase and re-fetching a bought doc
  is free. Phase 2 measures whether a doc A token opens doc B (expected:
  yes) and records the result here.
- **Phase 5 stretch 1 (GetPrice pricer, `dynamicprice.enabled`, capped at
  half a day):** enforced by the server. Aperture binds each token to its
  exact doc path, and the doc A → doc B check must then return 402.

One payment buys one doc in both modes.

MPP "charge" (Aperture's `authscheme: "mpp"`) is single-use per request on
unmetered services, which is exactly per-answer. But the L402 SDK does not
speak the Payment scheme, so it is ruled out for this project.

## 4. What the 402 response contains

From `auth/authenticator.go` and `proxy/proxy.go` (`handlePaymentRequired`),
for a plain HTTP request with MPP off:

- Status `402 Payment Required`.
- **Two** `WWW-Authenticate` headers, in this order:
  `LSAT macaroon="<base64>", invoice="<bolt11>"` (legacy, first on purpose),
  then `L402 macaroon="<base64>", invoice="<bolt11>"`. The parameters are
  identical. The macaroon is **standard base64**, and the regtest invoice
  starts `lnbcrt250n…` for 25 sats.
- `Cache-Control: no-store`, CORS headers, and a `text/plain` body
  `payment required`.
- If MPP were on, a third `WWW-Authenticate: Payment ...` header and an
  RFC 9457 JSON problem body would appear.
- The client then sends `Authorization: L402 <macaroon>:<preimage_hex>`.

Sources:
https://github.com/lightninglabs/aperture/blob/6f2a6f039c0f9a60d5f61d963870e8d4c688fc43/auth/authenticator.go#L94-L132,
https://github.com/lightninglabs/aperture/blob/6f2a6f039c0f9a60d5f61d963870e8d4c688fc43/proxy/proxy.go#L1476-L1595,
https://github.com/lightninglabs/docs.lightning.engineering/blob/master/the-lightning-network/l402/protocol-specification.md

Phase 1 captured a real one: `docs/sample-402.txt` (see "Phase 1" below).

**Related finding: challenge rate limit.** Aperture limits 402 challenges to
**10 per hour per client network** by default (`challengeratelimit`), even
when the key is omitted. Inside Docker the agent is one client, so a demo
that buys more than 10 docs an hour gets `429`. Set it higher (or
`requests: 0`) in our regtest config.
https://github.com/lightninglabs/aperture/blob/6f2a6f039c0f9a60d5f61d963870e8d4c688fc43/sample-conf.yaml#L168-L175

## 5. Lightning docs as the knowledge base

**Decided (2026-12-02):** the knowledge base is original notes written for
this demo, in `seller-api/data/`. No Lightning docs.

**Answer: not cleared. Use your own documents.** The docs site source
(github.com/lightninglabs/docs.lightning.engineering) has no LICENSE file
(GitHub reports `license: null`), and the README and the L402 page carry no
licence or reuse statement. The L402 spec repo (github.com/lightninglabs/L402)
also has no licence. Without a licence, default copyright applies. Quoting
short passages with a link is probably fine, but shipping the docs as a
dataset in a public repo is not something we can assume.
https://docs.lightning.engineering/the-lightning-network/l402

The code repos are fine to depend on: Aperture is MIT and L402sdk is
MIT OR Apache-2.0 (LICENSE files in each repo).

---

## Summary

**Confirmed**
- `network: "regtest"`. Aperture needs only `invoice.macaroon`.
- The Python SDK (`l402sdk==0.2.1`) is usable: `L402Client.with_lnd_grpc(..., budget=Budget(...))`, `get/post`, receipts, `total_spent`.
- The 402 format: two `WWW-Authenticate` headers (LSAT, then L402) carrying a base64 macaroon and a bolt11 invoice.
- Metering and time passes don't give one payment per item. One URL per item does, with the SDK.

**Decided (2026-12-02)**
- One payment = one doc: `GET /v1/docs/{doc_id}` returns the full note. The seller does search only, with no LLM; the agent writes the answer.
- Pay-per-doc is enforced by the client in phases 1–4. The pricer is phase 5 stretch 1, ahead of the MCP server, capped at half a day.
- The knowledge base is original notes written for this demo, at least 12 of them.
- Buyer payments go through our `PaymentClient` (real + fake).
- Check scripts match payments to lnd-seller invoices by payment hash, not by counts or totals.
- `l402sdk` and `l402sdk-langchain` 0.2.1 trace to a lightninglabs/L402sdk CI publish run, and are hash-pinned in `buyer-agent/` (see question 2).

**Still open**
- ~~Behaviour on the pinned image (`v0.6.3`) versus `main`~~: verified in phase 1, as predicted (see "Phase 1" below).
- ~~Whether a doc A token opens doc B~~: measured in phase 2, it does (200, no new payment). See "Phase 2" below.

**Changes applied** (2026-12-02, in docs/architecture.md, CLAUDE.md and prompts/)
1. The paid endpoint is `GET /v1/docs/{doc_id}`, one URL per doc, matched by `^/v1/docs/.*$`.
2. `challengeratelimit` is set explicitly in `infra/aperture/aperture.yaml`.
3. Python package names: `l402sdk` (and `l402sdk-langchain` if used), hash-pinned.
4. The real `PaymentClient` wraps the sync SDK in `asyncio.to_thread` and turns `ValueError("BudgetExceeded…")` into a typed refusal.
5. Step 3 of the flow: the 402 carries two challenge headers (LSAT and L402).
6. `seller-api/data/` holds original notes written for this demo, not the Lightning docs.
7. Phase 5 stretch 1: one extra service, a `GetPrice`-only pricer, for server-side enforcement.
8. Phase 1, 2, 3 and 4 checks match by payment hash.

---

## Phase 1: network and paywall (verified 2026-12-02)

**Aperture image.** `lightninglabs/aperture:v0.6.3@sha256:7413bdabe91615a359e0ab462b06802b8f0ca988b3c2528783774922d35a4082`
(multi-arch index; amd64 `sha256:3f03f19e…`, arm64 `sha256:90d3c75e…`), from
the Docker Hub tags API. Git tag `v0.6.3` (annotated tag object `560177e`) points
at commit `bebc5c3`; the keys below were read at that tag, not main.

**Checked on v0.6.3, as predicted.** `authenticator.network: "regtest"` is a
valid choice ([config.go#L64](https://github.com/lightninglabs/aperture/blob/v0.6.3/config.go#L64)).
Aperture reads only `invoice.macaroon` from `macdir` ([aperture.go#L107](https://github.com/lightninglabs/aperture/blob/v0.6.3/aperture.go#L107)).
`challengeratelimit` takes `requests`, `per`, `burst` ([sample-conf.yaml#L160-L167](https://github.com/lightninglabs/aperture/blob/v0.6.3/sample-conf.yaml#L160-L167),
[proxy/challenge_limit.go](https://github.com/lightninglabs/aperture/blob/v0.6.3/proxy/challenge_limit.go)).

**Rate limit measured.** With the key omitted, a throwaway v0.6.3 instance
returned 402 ten times, then `429 Too Many Requests` with `Retry-After: 360`.
Our config sets `requests: 1000, per: 1h, burst: 1000`; `check-phase1.sh`
fires 15 in a row and gets 15 × 402.

**Free paths are a second service with `auth: "off"`.** `authwhitelistpaths`
only applies to paths the service's own `pathregexp` matches, and the paid
service matches only `^/v1/docs/.*$`. `"off"` is valid in v0.6.3's `ParseLevel`
([auth/config.go](https://github.com/lightninglabs/aperture/blob/v0.6.3/auth/config.go)).

**Aperture sees only two files.** lnd-seller writes to its own volume.
`init-network.sh` copies just `invoice.macaroon` and `tls.cert` into the
`aperture-creds` volume, which Aperture mounts read-only as `/lnd-creds`.

**Nodes.** `bitcoin/bitcoin:32.1` and `lightninglabs/lnd:v0.21.8-beta`, the
same digests as L402sdk's own regtest stack (re-checked on Docker Hub).
Wallets use `noseedbackup=true` (auto-created and auto-unlocked, so init is
rerunnable; regtest only). `tlsextradomain=<service name>` and
`tlsdisableautofill=true`; both certs list `DNS:lnd-seller` / `DNS:lnd-buyer`.
**No `tlsautorefresh`:** tested, it re-issues the cert whenever a container is
recreated (its id/IP are in the SANs), and Aperture's copy then fails with
`x509: certificate signed by unknown authority` (HTTP 500 instead of 402).
Without it the cert survives `docker compose down`/`up`. `init-network.sh`
re-copies it to Aperture on every run anyway.
Gotcha: in lnd v0.21 `listchannels` `chan_id` is a hex id; `scid` is the
numeric short channel id.

**402 vs prediction.** Matches §4: two headers, LSAT then L402, the same
base64 macaroon and the same `lnbcrt250n…` invoice, `Cache-Control: no-store`,
`text/plain` body `payment required`. Differences, all cosmetic: Go writes the
header name as `Www-Authenticate` (checks must match case-insensitively), and
there is an extra `X-Content-Type-Options: nosniff`. The seller invoice memo
is `L402`. Raw capture: `docs/sample-402.txt`.

**lnget.** Pinned at `v1.1.0` (commit `c855f41`). Built from a tag checkout
because its go.mod has a `replace` directive, so `go install …@v1.1.0` fails.
It runs from a `scratch` image (static, CGO off), which needs a `/tmp` for
token files. Its v1.1.0 config struct has real yaml tags (`tls_cert`,
`macaroon`, `network`), so the SKILL.md warning about `config init` key names
doesn't apply; we write the config by hand anyway.
[config/config.go](https://github.com/lightninglabs/lnget/blob/v1.1.0/config/config.go)

**How the check finds lnget's payment.** lnget's `--json` result has no
payment hash, but its token store does: `lnget tokens show aperture:8081 --json`
→ `payment_hash` (the domain key keeps non-standard ports). The check
clears that token first, so every run pays again, then asserts the hash is
`SUCCEEDED` on lnd-buyer and `SETTLED` at 25 sats on lnd-seller.

**lnget quirks.** `-o` must be a relative path (the container's working dir
is `/tmp`). `--json --print-body` embeds the response body in the JSON. The
v1.1.0 events DB logs a migration error on reruns ("duplicate column name:
scheme"), so `events.enabled: false`.

---

## Phase 2: Knowledge API (verified 2026-12-02)

**Notes.** 14 original notes written for this demo in `seller-api/data/`, one
file per note (`# Title`, `Source:` line, `Summary:` line, body). Source and
Summary are metadata, stripped from the returned body. The doc_id is the file
name without `.md`. Highest pairwise tf-idf cosine is 0.19
(multi-hop ~ preimage), median 0.03, so no two notes are near-duplicates.

**Search index: pure-Python BM25, built at image build time.** No new
runtime packages, which keeps the `--no-deps` pinned install. Each paragraph
and the summary line are chunks. A doc's score is its best chunk + 0.5 × BM25
over the whole note (summary included) + a title-term boost, and results are
one per doc (top 5).
`python -m app.ingest` writes `/srv/index.json` in the Dockerfile.

**Previews are each note's one-line `Summary:`** (replaced keyword previews
on 2026-12-02), written to say what a note covers without giving it away; a
note is only ~110 words, so even its first sentence would leak a real share.
A test asserts no five consecutive body words appear in any preview. It
caught one: the preimage summary's "a receipt that anyone can" matched the
body, so the summary dropped "that".

**Ten questions, ten docs.** `seller-api/tests/sample_questions.json` has one
question per note. pytest asserts that all 14 rank their own note first;
the check buys the first ten. Adding summaries changed no top hit; some
ranks 2–5 reordered. The thinnest margin, "How does a payment channel
work…", went from 1.16x to 2.60x over the runner-up.

**A doc A token opens doc B: yes (measured).** After paying for doc A with
lnget, lnget's request to doc B got **HTTP 200** with `l402_paid: false`
and the same token hash. A token-less curl to doc B got 402. This matches
§3: a static-price token is bound to the service, not the path. One payment
= one doc stays client-enforced until the phase 5 pricer.

**Method change: lnget, not curl, for the reuse check.** lnget v1.1.0's
`tokens show` (text or `--json`) prints only domain, payment_hash,
amount_sat, fee_sat, created and pending, with no macaroon or preimage
([cli/tokens.go](https://github.com/lightninglabs/lnget/blob/v1.1.0/cli/tokens.go)).
Parsing its binary `l402.token` or paying with lncli would mean building a
token by hand. lnget sends its cached per-domain credential before paying
again, and pays only if that gets a 402
([client/transport.go](https://github.com/lightninglabs/lnget/blob/v1.1.0/client/transport.go)),
so lnget on doc B right after doc A sends exactly the doc A token.
**For phase 5 (pricer):** with this method a rejected token does not show
as a 402. lnget drops the token, pays a new invoice and returns 200. So
"must now fail with 402" means: `l402_paid: true` and a new token hash on
doc B. The script prints the status and the payment flag, so the change shows.

**lnget token key** is `aperture:8081`: the domain key keeps the port
(`lnget tokens list`).

**Check-script gotcha.** `docker compose run`/`exec` inside a `while read`
loop eat the loop's stdin (only the first doc got bought); the helpers
redirect `</dev/null`. `check-phase1.sh` now buys a real doc_id from the
free search, since unknown ids return 404.

---

## Phase 3: buyer agent (verified 2026-12-02)

**lnd-buyer needs a CA-signed TLS cert.** lnd's own cert is self-signed with
`CA:TRUE` + `keyCertSign`; the SDK's tonic/reqwest clients (rustls/webpki)
reject a CA cert as the server's cert, so both `with_lnd_grpc` and
`with_lnd_rest` fail with "transport error". The SDK's own regtest stack
does the same fix ([gen-lnd-tls.sh](https://github.com/lightninglabs/L402sdk/blob/ab4d23e958aa6699b17271bb4d6f1bba42d70c05/tests/regtest/scripts/gen-lnd-tls.sh)).
`infra/scripts/buyer-tls.sh` (the `buyer-tls` tool service, run by
init-network.sh) writes a CA-signed, `CA:FALSE` leaf as lnd-buyer's own
`tls.cert`/`tls.key` and discards the CA key. lncli and lnget (Go) accept the
leaf as their trust root, so phases 1–2 are unchanged and still pass; only
the agent gets `ca.pem`. lnd-seller and Aperture are untouched.

**A stale chain tip stalls lnd.** After the stack sat idle for hours, a
restarted lnd stayed "not synced" and refused `ConnectPeer` ("server is
still in the process of starting") until a new block arrived.
init-network.sh now mines one block when the tip is older than 30 minutes
and waits for both nodes to sync before connecting.

**The agent gets a pay-only macaroon, never admin.macaroon.** init-network.sh
bakes `offchain:read offchain:write info:read` into the `agent-creds`
volume (with `ca.pem`), which the agent mounts read-only and reads as
`nobody`. Verified enough for the SDK to pay (spike, then check-phase3).
`admin.macaroon` is `0640 root` anyway, so a non-root agent couldn't read it.

**SDK behaviour confirmed on regtest** (l402sdk 0.2.1, linux wheel):
a budget refusal is `ValueError("BudgetExceeded: budget exceeded: invoice
and reserved spending exceed budget")`; `receipt.payment_hash` is the
64-hex hash lnd-seller's `lookupinvoice` accepts; re-fetching a bought URL
returns `cached_token=True, receipt=None` (so `RealPaymentClient` remembers
url → hash). The SDK reserves amount + fee and clamps the fee to what is
left ([budget.rs](https://github.com/lightninglabs/L402sdk/blob/ab4d23e958aa6699b17271bb4d6f1bba42d70c05/crates/l402-core/src/budget.rs)),
so a 30-sat total buys exactly one 25-sat doc.

**The wallet is the only budget authority.** `decide` sees the price and
budget left but is told to judge relevance only; the buy always goes through
`PaymentClient` and the SDK's `Budget` says no. Otherwise the 30-sat run
would skip instead of showing a refusal, and the model could be talked past
a limit it enforced itself. check-phase3 asserts the agent decided to buy
the doc the wallet refused.

**One SDK client per task.** Budget and token cache live in the
`L402Client`, so a shared client would carry spend across tasks and serve
run B's docs from cache. A `POST /tasks` may lower the total for one task,
never raise it above `BUDGET_TOTAL_SATS`.

**Money-safety rules in the buy node.** Only doc_ids returned by the free
search (and matching `^[A-Za-z0-9][A-Za-z0-9._-]*$`) are bought: Aperture
charges before the seller can 404. A non-200 after payment keeps its
payment event (with the status) plus `purchase_failed`. After any exception,
new SDK receipts are recorded as payments, since money can move before an
error.

**`l402sdk-langchain` is not used.** `L402FetchTool` would hide each payment
inside a tool call; the screen needs a decision, payment and budget event
per step, which `PaymentClient` gives directly. So only `l402sdk` is
installed.

**Hashed lock.** `buyer-agent/lock.sh` runs `uv pip compile
--generate-hashes` for linux/CPython 3.12, with packages at least two
weeks old (cutoff 2026-11-18) except `l402sdk`, pinned to the vetted 0.2.1.
`./lock.sh --check` confirms the lock carries exactly the 39 hashes of
`requirements-l402.txt`. The image installs with `--require-hashes
--no-deps` and runs `pip check`.

**Model.** `anthropic` 2.10.0. The model is `AGENT_MODEL` (in `.env`), default
`claude-sonnet-5-5`; on check-phase3 it made the same buy/skip calls as
`claude-opus-5-5` (two runs each, same reasons, same gap-flagging), though
that question has no borderline candidates. Plan and decide use
structured outputs at low effort; the answer uses medium effort. Server-side
refusal fallbacks are on (`fallbacks="default"`). If the model fails, the
agent falls back: it searches the question itself, buys the search hits (the
wallet still caps spend), and reports without an answer. The list of
purchases and sats spent in each report is written by code, never by the
model.

**Events and SSE.** The schema is in `buyer-agent/agent/events.py`. Each
task's log is replayable: `GET /tasks/{id}/events` replays from the start
(or after `Last-Event-ID`) and ends on `task_finished`. Payment events
carry doc_id, amount_sats, fee_sats, the full payment_hash, paid/cached and
the HTTP status, which phase 4 matches against lnd-seller by hash. The agent
listens on `127.0.0.1:8090`.

**Fresh-volume path verified (2026-12-02).** After `docker compose down -v`,
init-network.sh wrote the CA-signed cert before lnd-buyer's first start, lnd
served it (openssl verify against `ca.pem`: OK), and check-phase1, 2 and 3
all passed with no fix needed.

## Phase 4: the screen (verified 2026-12-03)

**One origin, no CORS.** `web/vite.config.ts` proxies `/api/*` to the agent
(`AGENT_URL`, default `http://127.0.0.1:8090`) for both `vite` and `vite
preview` (`proxy` is a shared server/preview option in Vite 8.3.8's types).
The agent stays unchanged and CORS-free. check-phase4 measured the proxy as
not buffering SSE: first event 0.16–0.25 s after the POST, worst event lag
0.07–0.11 s over three passing runs. One run measured 2.9 s, with the events
emitted on time but delivered late. It ran right after `npm ci` and a build,
with a browser and the dev server attached. It did not recur in two more
runs, and probing `/health` every 50 ms over four task starts found no
agent event-loop stall (worst 0.09 s). The check keeps its 1 s limit, so a
repeat would show up.

**No backend change for buy/skip rows.** `decision` events carry no
summary. The page joins them by `doc_id` to `search`/`candidates`, whose
`preview` is the note's `Summary:` line. Rows follow the shortlist (the
order the agent decides in); results outside the shortlist come last. Every
row ends in a stated outcome: Bought, Skipped, Refused (by the wallet),
Not delivered, Not reached (buying stopped), or Not reviewed (outside the
6-note shortlist).

**SSE handling.** The agent names every event (`event: <type>`), so the page
listens per type; `onmessage` never fires. The page closes the stream on
`task_finished`, because a reconnect after the last seq would wait forever.
On error it reconnects itself with `?after=<last seq>` and backoff. A 404
on `GET /tasks/{id}` shows "Task lost" (tasks live in memory). The reducer
ignores seq ≤ last seen, so replays are idempotent.

**One ledger rule, shared with the check.** `web/src/reduce.ts` uses only
erasable TypeScript, so `node web/scripts/ledger.ts events.jsonl` runs the
page's own reducer. That needs unflagged type stripping: Node ≥ 22.18 (or
23.6), so `engines` says >=22.18.0 even though Vite alone needs only 22.12. check-phase4 matches
each paid row's full hash against lnd-seller (`SETTLED`, value and amount
paid equal to the row's `amount_sats`). It also fails unless the matched
count equals the paid-row count, because an earlier draft passed with zero
rows checked. Refusals are ledger rows with no hash; reused-token rows must
point at a hash paid earlier in the task.

**Budget input.** At the default 200 sats a refusal cannot happen (6
candidates × 25 = 150), so the page posts `budget_total_sats` (0–200; the
server only lowers). 30 sats shows the refusal in words and red in three
places: the row, the budget panel and the ledger.

**Pins.** Exact versions in `web/package.json` with a committed lockfile
(`npm ci`): react/react-dom 19.3.1, vite 8.3.8, @vitejs/plugin-react 6.3.0,
typescript 7.0.2, vitest 5.1.1, @types/react(-dom) 19.3.0, @types/node 24.19.2.
Every direct dependency was published before 2026-11-19, the Python lock's
cutoff. react, react-dom, typescript and @types/react-dom are the current npm
`latest`. vite, plugin-react, vitest and @types/react are the newest releases
before the cutoff, and @types/node is the newest 24.x before it, to match
Node 24. Transitive versions are pinned by the lockfile, not by date. There is
no compose service yet: the page runs with `npm run dev`, and phase 5's
Makefile wraps it.

**Chrome quirk.** In current Chrome `scrollIntoView()` returns a Promise.
An arrow-bodied `useEffect(() => el.scrollIntoView())` therefore returns a
non-function, and React crashes on unmount. The effect uses a block body.

## Phase 5: polish and ship (verified 2026-12-03)

**Scripted mode.** `ScriptedBrain` (`buyer-agent/agent/scripted.py`)
implements plan/decide/write_answer with no model: it searches the question
as-is, buys the top two hits and skips the rest, and quotes the first two
sentences of each bought note, cited by `[doc_id]`, under a one-line
"Scripted answer" label. The label has no square brackets, because
check-phase3 reads every `[token]` in the answer as a citation. One brain
instance serves all tasks, so it keeps no state: the search node now tags
each candidate with `rank` (its place in its query's results), and `decide`
buys `rank < 2`. Like ClaudeBrain, it never looks at the budget, so at
30 sats it decides to buy hit #2 and the wallet refuses it.

**Mode selection.** `select_mode(env)`: an explicit `AGENT_MODE` wins.
Empty counts as unset, because compose passes `${AGENT_MODE:-}` as `""`.
Unset means llm if `ANTHROPIC_API_KEY` is non-blank, else scripted. Unknown
values, or llm without a key, raise `SystemExit` with the reason at
startup. Verified in a container: `buyer-agent: AGENT_MODE=llm needs
ANTHROPIC_API_KEY…`, exit 1. Scripted mode never imports `anthropic` (a
unit test blocks the import). `/health` and `task_started` carry `mode`
and `model` (`null` in scripted). check-phase3 passes the mode to compose
(shell env beats `.env`) and asserts that `/health` reports it, so a
"scripted" run cannot silently test llm. It passed in both modes.

**Gotcha: `compose up web` re-applies its dependency.** `depends_on:
buyer-agent` makes `docker compose up web` recreate the agent from the
current env. With `AGENT_MODE` unset in the shell and a key in `.env`, that
quietly switched a scripted agent to llm in the middle of a check.
check-phase4 starts `web` with `--no-deps`.

**Web service.** `web/Dockerfile`, multi-stage: `node:24.13.0-bookworm-slim@sha256:4660b1ca…`
(`npm ci`, `npm run build`; a `test` stage runs vitest), then
`nginxinc/nginx-unprivileged:1.30.6-alpine@sha256:f5116ed4…` (non-root,
:8080). Index digests were checked with `docker buildx imagetools inspect`.
**Node 24.13.0, not a newer 24.x:** with node 24.22.2 (npm 11.19.1), `npm ci`
rejected the lockfile ("Missing: @emnapi/core@2.0.0-beta.2"). The lock was
written by the host's Node 24.13.0 / npm 11.6.2, which reads it as in sync.
Pinning the image to that Node keeps every transitive pin; regenerating the
lock would have moved them. nginx strips `/api` (`rewrite … break`) and
proxies with `proxy_buffering off` and `proxy_read_timeout 1h`. It is
configured to re-resolve `buyer-agent` through Docker's DNS (`resolver
127.0.0.11 valid=10s`, variable upstream), since a recreated agent can get a
new IP. Not proven: in the one recreate test the agent got the same IP back.
Bound to 127.0.0.1:8080, with a `wget /healthz` healthcheck and a
dependency on a healthy agent. Through nginx, check-phase4 measured first
event 0.13–0.20 s and worst lag 0.06–0.14 s (`WEB_URL=…`; tests and the
ledger reducer run in the web image, so no host Node is needed).

**Clean-clone run.** Exactly the committable files (`git ls-files -co
--exclude-standard`: no `.env`, no `node_modules`, no `dist`) were copied to
a scratch directory and run as a separate compose project
(`COMPOSE_PROJECT_NAME=l402clean`, fresh volumes), with `ANTHROPIC_API_KEY`
and `AGENT_MODE` unset and `node`/`npm`/`npx` shadowed by stubs that fail
loudly. Results: `make setup`, then a `--no-cache --pull` rebuild of the
three images (3 min 12 s); `make up` on fresh volumes (63 s; the agent
reported `mode: scripted` and had an empty key); `make demo` (2 bought,
3 skipped); `make demo BUDGET=30` (1 bought, 1 refused); check-phase1, 2,
3 (scripted) and 4 (`WEB_URL`) all OK; `make test` 31 + 27 + 9 passed. No
stub was ever called. The page rendered the 30-sat run correctly in headless
Chrome. Host tools used besides Docker: make, curl, python3.

**CI.** `.github/workflows/tests.yml` builds the `test` stages of seller-api
and buyer-agent (the same commands as `make test`), with
`actions/checkout` pinned to v7.0.1's commit `3d3c42e5` (from the GitHub API).
Not yet run on GitHub: nothing was pushed in this session.

**Real `git clone` (2026-12-03).** A clone of `main` (`ddd2137`) from
GitHub, run the same way as the copy run (project `l402clean`, no key,
no Node): `make setup`, `make up`, `make demo` and `make demo BUDGET=30`
gave the same result as the copy run (2 bought and 3 skipped; then 1 bought
and 1 refused by the wallet), so nothing needed fixing.

**CI e2e job.** A second job in `tests.yml`, `e2e` on `ubuntu-latest`
(capped at 60 min, `AGENT_MODE: scripted`), does on a fresh runner what the
README says: `make setup`, `make up`, `make demo`, `make demo BUDGET=30`,
then check-phase1 to 4 (phase 4 against the containerised page,
`WEB_URL`). On failure it prints `docker compose ps` and the logs. It took
about 7 minutes and passed on three consecutive attempts, so it runs on
every push rather than manual-only. The unit job stays on the pinned
`ubuntu-24.04`; e2e uses `ubuntu-latest` as asked.

## Phase 5 stretch 1: the pricer (verified 2026-12-03)

**Result: one payment = one doc is now enforced by Aperture.** The docs
service uses `dynamicprice` with `pricer/`, a `GetPrice`-only gRPC server
(25 sats for `^/v1/docs/[A-Za-z0-9][A-Za-z0-9._-]*$`). Rerun of the phase 2
check: lnget sent the doc A token to doc B, Aperture logged
`Authentication failed. Sending 402.` (twice per doc B request: lnget's
own retry flow, explained in "Two 402s per lnget purchase" below), and
lnget paid
a new invoice: `l402_paid: true`, a new hash, `SETTLED` at 25 sats on
lnd-seller. Before the pricer the same request got 200 with no payment.
A control runs first: the doc A token sent back to doc A still gets 200
with no new payment, so the check cannot pass on a verifier that rejects
every token. check-phase1 to 4 passed locally (phase 3 scripted, phase 4
via `WEB_URL`), and `make test` passed (pricer 4, seller 31, agent 27, web 9).

**Read at v0.6.3 (commit `bebc5c3`) before writing it:**
- `pricesrpc/prices.proto`: `GetPrice(path, http_request_text) ->
  price_sats`. The other five RPCs are for `metered` and MPP sessions; the
  pricer embeds `UnimplementedPricesServer` for them.
- `sample-conf.yaml` `dynamicprice`: `enabled`, `grpcaddress`, `insecure`,
  `tlscertpath`, `metered`, `usagetailbytes`; `price` is ignored when
  enabled, so our config drops it. The sample says `tlscertpath` "must be
  set" if `insecure` is true; `pricer/grpcPricer.go` (`NewGRPCPricer`) does
  the opposite (insecure dials plaintext and reads no cert), and the code
  is what runs. We use `insecure: true` on the compose network (regtest only).
- `proxy/service.go` `ResourceName`: with `DynamicPrice.Enabled`, the token's
  resource is service name + request path. That is the binding.
- `proxy/proxy.go`: **a `GetPrice` of 0 lets the request through free.**
  So the pricer never answers 0; an unknown path gets `InvalidArgument`,
  which Aperture turns into HTTP 500 with no invoice (measured:
  `/v1/docs/a/b` -> 500; search stays 200).
- `services.go` `ServiceTimeouts`: for dynamic-price services the timeout
  caveat is written under the token's own (per-path) name, so `timeout:
  3600` still works. The doc A control above confirms it on a real token.

**Build: inside a checkout of Aperture v0.6.3.** Aperture's go.mod says
`go 1.26.0` and has `replace` directives (a protobuf fork, an lndclient
fork), which only apply in its own module. So `pricer/Dockerfile` fetches
Aperture by commit hash (`bebc5c3…`, the commit tag v0.6.3 points to; not
the tag, which could be moved), checks `HEAD` equals it, copies `main.go`
into `cmd/l402-pricer/` and builds
there with `-mod=readonly`: Aperture's generated `pricesrpc` and every
module checked against Aperture's own go.sum, with no go.sum of ours. Builder
`golang:1.26.0-alpine3.23@sha256:d4c4845f…` (Aperture's Dockerfile uses
`golang:1.26.0-alpine`); runtime is `scratch`, non-root, 15 MB. The first
build takes about 3 minutes (module downloads).

**Readiness.** Aperture's gRPC client connects lazily, so a request before
the pricer is up would get a 500, not a startup failure. The binary has a
`-healthcheck` flag (it calls its own `GetPrice` and expects 25), which is
the compose healthcheck, and Aperture depends on `pricer: service_healthy`.
The healthcheck path is not logged, so the log shows only real requests.

**Aperture restarts with the pricer (found 2026-12-04).** CI run
[47305732815](https://github.com/camilleyeyou/l402-agent-market/actions/runs/47305732815)
failed check-phase3: the agent's doc purchases got HTTP 500, and Aperture
logged `dial tcp 172.18.0.6:10010: connect: connection refused`. The
check's `docker compose up -d --build buyer-agent` had recreated the
pricer on a new IP, but Aperture kept the old one. Aperture builds its
client with `grpc.NewClient` (`pricer/grpcPricer.go`), which uses gRPC's
`dns` resolver, and that resolver re-resolves a name at most every 30 s.
Reproduced locally: after the pricer moved IP, Aperture answered 500 for
about 24 s, then recovered. The fix is `depends_on: pricer: {condition:
service_healthy, restart: true}` on Aperture. Measured: when compose
recreates the pricer, it now stops Aperture, starts the new pricer (IP
`.9` -> `.6` here), then starts Aperture, and the first doc request gets
402. `restart: true` only applies when compose updates an existing pricer;
if the pricer is missing and compose creates it, Aperture is left as it
was. Earlier green runs did the same recreate, and their pricer most likely
kept its IP.

**Wiring.** `make setup` builds the pricer; `make test` and the CI unit
matrix run its tests (compiled at build time, so running them needs no
network). The agent is unchanged: it already bought one URL per doc.

**CI.** Run [47272791075](https://github.com/camilleyeyou/l402-agent-market/actions/runs/47272791075)
on branch `stretch1-pricer` (commit `cf75c18`): unit jobs for pricer,
seller-api and buyer-agent, and e2e on a fresh runner (6 min 38 s), all
green. The e2e log shows the new section 4 on fresh volumes: the doc A
control passed and doc B paid a new hash, `SETTLED` at 25 sats. The
follow-up commit only turns the `Sending 402` log count into an
informational line (a token-less request also logs one, and the window
compares the host clock with Docker's) and adds these notes.
Behaviour changes: a malformed doc path now gets 500 (no invoice) instead
of 402, and `make setup` clones Aperture and builds the pricer (~3 min
cold).

**Two 402s per lnget purchase (explained 2026-12-04).** The cause is lnget
v1.1.0, not Aperture or the pricer, and it happens with or without a
cached token. Source read:
- lnget `client/transport.go` `RoundTrip` (commit `c855f41`) sends the
  request (with the cached token if it has one) and gets a 402. It throws
  that challenge away, takes its per-domain lock, and sends the request
  again with no credential "to get a fresh 402 challenge". It pays that
  second invoice.
- Aperture v0.6.3 `proxy/proxy.go`: each `Sending 402` line is one
  `handlePaymentRequired` call. With MPP off (our config), that call mints
  one L402, which is one `AddInvoice` on lnd-seller (`auth/authenticator.go`,
  `challenger/lnd.go` `NewChallenge`).

Measured on lnd-seller, matching new invoices by `add_index` and by hash:

| Purchase | `Sending 402` | New invoices | Settled |
|---|---|---|---|
| lnget, no cached token, doc A | 2 | 2 | 1 |
| lnget, doc A token sent to doc A | 0 | 0 | 0 |
| lnget, doc A token, buys doc B | 2 | 2 | 1 |
| buyer agent (L402 SDK), one task, 2 docs | 2 | 2 | 2 |

In both lnget cases the earlier invoice stays `OPEN`, is never paid, and
expires (lnd's default 86400 s). The later one is `SETTLED` at 25 sats.
The agent's L402 SDK pays the invoice from the first 402, so it creates
one invoice per doc, and the hashes match its `payment` events.

So every purchase settles exactly one invoice. An lnget purchase creates
two invoices and the agent creates one. The `challengeratelimit` counts
challenges, so lnget uses two per purchase (1000/h leaves plenty of room).
My earlier note saying a token-less buy logged a single 402 was wrong:
it logs two. The check scripts already match payments by hash, so the
unpaid invoices do not affect them.

## Phase 5 stretch 2: the MCP server (2026-12-04)

`mcp-server/`: TypeScript, stdio, two tools, `search_notes` (free) and
`buy_note` (25 sats through the L402 SDK). The prompt suggested one tool,
`ask_knowledge_api`; it was split in two so the model sees the price and
chooses what to buy, as the agent does.

**npm package and provenance (checked 2026-12-04).** The SDK's npm names
are scoped: `@lightninglabs/l402` (the WASM build of the Rust client) and
`@lightninglabs/l402-ai` (Vercel AI SDK tools on top of it). Unscoped
`l402sdk`, `l402-ai` and `@lightninglabs/l402sdk` do not exist on npm.
Both 0.2.1 releases carry Sigstore-signed npm provenance: a SLSA v1
statement naming `.github/workflows/ci.yml` on `refs/heads/main` of
lightninglabs/L402sdk, commit `ab4d23e`, run
[46647988984](https://github.com/lightninglabs/L402sdk/actions/runs/46647988984),
the same run and commit that published `l402sdk` 0.2.1 to PyPI. That is
stronger than PyPI, which has no attestation. The tarball's sha512 matched
the attestation subject and the registry `integrity`. The image runs
`npm audit signatures` after `npm ci` (in the image build: "137 packages
have verified registry signatures", "38 packages have verified
attestations", the SDK among them), so a swapped tarball fails the build. Only
`@lightninglabs/l402` is used; `l402-ai` adds the Vercel AI SDK for nothing.
0.2.1 is under two weeks old (2026-12-01); it is the release the Python
side already vetted, so the date cutoff does not apply to it. The other
direct pins (`@modelcontextprotocol/sdk` 1.32.2, `zod` 4.6.7, and the web
package's typescript, vitest and @types/node) predate 2026-11-20.

**The WASM client speaks LND REST, not gRPC.** `WasmL402Client.withLndRest(url,
macaroonHex, WasmBudgetConfig(perRequest, hourly, daily, total), maxFee)`
([client.rs](https://github.com/lightninglabs/L402sdk/blob/ab4d23e958aa6699b17271bb4d6f1bba42d70c05/crates/l402-wasm/src/client.rs)).
Payments go to `/v2/router/send` (needs `offchain:write`), so the agent's
baked pay-only macaroon works unchanged, hex-encoded. lnd-buyer already
listens on REST `:8080` with `lnd-buyer` in its cert. reqwest compiles to
`fetch`, which in Node trusts extra CAs only through
`NODE_EXTRA_CA_CERTS`, read at process start, so the image sets it to
`/agent-creds/ca.pem`. Same creds as the agent: `agent-creds` mounted
read-only, the process runs as `nobody`.

**The npm build is a wasm-pack `bundler` target.** `l402_wasm.js` does
`import * as wasm from "./l402_wasm_bg.wasm"` and has no `init`/`initSync`,
unlike the README quick start (`import init from 'l402-wasm'; await init()`)
and the SDK's own Node tests (which build `--target web`). Node 24.13.0
loads it with a plain `import`, plus an ExperimentalWarning on stderr that the
entrypoint silences. The server imports the SDK inside
`RealPaymentClient.connect()`, so unit tests never load the WASM.

**All u64s are `bigint`** (budget, fees, receipts, `totalSpent()`); the client
converts with `Number()` before JSON.

**Budget refusal text.** WASM throws `Error(format!("{e}"))`, so a refusal
is `budget exceeded: invoice and reserved spending exceed budget` (captured
on regtest with a 30-sat total). The Python binding wraps the same Display
text as `BudgetExceeded: budget exceeded: …`. `RealPaymentClient` matches
the `budget exceeded:` prefix and returns a refusal; `buy_note` reports it
as `status: "budget_refused"`, `isError: false`.

**Budget and scope.** Default 100 sats total, 50 per request, 10 max fee:
four docs, the fifth refused (verified on regtest with the real SDK: the
fourth buy brought the spend to exactly 100). Each budget variable must be
>= 1: the SDK reads 0 as "no limit", so `MCP_BUDGET_TOTAL_SATS=0` would be an
unlimited wallet, and the server refuses to start instead. One server process = one Claude Code session
= one SDK client, so the budget and token cache are per session. The
agent's money-safety rules carry over: only doc_ids from this session's
`search_notes` that match the doc_id regex are bought, and after any error
the receipts that moved are returned with it.

**Stdio.** stdout is JSON-RPC only; logs go to stderr. The documented
command is `docker run -i --rm --init` with no `-t`. `scripts/check-mcp.sh`
takes the `claude mcp add` line from the README and runs exactly that
command, so the documented command is the tested one.

**Result (2026-12-04).** `make test`: mcp-server 21 tests (FakePaymentClient
and an SDK stub; in-memory MCP client for the protocol), the other four
services unchanged. `scripts/check-mcp.sh` passed twice against the live
stack (each run pays anew): the README command over stdio listed both tools,
search returned doc_id/title/summary, `buy_note` paid 25 sats and a re-buy
reused the token, a 30-sat server refused the second doc as a normal result,
and every hash was SUCCEEDED on lnd-buyer and SETTLED at 25 on lnd-seller.
The `claude mcp add <name> -- <command>` form was checked against
`claude mcp add --help`; a live Claude Code session was not scripted.
CI run [47433619826](https://github.com/camilleyeyou/l402-agent-market/actions/runs/47433619826)
(commit c36c886) was green, check-mcp included. Before merge the server was
tried by hand in a live Claude Code session, and the image tag was renamed
from `:stretch2` to a neutral `:local`.

## Hosted replay (2026-12-07)

**Recorded, not simulated.** `scripts/record_replay.py` starts a real task in
llm mode and saves its SSE `data:` payloads, the same JSON the page receives.
It then looks up each paid hash on lnd-seller and stores the result
(SETTLED, 25 sats) next to the log. Two runs: 200 sats (2 notes bought, 19 s)
and 30 sats (1 bought, then refused, 9 s).

**One rendering path.** The panels moved from `App.tsx` to `board.tsx` as
they were. Live (`useTaskStream`) and replay (`useReplay`) are two event
sources into the same `viewReducer`. `replay.test.tsx` passes a recorded log
through the live stream's message handling, including a reconnect that
re-sends events. It also passes the log through the replay schedule. Then it
renders `Ledger` and `Board` with `react-dom/server` and requires identical
markup, so the test needs no DOM library or new dependency.
`VITE_REPLAY` is read once in `main.tsx`; the replay build drops the live
page entirely (0 `/api` references in the bundle).

**Secrets check.** `scripts/check_replay_secrets.py` allowlists every field
against the event schema. It also rejects macaroon, PEM, Authorization/L402,
invoice and API-key patterns, and any 64-hex string that is not one of the
run's payment hashes (a preimage would be). With the stack up, it also
compares against the real bytes of every macaroon, cert and key on both
nodes and agent-creds, and the `.env` key. A first version echoed the
matched text in its failure output (a prefix of the API key), so it now
reports only the kind and offset. Four tampered copies (macaroon slice, API
key, `preimage` field, L402 header) all fail.

**Vercel.** `vercel.json` at the repo root, framework none: `npm ci --prefix
web`, `cd web && VITE_REPLAY=1 npm run build`, output `web/dist`. It adds a
CSP (`'self'` only; inline style attributes allowed for the budget meter's
width) and nosniff/no-referrer. Hash routing (`#replay=budget-30`), so no
rewrites. Checked by running those exact commands in the pinned Node image
and loading the result in headless Chrome under that CSP: the page fetched
its logs and both runs played to "Finished" with the expected ledger.
(Chrome's stderr showed no CSP message, but that is weak evidence; the
render is the real check.) In CI only the field and pattern checks
mean something, because CI's stack is fresh: the literal comparison
counted once, locally, against the stack that recorded the runs.

**Timing and play again.** `playEvents` (the timer loop of `useReplay`) is
tested with vitest fake timers: every event is delivered at its recorded
offset and none early; and a run cancelled halfway and played again leaves
no timers behind, delivers seq 1..n exactly once and ends on the same page.

**Ledger width (live page too).** The 30-sat run's "Refused, not paid" pill
made the ledger wider than its column, which pushed the whole page into
horizontal scroll at 1500 px. This was in the live page as well, which was
checked by loading the same task from the agent. The ledger now uses fixed
columns, the note title ellipsizes, and the side column may shrink
(`min-width: 0`).
