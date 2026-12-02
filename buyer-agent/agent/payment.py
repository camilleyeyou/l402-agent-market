"""The payment boundary. The agent makes every paid call through PaymentClient.

Two implementations share the same result types:

- RealPaymentClient wraps l402.L402Client (lnd-buyer over gRPC) with an SDK
  Budget. SDK calls block, so they run in asyncio.to_thread. A ValueError
  whose text starts with "BudgetExceeded" becomes a BudgetRefusal, a normal
  outcome. Any other error is re-raised.
- FakePaymentClient is in memory: configurable price, budget, fee and
  failures. Unit tests use it; no Lightning node needed.

One client per task: the SDK's budget and token cache live in the client.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable, Protocol, runtime_checkable

BUDGET_EXCEEDED_PREFIX = "BudgetExceeded"


@dataclass(frozen=True)
class Purchase:
    """The response to a paid GET, whether a payment was made or not.

    paid:   a Lightning payment was made for this request.
    cached: a token bought earlier was reused (no new payment).
    amount_sats / fee_sats are this request's spend (0 when cached).
    payment_hash is the full hex hash of the payment that bought access
    (for a cached response, the earlier payment's hash, if known).
    """

    url: str
    status: int
    body: str
    amount_sats: int
    fee_sats: int
    payment_hash: str | None
    paid: bool
    cached: bool

    @property
    def ok(self) -> bool:
        return self.status == 200

    def json(self) -> Any:
        return json.loads(self.body)


@dataclass(frozen=True)
class BudgetRefusal:
    """The wallet refused to pay: the invoice does not fit the budget.

    No payment was sent. reason is the SDK's text.
    """

    url: str
    reason: str


@dataclass(frozen=True)
class Receipt:
    """One payment the client has made (for reconciling after an error)."""

    url: str
    amount_sats: int
    fee_sats: int
    payment_hash: str


@dataclass(frozen=True)
class BudgetLimits:
    per_request_max_sats: int
    total_max_sats: int


@runtime_checkable
class PaymentClient(Protocol):
    limits: BudgetLimits

    async def get(self, url: str) -> Purchase | BudgetRefusal:
        """GET a paid URL. Returns a Purchase or a BudgetRefusal; other
        failures (node down, seller down before payment, ...) raise."""
        ...

    def total_spent(self) -> int:
        """Sats spent so far, amounts plus routing fees."""
        ...

    def receipts(self) -> list[Receipt]:
        """Every payment made so far, oldest first."""
        ...


# ---------------------------------------------------------------------------
# Real: the Lightning Labs L402 SDK (l402sdk, imported as l402)
# ---------------------------------------------------------------------------


class RealPaymentClient:
    """Wraps l402.L402Client. Build with connect(); l402 is imported there,
    so the fake and the tests work without the SDK's native module."""

    def __init__(self, sdk_client: Any, limits: BudgetLimits) -> None:
        self._sdk = sdk_client
        self.limits = limits
        self._hash_by_url: dict[str, str] = {}

    @classmethod
    async def connect(
        cls,
        *,
        address: str,
        tls_cert_path: str,
        macaroon_path: str,
        limits: BudgetLimits,
        max_fee_sats: int,
    ) -> "RealPaymentClient":
        from l402 import Budget, L402Client

        budget = Budget(
            per_request_max=limits.per_request_max_sats,
            total_max=limits.total_max_sats,
        )
        # with_lnd_grpc connects to lnd, which blocks.
        sdk = await asyncio.to_thread(
            L402Client.with_lnd_grpc,
            address,
            tls_cert_path,
            macaroon_path,
            budget=budget,
            max_fee_sats=max_fee_sats,
        )
        return cls(sdk, limits)

    def _get_blocking(self, url: str) -> tuple[int, str, bool, bool, Any]:
        r = self._sdk.get(url)
        return r.status, r.text(), r.paid, r.cached_token, r.receipt

    async def get(self, url: str) -> Purchase | BudgetRefusal:
        try:
            status, body, paid, cached, receipt = await asyncio.to_thread(self._get_blocking, url)
        except ValueError as e:
            if str(e).startswith(BUDGET_EXCEEDED_PREFIX):
                return BudgetRefusal(url=url, reason=str(e))
            raise
        if paid and receipt is not None:
            self._hash_by_url[url] = receipt.payment_hash
            return Purchase(
                url=url,
                status=status,
                body=body,
                amount_sats=receipt.amount_sats,
                fee_sats=receipt.fee_sats,
                payment_hash=receipt.payment_hash,
                paid=True,
                cached=False,
            )
        known = self._hash_by_url.get(url) or (receipt.payment_hash if receipt is not None else None)
        return Purchase(
            url=url,
            status=status,
            body=body,
            amount_sats=0,
            fee_sats=0,
            payment_hash=known,
            paid=False,
            cached=cached,
        )

    def total_spent(self) -> int:
        return int(self._sdk.total_spent())

    def receipts(self) -> list[Receipt]:
        return [
            Receipt(r.endpoint, r.amount_sats, r.fee_sats, r.payment_hash)
            for r in self._sdk.receipts()
        ]


# ---------------------------------------------------------------------------
# Fake: in memory, for unit tests
# ---------------------------------------------------------------------------


class FakeFailure(Exception):
    """Raised by FakePaymentClient for a URL configured to fail."""


Responder = Callable[[str], tuple[int, str]]


class FakePaymentClient:
    """In-memory PaymentClient with the SDK's budget rules.

    responder(url) -> (status, body) is the "seller". failures maps a URL to
    either an Exception (raised before any payment, like an unreachable
    paywall) or an int HTTP status (paid first, then the seller answers
    with that status, like a backend that is down behind Aperture).
    """

    def __init__(
        self,
        responder: Responder,
        *,
        price_sats: int = 25,
        fee_sats: int = 0,
        limits: BudgetLimits = BudgetLimits(50, 200),
        failures: dict[str, Exception | int] | None = None,
    ) -> None:
        self._responder = responder
        self.price_sats = price_sats
        self.fee_sats = fee_sats
        self.limits = limits
        self.failures = dict(failures or {})
        self._receipts: list[Receipt] = []
        self._paid_urls: dict[str, str] = {}
        self.calls: list[str] = []

    async def get(self, url: str) -> Purchase | BudgetRefusal:
        self.calls.append(url)
        failure = self.failures.get(url)
        if isinstance(failure, Exception):
            raise failure
        if url in self._paid_urls and failure is None:
            status, body = self._responder(url)
            return Purchase(url, status, body, 0, 0, self._paid_urls[url], paid=False, cached=True)
        # Same rules as the SDK: the amount must fit per-request and total.
        cost = self.price_sats + self.fee_sats
        if self.price_sats > self.limits.per_request_max_sats:
            return BudgetRefusal(
                url,
                f"{BUDGET_EXCEEDED_PREFIX}: payment of {self.price_sats} sats exceeds "
                f"per-request limit of {self.limits.per_request_max_sats} sats",
            )
        if self.total_spent() + cost > self.limits.total_max_sats:
            return BudgetRefusal(
                url, f"{BUDGET_EXCEEDED_PREFIX}: budget exceeded: invoice and reserved spending exceed budget"
            )
        payment_hash = hashlib.sha256(f"{url}#{len(self._receipts)}".encode()).hexdigest()
        self._receipts.append(Receipt(url, self.price_sats, self.fee_sats, payment_hash))
        if isinstance(failure, int):
            return Purchase(
                url, failure, "upstream unavailable", self.price_sats, self.fee_sats, payment_hash,
                paid=True, cached=False,
            )
        self._paid_urls[url] = payment_hash
        status, body = self._responder(url)
        return Purchase(
            url, status, body, self.price_sats, self.fee_sats, payment_hash, paid=True, cached=False
        )

    def total_spent(self) -> int:
        return sum(r.amount_sats + r.fee_sats for r in self._receipts)

    def receipts(self) -> list[Receipt]:
        return list(self._receipts)
