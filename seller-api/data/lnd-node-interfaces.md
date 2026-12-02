# Talking to an lnd node

Source: original notes written for this demo, 2026-12
Summary: The three ways programs connect to an lnd node and what every call needs.

lnd is a widely used Lightning node implementation. It manages a wallet, opens and closes channels, and sends and receives payments.

Programs reach it in three ways. The gRPC interface listens on port 10009 by default and is the most complete. A REST interface on port 8080 mirrors it over plain HTTPS. The lncli command-line tool is a thin wrapper over the same API and is handy for scripts and debugging.

Every call needs two files from the node: its TLS certificate, to confirm you are talking to the right server, and a macaroon, to prove what you may do. A connection error is almost always one of those two, or the wrong network name.
