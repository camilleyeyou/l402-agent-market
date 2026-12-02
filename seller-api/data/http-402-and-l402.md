# HTTP 402 and the L402 protocol

Source: original notes written for this demo, 2026-12
Summary: The four-step flow that turns HTTP 402 into a way to pay for an API.

HTTP has had a status code 402, Payment Required, since its early days, but for decades nothing standard used it. L402 gives it a job. The protocol was earlier known as LSAT.

The flow has four steps. A client asks for a paid resource. The server answers 402 and includes a macaroon and a Lightning invoice. The client pays the invoice and receives the preimage. The client then repeats the request with an Authorization header containing the macaroon and the preimage.

The macaroon is tied to the invoice's payment hash, so the server can check the pair on its own. There is no signup, no API key and no account, which suits software that pays for itself.
