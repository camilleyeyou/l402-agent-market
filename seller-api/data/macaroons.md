# Macaroons

Source: original notes written for this demo, 2026-12
Summary: Access tokens their holder can narrow, and how lnd uses them.

A macaroon is an access token, like a cookie with rules baked in. The issuer signs it with a secret root key, and anyone holding the token can use it.

What makes it different is attenuation. A holder can add a caveat, such as "valid until Friday" or "read only", and the result is still a valid token with less power. Caveats can be added without the root key, but they can never be removed.

lnd uses macaroons for its own API. It creates an admin macaroon that can do everything, an invoice macaroon that can only create and look up invoices, and a read-only one. A service that only needs to issue invoices should be given the invoice macaroon and nothing more.
