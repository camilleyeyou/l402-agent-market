package main

import (
	"context"
	"net"
	"testing"

	"github.com/lightninglabs/aperture/pricesrpc"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/status"
)

func TestPriceFor(t *testing.T) {
	priced := []string{
		"/v1/docs/preimage-proof-of-payment",
		"/v1/docs/regtest",
		"/v1/docs/a",
		"/v1/docs/check1-burst-1733200000-7",
		"/v1/docs/v1.2_x",
	}
	for _, p := range priced {
		got, err := priceFor(p)
		if err != nil || got != docPriceSats {
			t.Errorf("priceFor(%q) = %d, %v; want %d", p, got, err,
				docPriceSats)
		}
	}

	// None of these may ever come back as a price, and in particular not
	// as 0, which Aperture would serve for free.
	unpriced := []string{
		"", "/", "/v1/docs", "/v1/docs/", "/v1/docs/..", "/v1/docs/.x",
		"/v1/docs/-x", "/v1/docs/a/b", "/v1/docs/a%2Fb", "/v1/search",
		"/health", "/v1/docs/a?b", "/v1/docs/a\n", "/v1/docsx/a",
	}
	for _, p := range unpriced {
		got, err := priceFor(p)
		if status.Code(err) != codes.InvalidArgument || got != 0 {
			t.Errorf("priceFor(%q) = %d, %v; want InvalidArgument",
				p, got, err)
		}
	}
}

// startServer serves the pricer on a random local port, the way Aperture
// reaches it (plaintext gRPC), and returns a client.
func startServer(t *testing.T) (pricesrpc.PricesClient, string) {
	t.Helper()
	lis, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	s := newServer()
	go func() { _ = s.Serve(lis) }()
	t.Cleanup(s.Stop)

	conn, err := grpc.NewClient(lis.Addr().String(),
		grpc.WithTransportCredentials(insecure.NewCredentials()))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { conn.Close() })

	return pricesrpc.NewPricesClient(conn), lis.Addr().String()
}

func TestGetPriceOverGRPC(t *testing.T) {
	client, addr := startServer(t)
	ctx := context.Background()

	resp, err := client.GetPrice(ctx, &pricesrpc.GetPriceRequest{
		Path: "/v1/docs/macaroons",
	})
	if err != nil || resp.GetPriceSats() != docPriceSats {
		t.Fatalf("GetPrice doc = %v, %v; want %d", resp, err,
			docPriceSats)
	}

	_, err = client.GetPrice(ctx, &pricesrpc.GetPriceRequest{
		Path: "/v1/docs/a/b",
	})
	if status.Code(err) != codes.InvalidArgument {
		t.Fatalf("GetPrice bad path err = %v; want InvalidArgument", err)
	}

	if err := healthcheck(addr); err != nil {
		t.Fatalf("healthcheck: %v", err)
	}
}

// The docs service is not metered, so the pricer implements nothing else.
func TestOnlyGetPrice(t *testing.T) {
	client, _ := startServer(t)
	_, err := client.AuthorizeRequest(context.Background(),
		&pricesrpc.AuthorizeRequestRequest{Path: "/v1/docs/a"})
	if status.Code(err) != codes.Unimplemented {
		t.Fatalf("AuthorizeRequest err = %v; want Unimplemented", err)
	}
}

func TestHealthcheckFailsWithoutServer(t *testing.T) {
	lis, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	addr := lis.Addr().String()
	lis.Close()
	if err := healthcheck(addr); err == nil {
		t.Fatal("healthcheck with no server: want an error")
	}
}
