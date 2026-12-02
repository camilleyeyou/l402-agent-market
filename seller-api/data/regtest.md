# Developing on regtest

Source: original notes written for this demo, 2026-12
Summary: A private Bitcoin chain for development, and two details that catch newcomers.

Regtest is a private Bitcoin chain that lives on your own machine. You create blocks on demand with a single command, so nothing waits ten minutes and the coins have no value.

Two details trip people up. Newly mined coins cannot be spent until 100 more blocks sit on top of them, so a fresh setup mines at least 101 blocks first. And nothing confirms by itself: after you open a channel you must mine a few blocks yourself, or it stays pending.

Because every part runs locally, a regtest environment can be rebuilt from scratch by a script. That makes it the right place for demos and automated checks.
