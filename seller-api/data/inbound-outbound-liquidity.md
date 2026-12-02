# Inbound and outbound liquidity

Source: original notes written for this demo, 2026-12
Summary: Why a node with a new channel can send but not yet receive.

Every channel balance has two sides. The part on your side is outbound liquidity: it is what you can send. The part on your peer's side is inbound liquidity: it is what you can receive.

This catches most newcomers. If you open a channel with your own funds, the whole balance starts on your side. You can pay through it straight away, but you cannot receive anything until some of the balance has moved across.

A shop that mostly gets paid needs inbound liquidity. A customer that mostly pays needs outbound. In a two-node test setup, the buyer should open the channel to the seller for exactly this reason.
