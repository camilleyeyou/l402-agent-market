# lnget v1.1.0 (github.com/lightninglabs/lnget), built from the tag.
# `go install ...@v1.1.0` does not work: go.mod has a replace directive.
FROM golang:1.25.5-alpine3.22@sha256:3587db7cc96576822c606d119729370dbf581931c5f43ac6d3fa03ab4ed85a10 AS build

ARG LNGET_TAG=v1.1.0
ARG LNGET_COMMIT=c855f418fc6eb872921f09f85b56d185af0e197e

ENV GOTOOLCHAIN=local CGO_ENABLED=0

RUN apk add --no-cache git \
 && git clone --depth 1 --branch "$LNGET_TAG" https://github.com/lightninglabs/lnget /src \
 && cd /src \
 && test "$(git rev-parse HEAD)" = "$LNGET_COMMIT" \
 && go build -trimpath -o /usr/local/bin/lnget ./cmd/lnget \
 && mkdir -m 1777 /scratch-tmp

# Static binary (CGO off, pure-Go sqlite), so the runtime image is empty.
# Regtest uses plain http to Aperture, so no CA bundle is needed.
FROM scratch
ENV HOME=/root
COPY --from=build /usr/local/bin/lnget /lnget
# lnget writes token files via a temp dir.
COPY --from=build /scratch-tmp /tmp
ENTRYPOINT ["/lnget"]
