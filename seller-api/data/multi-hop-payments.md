# Multi-hop payments and HTLCs

Source: original notes written for this demo, 2026-12
Summary: How a payment crosses several channels without trusting the nodes in between.

You do not need a direct channel with everyone you pay. A payment can travel across several channels, hopping through nodes that sit between payer and receiver.

Each hop is secured by a hash time-locked contract, or HTLC. It says: you can take this money if you show the preimage for this hash before the deadline, otherwise it returns to me. Every hop on the route uses the same hash.

When the receiver reveals the preimage to collect, the secret passes back along the route and each node collects in turn. Either the whole chain settles or none of it does, so a middle node cannot keep the money.
