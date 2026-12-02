# Phase 2: the real Knowledge API (day 2, morning)

```text
Build phase 2: replace the stub with the real Knowledge API. The seller
does search only, with no LLM.

Read docs/decisions.md first, especially question 3 (pay per doc).

1. seller-api/data: at least 12 short Markdown notes (original notes
   written for this demo). If there are fewer, stop and ask me for more.
   Ten questions must be able to buy ten different docs.
2. Ingestion script: read the notes, chunk, index for search. Keep the
   search index choice simple and note it in decisions.md.
3. GET /v1/search?q=: top five results, each with title, one-line preview
   and a doc_id. This endpoint is free, so previews must not give the
   content away.
4. GET /v1/docs/{doc_id}: the full note (title, body, source). 404 for an
   unknown id. One payment buys one doc.
5. pytest tests for both endpoints (no LLM anywhere in the seller).
6. scripts/check-phase2.sh: ten sample questions through Aperture. For
   each, search for free, pick a doc, and buy it with lnget. The ten
   doc_ids must be distinct. lnget caches tokens per domain, so run
   `lnget tokens remove <domain>` before each purchase (check with
   `lnget tokens list` whether the domain key includes the port). Record
   each purchase's payment hash (same method as phase 1) and assert ten
   distinct hashes, each settled at 25 sats on lnd-seller. Each response
   must be a full note with title, body and source.
7. Token reuse check, in the same script: pay for doc A with lnget, read
   its macaroon and preimage from `lnget tokens show <domain>` (inspect
   the output fields first; do not build a token by hand), then send
   `Authorization: L402 <macaroon>:<preimage>` with curl to doc B. Assert
   and print the status. With a static price the expected result is 200
   (the token opens doc B), because Aperture binds static-price tokens to
   the service, not the path. Record the observed result in decisions.md.
```

**Move on when:** ten questions buy ten different docs, each payment hash is
settled at 25 sats on lnd-seller, and decisions.md records whether a doc A
token opens doc B.

**If stuck:** if the ten purchases produce fewer than ten distinct settled
hashes, the `lnget tokens remove` step is not clearing lnget's per-domain
cache.

Commit, then start a fresh session for phase 3.
