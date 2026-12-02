# Lightning invoices

Source: original notes written for this demo, 2026-12
Summary: What a Lightning invoice contains and how to tell which network it is for.

An invoice is a request for one payment. The receiver creates it and hands it to the payer as a long string, often shown as a QR code.

The string packs in the amount, a payment hash, an expiry time, an optional description and the receiver's signature. The first letters tell you the network: lnbc for mainnet, lntb for testnet and lnbcrt for regtest. Seeing lnbcrt in a demo is a quick way to confirm no real money is involved.

An invoice is meant to be paid once. After it is settled or expired, the receiver issues a new one for the next payment.
