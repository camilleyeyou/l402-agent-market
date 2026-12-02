# Routing fees

Source: original notes written for this demo, 2026-12
Summary: How forwarding nodes charge, and when a payment has no routing fee.

Nodes that forward other people's payments can charge for it. Each channel advertises two numbers: a base fee, a flat amount per forwarded payment, and a fee rate, a proportional charge quoted in parts per million of the amount.

The payer's node adds up the fees along a candidate route and usually prefers the cheapest route that is likely to succeed. Most wallets also let you cap the fee you are willing to pay.

For small payments the fees are tiny, often a fraction of a satoshi, which is why amounts are tracked in millisatoshis. A direct channel between payer and receiver has no routing fee at all.
