#!/bin/sh
# Give lnd-buyer a TLS cert the L402 SDK accepts. Runs inside the buyer-tls
# tool container (python slim, which ships openssl) with lnd-buyer's data
# volume at /lnd and the agent's credentials volume at /agent-creds.
#
# Why: lnd's auto-generated cert is self-signed with CA:TRUE + keyCertSign.
# The SDK's gRPC/REST clients (rustls/webpki) reject a CA cert used as the
# server's own cert ("transport error"). The SDK's own regtest stack works
# around this the same way (L402sdk tests/regtest/scripts/gen-lnd-tls.sh):
# a small CA signs a CA:FALSE server cert.
#
# The signed cert replaces /lnd/tls.cert and /lnd/tls.key, so lncli and lnget
# (Go, which trusts a root-pool entry equal to the leaf) keep working
# unchanged. ca.pem goes to the agent. The CA key is deleted after signing:
# nothing else is ever signed with it.
#
# Exit codes: 0 = cert already in place, 10 = new cert written (restart lnd-buyer).
set -eu

LND=/lnd
OUT=/agent-creds
DIR="$LND/l402-tls"

if [ -f "$DIR/ca.pem" ] && [ -f "$LND/tls.cert" ] \
   && openssl verify -CAfile "$DIR/ca.pem" "$LND/tls.cert" >/dev/null 2>&1; then
  cp "$DIR/ca.pem" "$OUT/ca.pem" && chmod 0444 "$OUT/ca.pem"
  echo "lnd-buyer cert is already CA-signed"
  exit 0
fi

mkdir -p "$DIR"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

openssl ecparam -genkey -name prime256v1 -out "$TMP/ca.key" 2>/dev/null
openssl req -new -x509 -key "$TMP/ca.key" -out "$TMP/ca.pem" -days 3650 \
  -subj "/CN=lnd-buyer-regtest-ca" 2>/dev/null

openssl ecparam -genkey -name prime256v1 -noout -out "$TMP/tls.key" 2>/dev/null
openssl req -new -key "$TMP/tls.key" -out "$TMP/tls.csr" -subj "/CN=lnd-buyer" 2>/dev/null
cat > "$TMP/ext.cnf" <<EOF
authorityKeyIdentifier=keyid,issuer
basicConstraints=CA:FALSE
keyUsage=digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:lnd-buyer,DNS:localhost,IP:127.0.0.1
EOF
openssl x509 -req -in "$TMP/tls.csr" -CA "$TMP/ca.pem" -CAkey "$TMP/ca.key" \
  -CAcreateserial -out "$TMP/tls.cert" -days 3650 -extfile "$TMP/ext.cnf" 2>/dev/null
openssl verify -CAfile "$TMP/ca.pem" "$TMP/tls.cert" >/dev/null

cp "$TMP/ca.pem" "$DIR/ca.pem"
cp "$TMP/tls.cert" "$LND/tls.cert"
cp "$TMP/tls.key" "$LND/tls.key"
chmod 0644 "$DIR/ca.pem" "$LND/tls.cert"
chmod 0600 "$LND/tls.key"
cp "$DIR/ca.pem" "$OUT/ca.pem" && chmod 0444 "$OUT/ca.pem"
echo "wrote a CA-signed cert for lnd-buyer (CA key discarded)"
exit 10
