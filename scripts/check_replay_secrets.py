#!/usr/bin/env python3
"""Prove the recorded replays carry no secret, macaroon, cert or API key.

    python3 scripts/check_replay_secrets.py [web/public/replays/*.json]

Three checks per file; any hit fails the run:

  1. Fields: every key, at every level, is on an allowlist taken from the
     event schema (buyer-agent/agent/events.py). A new field (a header, a
     token, a preimage) fails until someone looks at it.
  2. Patterns: no macaroon (hex 0201036c6e64…, base64 AgEDbG5k…), no PEM
     block, no Authorization/L402/LSAT token, no Lightning invoice, no API
     key shape (sk-…), and no 64-hex string other than this run's payment
     hashes (a preimage is 64 hex too).
  3. Literal secrets (when the stack is up): the actual bytes of every
     macaroon, TLS cert and key on lnd-seller, lnd-buyer and agent-creds,
     as hex and base64 (whole and in 32-char windows), and every
     *KEY/*SECRET/*TOKEN value in .env, must not appear anywhere in the file.
     Aperture holds only lnd-seller's invoice.macaroon and tls.cert, which
     are covered there; its image has no shell, so it is not read directly.
     This only means something against the stack that recorded the runs:
     in CI the stack is fresh, so there checks 1 and 2 are what count.
     Skipped, and said so, where the stack is not reachable.
"""

from __future__ import annotations

import base64
import glob
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

TOP = {"format", "recorded_at", "network", "question", "budget_total_sats", "mode", "model", "settled_on_seller", "events"}
COMMON = {"seq", "ts", "task_id", "type"}
# events.py, plus the nested objects. "answer" is the report's answer text.
EVENT_FIELDS = {
    "task_started": {"question", "mode", "model", "budget"},
    "step": {"node", "phase"},
    "plan": {"queries"},
    "search": {"query", "results", "error"},
    "candidates": {"candidates"},
    "decision": {"doc_id", "title", "action", "reason", "price_sats", "budget_left_sats"},
    "payment": {"doc_id", "url", "amount_sats", "fee_sats", "payment_hash", "paid", "cached", "status"},
    "budget": {"spent_sats", "remaining_sats", "total_max_sats", "per_request_max_sats"},
    "refusal": {"doc_id", "url", "reason"},
    "purchase_failed": {"doc_id", "url", "status", "error"},
    "error": {"where", "error"},
    "report": {"text", "answer", "bought", "spent_sats", "refused"},
    "task_finished": {"status", "spent_sats"},
}
NESTED = {
    ("task_started", "budget"): {"per_request_max_sats", "total_max_sats"},
    ("search", "results"): {"doc_id", "title", "preview", "score"},
    ("candidates", "candidates"): {"doc_id", "title", "preview", "query"},
    ("report", "bought"): {"doc_id", "title", "amount_sats", "fee_sats", "payment_hash"},
}
SETTLED_FIELDS = {"payment_hash", "seller_state", "amt_paid_sat"}

PATTERNS = {
    "LND macaroon (hex)": re.compile(r"0201036c6e64", re.I),
    "LND macaroon (base64)": re.compile(r"AgEDbG5k"),
    "PEM block": re.compile(r"-----BEGIN [A-Z ]+-----"),
    "Authorization header": re.compile(r"authorization\s*[:=]", re.I),
    "L402/LSAT token": re.compile(r"\b(?:L402|LSAT)\s+[A-Za-z0-9+/=_-]{20,}:[0-9a-f]{64}", re.I),
    "Lightning invoice": re.compile(r"\bln(?:bc|tb|bcrt|sb)[0-9]*[munp]?1[02-9ac-hj-np-z]{50,}", re.I),
    "API key shape (sk-…)": re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    "long hex blob (>64)": re.compile(r"[0-9a-f]{65,}", re.I),
}
HEX64 = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])", re.I)


def check_fields(d: dict) -> list[str]:
    bad = [f"top-level field {k!r}" for k in set(d) - TOP]
    for s in d.get("settled_on_seller", []):
        bad += [f"settled_on_seller field {k!r}" for k in set(s) - SETTLED_FIELDS]
    for e in d.get("events", []):
        t = e.get("type")
        allowed = EVENT_FIELDS.get(t)
        if allowed is None:
            bad.append(f"seq {e.get('seq')}: unknown event type {t!r}")
            continue
        bad += [f"seq {e['seq']} {t}: field {k!r}" for k in set(e) - COMMON - allowed]
        for (et, key), sub in NESTED.items():
            if t != et or key not in e:
                continue
            items = e[key] if isinstance(e[key], list) else [e[key]]
            for x in items:
                if not isinstance(x, dict):
                    bad.append(f"seq {e['seq']} {t}.{key}: not an object")
                    continue
                bad += [f"seq {e['seq']} {t}.{key}: field {k!r}" for k in set(x) - sub]
    return bad


def check_patterns(text: str, d: dict) -> list[str]:
    # Report where, never what: the output must not repeat a secret it found.
    bad = [f"{name} at offset {m.start()} ({len(m.group(0))} chars)" for name, rx in PATTERNS.items() for m in [rx.search(text)] if m]
    hashes = {e["payment_hash"].lower() for e in d.get("events", []) if e.get("type") == "payment" and e.get("payment_hash")}
    for m in HEX64.finditer(text):
        if m.group(0).lower() not in hashes:
            bad.append(f"64-hex string that is not a payment hash of this run, at offset {m.start()}")
    return bad


def run(cmd: list[str]) -> bytes | None:
    try:
        r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, cwd=ROOT, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def literal_secrets() -> tuple[dict[str, list[str]], list[str]]:
    """name -> needles (hex/base64 forms); plus a list of what was read."""
    secrets: dict[str, list[str]] = {}
    read: list[str] = []
    places = {
        "lnd-seller": "/root/.lnd",
        "lnd-buyer": "/root/.lnd /agent-creds",
        "aperture": "/root/.aperture",
    }
    for svc, dirs in places.items():
        listing = run(["docker", "compose", "exec", "-T", svc, "sh", "-c",
                       f"find {dirs} -type f \\( -name '*.macaroon' -o -name '*.cert' -o -name '*.key' -o -name '*.pem' \\) 2>/dev/null"])
        if listing is None:
            continue
        for path in listing.decode().split():
            raw = run(["docker", "compose", "exec", "-T", svc, "cat", path])
            if not raw:
                continue
            name = f"{svc}:{path}"
            read.append(name)
            if path.endswith(".macaroon"):
                needles = [raw.hex(), base64.b64encode(raw).decode().rstrip("="),
                           base64.urlsafe_b64encode(raw).decode().rstrip("=")]
                # A partial copy counts too: every 32-char window, every 16 chars.
                needles += [n[i : i + 32] for n in list(needles) for i in range(0, max(len(n) - 32, 0) + 1, 16)]
            else:  # PEM: each full base64 body line
                needles = [ln for ln in raw.decode(errors="replace").splitlines() if len(ln) >= 40 and "-----" not in ln]
            secrets[name] = needles
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            k, sep, v = line.partition("=")
            v = v.strip().strip("'\"")
            if sep and re.search(r"KEY|SECRET|TOKEN|PASSWORD", k) and len(v) >= 8:
                secrets[f".env:{k}"] = [v, v[len(v) // 2 - 6 : len(v) // 2 + 6]]
                read.append(f".env:{k}")
    return secrets, read


def main() -> int:
    files = sys.argv[1:] or sorted(glob.glob(str(ROOT / "web/public/replays/*.json")))
    if not files:
        print("no replay files found")
        return 1
    secrets, read = literal_secrets()
    print(f"literal secrets read for comparison: {len(read)}")
    for name in read:
        print(f"  {name}")
    if not any(n.startswith(("lnd-", "aperture")) for n in read):
        print("  (stack not reachable: literal macaroon/cert comparison SKIPPED; fields and patterns still checked)")

    failed = False
    for f in files:
        text = Path(f).read_text()
        d = json.loads(text)
        problems = check_fields(d) + check_patterns(text, d)
        lowered = text.lower()
        for name, needles in secrets.items():
            if any(n and n.lower() in lowered for n in needles):
                problems.append(f"contains (part of) {name}")
        n_events = len(d.get("events", []))
        n_hashes = len({e["payment_hash"] for e in d["events"] if e.get("type") == "payment" and e.get("payment_hash")})
        path = Path(f).resolve()
        rel = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        if problems:
            failed = True
            print(f"FAIL  {rel}")
            for p in problems:
                print(f"      {p}")
        else:
            print(f"PASS  {rel}: {n_events} events, all fields on the allowlist, no secret pattern, "
                  f"only 64-hex strings are its {n_hashes} payment hash(es), none of {len(secrets)} local secrets present")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
