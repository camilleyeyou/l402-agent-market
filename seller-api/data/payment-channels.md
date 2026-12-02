# Payment channels

Source: original notes written for this demo, 2026-12
Summary: What a payment channel is and why paying through one is fast and cheap.

A payment channel is a shared balance between two Lightning nodes. To open one, the two nodes lock bitcoin into a single on-chain output that needs both of their signatures to spend. This is the funding transaction, and it is the only step that has to wait for the blockchain.

After that, the two nodes pay each other by signing new versions of how the locked balance is split. These updates never touch the chain, which is why a channel payment settles in well under a second and costs almost nothing.

Think of it as a bar tab that both sides sign after every round. The chain only sees the tab being opened and, one day, being settled.
