# Closing a channel

Source: original notes written for this demo, 2026-12
Summary: The two ways a channel ends, and why one of them makes you wait.

A channel ends when its final balance is written back to the blockchain. There are two ways this happens.

In a cooperative close, both nodes are online and agree on the final split. They sign one closing transaction and each side gets its coins as soon as it confirms. This is the normal, cheap path.

In a force close, one node broadcasts its latest signed state without the other's help, usually because the peer has gone offline. The node that force closes must wait out a timelock before spending its share. That delay gives the other side time to prove, and punish, any attempt to publish an old state.
