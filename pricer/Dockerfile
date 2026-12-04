# l402-pricer: a GetPrice-only pricesrpc server for Aperture (phase 5 stretch 1).
#
# Built inside a checkout of Aperture v0.6.3, the same tag as the Aperture
# image, so it uses that tag's generated pricesrpc package and Aperture's own
# go.mod/go.sum (including its replace directives). Every module is checked
# against Aperture's go.sum; we keep no go.sum of our own.
# Go 1.26.0 because Aperture's go.mod says `go 1.26.0` (its Dockerfile uses
# golang:1.26.0-alpine). Digest checked with `docker buildx imagetools inspect`.
FROM golang:1.26.0-alpine3.23@sha256:d4c4845f5d60c6a974c6000ce58ae079328d03ab7f721a0734277e69905473e5 AS src

# Pinned by commit, not by tag: a tag can be moved, a commit hash cannot.
# This is the commit tag v0.6.3 points to (annotated tag object 560177e).
ARG APERTURE_COMMIT=bebc5c368aa0f0204bcb10b7792e1d7a1f172b76

ENV GOTOOLCHAIN=local CGO_ENABLED=0 GOFLAGS=-mod=readonly

RUN apk add --no-cache git \
 && git init -q /src \
 && git -C /src fetch -q --depth 1 https://github.com/lightninglabs/aperture "$APERTURE_COMMIT" \
 && git -C /src checkout -q --detach FETCH_HEAD \
 && test "$(git -C /src rev-parse HEAD)" = "$APERTURE_COMMIT"

WORKDIR /src
COPY main.go main_test.go ./cmd/l402-pricer/

# Unit tests, compiled at build time so running them needs no network:
#   docker build --target test -t l402-agent-market/pricer:test pricer
#   docker run --rm l402-agent-market/pricer:test
FROM src AS test
RUN go vet ./cmd/l402-pricer \
 && go test -c -o /pricer.test ./cmd/l402-pricer
CMD ["/pricer.test", "-test.v"]

FROM src AS build
RUN go build -trimpath -o /pricer ./cmd/l402-pricer

# Static binary, empty image. The compose healthcheck runs `/pricer -healthcheck`.
FROM scratch AS runtime
COPY --from=build /pricer /pricer
USER 65534:65534
EXPOSE 10010
ENTRYPOINT ["/pricer"]
