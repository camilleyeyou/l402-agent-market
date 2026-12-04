// Command l402-pricer is a price server for Aperture that answers only
// GetPrice: 25 sats for every /v1/docs/{doc_id} path.
//
// With dynamicprice.enabled on the "docs" service, Aperture names each token's
// resource as service name + request path (proxy/service.go ResourceName at
// v0.6.3), so a token bought for one doc does not open another. Payment is
// still entirely Aperture's: this server only quotes a price.
//
// It is built inside a checkout of Aperture v0.6.3 and uses that tag's
// generated pricesrpc package, so the wire types are Aperture's own.
//
// Never return 0: Aperture serves a request for free when GetPrice says 0
// (proxy/proxy.go at v0.6.3). An unknown path gets a gRPC error instead,
// which Aperture turns into HTTP 500 without minting an invoice.
//
// Regtest demo only. Aperture reaches it over plaintext gRPC
// (dynamicprice.insecure) inside the compose network; it publishes no port.
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"net"
	"os"
	"regexp"
	"time"

	"github.com/lightninglabs/aperture/pricesrpc"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/status"
)

// docPriceSats is the price of one doc. It matches the static price used
// before the pricer, so one payment still buys one doc at the same price.
const docPriceSats = 25

// healthPath is the path -healthcheck asks for. Its price is not logged, so
// the compose healthcheck does not flood the log every few seconds.
const healthPath = "/v1/docs/healthcheck"

// docPath is the only path shape that has a price. It is the doc_id rule the
// buyer agent already applies before buying (buyer-agent/agent/graph.py).
var docPath = regexp.MustCompile(`^/v1/docs/[A-Za-z0-9][A-Za-z0-9._-]*$`)

// priceFor returns the price of a request path, or an InvalidArgument error
// for a path with no price. It never returns 0 without an error.
func priceFor(path string) (int64, error) {
	if docPath.MatchString(path) {
		return docPriceSats, nil
	}

	return 0, status.Errorf(codes.InvalidArgument, "no price for path %q",
		path)
}

// server implements only GetPrice. Every other Prices method (the metered and
// session ones) answers Unimplemented through the embedded type, which is
// fine because the docs service does not set dynamicprice.metered.
type server struct {
	pricesrpc.UnimplementedPricesServer
}

// GetPrice is called by Aperture for every request to the docs service that
// carries no valid token for its exact path.
func (server) GetPrice(_ context.Context,
	req *pricesrpc.GetPriceRequest) (*pricesrpc.GetPriceResponse, error) {

	price, err := priceFor(req.GetPath())
	if err != nil {
		log.Printf("GetPrice %q: refused: %v", req.GetPath(), err)
		return nil, err
	}

	if req.GetPath() != healthPath {
		log.Printf("GetPrice %q: %d sats", req.GetPath(), price)
	}

	return &pricesrpc.GetPriceResponse{PriceSats: price}, nil
}

// newServer returns a gRPC server with the price service registered.
func newServer() *grpc.Server {
	s := grpc.NewServer()
	pricesrpc.RegisterPricesServer(s, server{})

	return s
}

// healthcheck asks the server at addr for a doc's price and fails unless it
// is docPriceSats. The runtime image is `scratch` (no shell, no curl), so the
// compose healthcheck runs the binary itself with -healthcheck.
func healthcheck(addr string) error {
	conn, err := grpc.NewClient(
		addr, grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		return err
	}
	defer conn.Close()

	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()

	resp, err := pricesrpc.NewPricesClient(conn).GetPrice(
		ctx, &pricesrpc.GetPriceRequest{Path: healthPath},
	)
	if err != nil {
		return err
	}
	if resp.GetPriceSats() != docPriceSats {
		return fmt.Errorf("price %d, want %d", resp.GetPriceSats(),
			docPriceSats)
	}

	return nil
}

func main() {
	listen := flag.String("listen", "0.0.0.0:10010", "gRPC listen address")
	check := flag.String("healthcheck", "", "if set, check the pricer "+
		"at this address and exit 0 (healthy) or 1")
	flag.Parse()

	if *check != "" {
		if err := healthcheck(*check); err != nil {
			fmt.Fprintf(os.Stderr, "unhealthy: %v\n", err)
			os.Exit(1)
		}
		os.Exit(0)
	}

	lis, err := net.Listen("tcp", *listen)
	if err != nil {
		log.Fatalf("listen %s: %v", *listen, err)
	}
	log.Printf("pricer: GetPrice only, %d sats for %s, on %s",
		docPriceSats, docPath, *listen)
	log.Fatal(newServer().Serve(lis))
}
